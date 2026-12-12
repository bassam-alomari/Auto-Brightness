from pathlib import Path
import tempfile
import unittest
from threading import Event
from unittest.mock import Mock, patch

from room_brightness.adaptive import image_target
from room_brightness.control_session import ControlSession, Decision
from room_brightness.linux_control import (
    Backlight,
    DdcDisplay,
    DisplayDisconnected,
    check_write,
    main,
    run_session,
    trial_brightness,
    device_permissions,
)
from room_brightness.settings import DEFAULTS


class LinuxBacklightTests(unittest.TestCase):
    def test_device_listing_reports_permissions_without_opening_hardware(self):
        permissions = {
            ("/dev/video0", 4): True,
            ("/dev/video0", 2): False,
            ("/sys/class/backlight/panel0/actual_brightness", 4): True,
            ("/sys/class/backlight/panel0/brightness", 2): True,
        }

        result = device_permissions(
            ["/dev/video0"],
            ["/sys/class/backlight/panel0"],
            access=lambda path, mode: permissions[(str(path), mode)],
        )

        self.assertEqual(
            result,
            {
                "cameras": {"/dev/video0": {"readable": True, "writable": False}},
                "backlights": {
                    "/sys/class/backlight/panel0": {"readable": True, "writable": True}
                },
            },
        )

    def test_restore_keeps_external_manual_adjustment(self):
        reading = {"level": 40, "confidence": 1, "score": 0}
        for final, expected in ((80, [80, 40]), (55, [80])):
            device = Mock()
            device.read.side_effect = [40, 40, 40, 40, final]
            device.write.side_effect = lambda value: value
            stop = Event()

            def report(row):
                if row["applied"]:
                    stop.set()

            with (
                patch("room_brightness.linux_control.capture", return_value=reading),
                patch.object(stop, "wait", return_value=False),
            ):
                run_session("/dev/video0", device, stop, report, monitor=False, restore=True)
            self.assertEqual([call.args[0] for call in device.write.call_args_list], expected)

    def test_compatibility_check_reads_without_writing(self):
        with (
            patch("sys.platform", "linux"),
            patch("room_brightness.linux_control.DdcDisplay") as backlight,
            patch("room_brightness.linux_control.capture", return_value={"level": 20}),
            patch("builtins.print") as output,
        ):
            backlight.return_value.read.return_value = 50
            main(["--camera", "/dev/video0", "--ddc-edid", "ab" * 128, "--check"])
        backlight.return_value.write.assert_not_called()
        self.assertIn('"write_tested": false', output.call_args.args[0])

    def test_ddc_preserves_native_range_and_verifies_write(self):
        display = DdcDisplay("ab" * 128)
        with patch.object(
            display, "_command", side_effect=["VCP 10 C 100 200", "", "VCP 10 C 120 200"]
        ) as command:
            self.assertEqual(display.write(60), 60)
        self.assertEqual(command.call_args_list[1].args, ("setvcp", "10", "120"))

    def test_backlight_scales_and_verifies_hardware_readback(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "max_brightness").write_text("500")
            (path / "actual_brightness").write_text("250")
            backlight = Backlight(path)
            self.assertEqual(backlight.read(), 50)
            self.assertEqual(backlight.write(50), 50)
            self.assertEqual((path / "brightness").read_text(), "250")
            with self.assertRaises(RuntimeError):
                backlight.write(80)
            with self.assertRaises(ValueError):
                backlight.write(0)


class LinuxSessionRegressions(unittest.TestCase):
    reading = {"level": 40, "confidence": 1, "score": 0}

    def test_reconnection_discards_old_pair_and_honors_manual_brightness(self):
        device = Mock()
        device.read.side_effect = [40, DisplayDisconnected(), 60]
        device.require_connected.side_effect = [DisplayDisconnected(), None]
        stop = Event()
        reports = []

        def report(row):
            reports.append(row)
            if "paused" not in row:
                stop.set()

        with (
            patch("room_brightness.linux_control.capture", return_value=self.reading) as sample,
            patch.object(stop, "wait", return_value=False),
        ):
            run_session("/dev/video0", device, stop, report, monitor=False)
        self.assertEqual(sample.call_count, 4)
        self.assertIn("Display disconnected", reports[0]["paused"])
        self.assertEqual(reports[1]["reason"], "manual_hold")
        self.assertEqual(reports[1]["current"], 60)
        device.write.assert_not_called()

    def test_stable_camera_retries_the_entire_pair(self):
        device = Mock()
        device.read.return_value = 40
        stop = Event()
        reports = []

        def report(row):
            reports.append(row)
            if "paused" not in row:
                stop.set()

        with (
            patch("room_brightness.linux_control.Path") as path,
            patch(
                "room_brightness.linux_control.capture",
                side_effect=[
                    self.reading,
                    FileNotFoundError(),
                    self.reading,
                    self.reading,
                ],
            ) as sample,
            patch.object(stop, "wait", return_value=False),
        ):
            camera = path.return_value
            camera.exists.side_effect = [True, False]
            camera.is_symlink.return_value = True
            run_session("/dev/video0", device, stop, report)
        self.assertEqual(sample.call_count, 4)
        self.assertIn("Camera disconnected", reports[0]["paused"])
        device.write.assert_not_called()

    def test_suspend_discards_pair_before_deciding(self):
        device = Mock()
        device.read.return_value = 40
        stop = Event()
        reports = []

        def report(row):
            reports.append(row)
            if "paused" not in row:
                stop.set()

        with (
            patch("room_brightness.linux_control.capture", return_value=self.reading) as sample,
            patch("room_brightness.linux_control.time.CLOCK_BOOTTIME", 7, create=True),
            patch(
                "room_brightness.linux_control.time.clock_gettime",
                side_effect=[0, 10, 10, 10],
                create=True,
            ),
            patch("room_brightness.linux_control.time.monotonic", return_value=0),
        ):
            run_session("/dev/video0", device, stop, report)
        self.assertEqual(sample.call_count, 4)
        self.assertIn("System resumed", reports[0]["paused"])
        self.assertEqual(len(reports), 2)

    def test_stability_slows_capture_and_light_change_resets_interval(self):
        base = DEFAULTS["interval_ac"]
        for adaptive, intervals in (
            (True, [base, base, 2 * base, base]),
            (False, [base] * 4),
        ):
            device = Mock()
            device.read.return_value = 40
            stop = Event()
            brighter = dict(self.reading, level=55)
            rows = []
            with (
                patch(
                    "room_brightness.linux_control.capture",
                    side_effect=[self.reading] * 6 + [brighter] * 2,
                ),
                patch("room_brightness.linux_control.ControlSession") as session,
                patch("room_brightness.linux_control.power_mode", return_value="ac"),
                patch.object(stop, "wait", side_effect=[False, False, False, True]) as wait,
            ):
                session.return_value.evaluate.return_value = Decision(40, 40, "image_curve")
                run_session(
                    "/dev/video0",
                    device,
                    stop,
                    lambda row: None,
                    adaptive_interval=adaptive,
                    metrics=rows.append,
                )
            self.assertEqual([call.args[0] for call in wait.call_args_list], intervals)
            self.assertEqual([row["camera_attempts"] for row in rows], [2, 4, 6, 8])
            self.assertEqual([row["poll_interval_s"] for row in rows], intervals)
            self.assertEqual(rows[-1]["light_level"], 55)

    def test_write_check_restores_native_value_even_if_test_verification_fails(self):
        device = Mock()
        device.native_levels.side_effect = [(127, 255), (139, 255), (127, 255)]
        with self.assertRaisesRegex(RuntimeError, "test brightness"):
            check_write(device)
        self.assertEqual([call.args[0] for call in device.set_native.call_args_list], [140, 127])

    def test_write_check_attempts_restoration_after_a_read_error(self):
        device = Mock()
        device.native_levels.side_effect = [(127, 255), OSError("read failed"), (127, 255)]
        with self.assertRaisesRegex(OSError, "read failed"):
            check_write(device)
        self.assertEqual([call.args[0] for call in device.set_native.call_args_list], [140, 127])

    def test_secondary_display_stays_active_when_primary_disconnects(self):
        primary = Mock()
        primary.read.side_effect = [40, DisplayDisconnected()]
        secondary = Mock()
        secondary.read.return_value = 40
        stop = Event()
        reports = []

        def report(row):
            reports.append(row)
            if row.get("display") == "Secondary":
                stop.set()

        with patch("room_brightness.linux_control.capture", return_value=self.reading) as sample:
            run_session(
                "/dev/video0",
                primary,
                stop,
                report,
                additional=[("Secondary", secondary, 10, 65, "custom")],
            )
        self.assertEqual(sample.call_count, 2)
        self.assertEqual(reports[-1]["current"], 40)
        self.assertIn("Display disconnected", reports[0]["paused"])

    def test_calibrated_curve_matches_selected_brightness_endpoints(self):
        self.assertEqual(image_target(40, 20, 75, "linear", (40, 100)), 20)
        self.assertEqual(image_target(70, 20, 75, "linear", (40, 100)), 48)
        self.assertEqual(image_target(100, 20, 75, "linear", (40, 100)), 75)
        self.assertEqual(
            image_target(25, 20, 75, "linear", (50, 40)), image_target(25, 20, 75, "linear")
        )

    def test_start_continues_when_primary_display_is_already_disconnected(self):
        primary = Mock()
        primary.read.side_effect = DisplayDisconnected()
        secondary = Mock()
        secondary.read.return_value = 40
        stop = Event()
        rows = []

        def report(row):
            rows.append(row)
            if row.get("display") == "Secondary":
                stop.set()

        with patch("room_brightness.linux_control.capture", return_value=self.reading):
            run_session(
                "/dev/video0",
                primary,
                stop,
                report,
                additional=[("Secondary", secondary, 10, 65, "custom")],
            )
        self.assertIn("Waiting", rows[0]["paused"])
        self.assertEqual(rows[-1]["display"], "Secondary")
        primary.write.assert_not_called()

    def test_trial_restores_the_exact_native_setting_or_keeps_on_request(self):
        for action, expected in (("timeout", 127), ("stop", 127), ("keep", 153), ("manual", 180)):
            with self.subTest(action=action):
                device = Mock()
                native = [127]
                device.native_levels.side_effect = lambda: (native[0], 255)
                device.set_native.side_effect = lambda value: native.__setitem__(0, value)
                keep, stop, wake = Event(), Event(), Event()

                def applied():
                    self.assertEqual(native[0], 153)
                    if action == "keep":
                        keep.set()
                    elif action == "stop":
                        stop.set()
                    elif action == "manual":
                        native[0] = 180

                trial_brightness(device, 60, keep, stop, wake, applied, seconds=0)
                self.assertEqual(native[0], expected)

    def test_pause_between_captures_discards_first_reading(self):
        device = Mock()
        device.read.return_value = 40
        stop, paused = Event(), Event()

        def first_capture(*args):
            paused.set()
            return self.reading

        def end_while_paused(_):
            stop.set()
            return True

        report = Mock()
        with (
            patch("room_brightness.linux_control.capture", side_effect=first_capture) as capture,
            patch.object(stop, "wait", side_effect=end_while_paused),
        ):
            run_session("/dev/video0", device, stop, report, monitor=False, paused=paused.is_set)
        capture.assert_called_once()
        report.assert_not_called()
        device.write.assert_not_called()

    def test_display_can_join_after_the_first_cycle(self):
        primary = Mock()
        secondary = Mock()
        primary.read.return_value = 40
        secondary.read.return_value = 50
        stop = Event()
        rows = []

        def report(row):
            rows.append(row)
            if row.get("display") == "Added":
                stop.set()

        requests = Mock(side_effect=[(), (("Added", secondary, 10, 80, "custom"),)])
        with (
            patch("room_brightness.linux_control.capture", return_value=self.reading) as capture,
            patch.object(stop, "wait", return_value=False),
        ):
            run_session("/dev/video0", primary, stop, report, new_displays=requests)
        self.assertEqual(capture.call_count, 4)
        self.assertEqual([row.get("display") for row in rows], [None, None, "Added"])

    def test_gradual_transition_caps_steps_and_skips_small_changes(self):
        controller = Mock()
        controller.observe.return_value = False
        write = Mock(side_effect=lambda target: target)
        session = ControlSession(controller, lambda: 50, write, gradual=True)
        with patch("room_brightness.control_session.evaluate_target") as evaluate:
            evaluate.return_value = Decision(50, 76, "image_curve")
            decision = session.evaluate({}, session.generation())
            write.assert_called_once_with(60)
            self.assertEqual((decision.current, decision.target), (60, 76))
            evaluate.return_value = Decision(50, 52, "image_curve")
            decision = session.evaluate({}, session.generation())
            self.assertEqual(decision.reason, "within_threshold")
            self.assertEqual(write.call_count, 1)
