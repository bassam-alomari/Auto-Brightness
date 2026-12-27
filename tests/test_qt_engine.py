import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch


@unittest.skipUnless(os.name == "nt", "Windows")
class NativeEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        from room_brightness.qt_engine import Engine, Scheduler

        self.folder = tempfile.TemporaryDirectory()
        self.scheduler = Scheduler()
        self.engine = Engine(self.scheduler, discover=False, directory=Path(self.folder.name))
        self.device = dict(index=0, name="Demo camera", id="demo")
        self.engine.devices = [self.device]
        self.engine.choose_device(self.device)

    def tearDown(self):
        from room_brightness import monitors

        monitors.select("internal")
        self.scheduler.destroy()
        self.app.processEvents()
        self.folder.cleanup()

    def wait(self):
        deadline = time.monotonic() + 8
        while self.engine.busy and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(self.engine.busy)

    def test_auxiliary_capture_from_discarded_session_stays_discarded(self):
        engine = self.engine
        engine.devices.append({"index": 1, "id": "aux", "name": "Auxiliary camera"})
        engine.preferences["display_camera_sources"] = {"external": "aux"}
        engine.preferences["multi_display_enabled"] = True
        engine.preferences["multi_display_targets"] = ["external"]
        pending = []
        old_event = engine.aux_meter_session

        def queue_capture(target, args, daemon):
            from types import SimpleNamespace

            return SimpleNamespace(start=lambda: pending.append((target, args)))

        def select_meter(*args, meter):
            self.assertIsNone(meter("external"))

        with (
            patch.object(engine.secondary_displays, "process", side_effect=select_meter),
            patch("room_brightness.review.Thread", side_effect=queue_capture),
            patch("room_brightness.camera.sample", return_value={"level": 25}),
        ):
            engine.update_secondaries({"level": 18})
            control, args = pending.pop(0)
            control(*args)
            engine.invalidate_auxiliary_readings()
            capture, args = pending[0]
            capture(*args)

        self.assertTrue(old_event.is_set())
        self.assertFalse(engine.aux_meter_session.is_set())
        self.assertNotIn("aux", engine.aux_meter_readings)
        self.assertNotIn("aux", engine.aux_meter_pending)

    def test_verified_start_raises_safety_floor_then_follows_light_changes(self):
        from room_brightness import ui

        state = [40]
        writes = []

        def control(value=None):
            if value is not None:
                state[0] = value
                writes.append(value)
            return state[0]

        measurement = dict(
            score=2, level=29, confidence=1, zones=[2] * 8, exposure=-8, exposure_corrected=True
        )
        with (
            patch.object(ui, "brightness", side_effect=control),
            patch.object(ui, "set_checked", side_effect=control),
            patch.object(
                ui,
                "smooth_to",
                side_effect=lambda start, target, cancel, progress, **kwargs: (
                    progress(control(target)) or target,
                    False,
                ),
            ),
            patch.object(ui, "sample", return_value=measurement),
            patch.object(ui, "list_devices", return_value=[self.device]),
            patch.object(self.engine.cancel, "wait", return_value=False),
        ):
            self.engine.start()
            self.wait()
            measurement["score"] = 5
            measurement["zones"] = [5] * 8
            for _ in range(5):
                if self.engine.timer:
                    self.scheduler.after_cancel(self.engine.timer)
                    self.engine.timer = None
                self.engine.tick()
                self.wait()
            self.assertEqual(state[0], 80)
            self.assertIn(45, writes)  # Verification occurred before adaptation.
            self.assertEqual(self.engine.last_meter["target"], 80)
            # Manual adjustment just before Stop must win over restoration.
            state[0] = 65
            self.engine.stop()
            self.wait()
            self.assertEqual(state[0], 65)

    def test_shutdown_cancels_all_qt_scheduler_timers(self):
        self.engine.close()
        deadline = time.monotonic() + 2
        while self.scheduler.alive and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.02)
        self.assertFalse(self.scheduler.alive)
        self.assertFalse(self.scheduler.timers)

    def test_startup_default_registers_only_once(self):
        from room_brightness.qt_engine import Engine, Scheduler
        from room_brightness.settings import load_settings
        from room_brightness import startup

        directory = Path(self.folder.name) / "startup-default"
        scheduler = Scheduler()
        try:
            with (
                patch.object(startup, "set_enabled") as setter,
                patch.object(startup, "is_enabled", return_value=True),
            ):
                Engine(scheduler, discover=True, directory=directory)
                setter.assert_called_once_with(True)
            self.assertEqual(load_settings(directory)["startup_defaults_revision"], 1)
        finally:
            scheduler.destroy()
        scheduler = Scheduler()
        try:
            with (
                patch.object(startup, "set_enabled") as setter,
                patch.object(startup, "is_enabled", return_value=False),
            ):
                Engine(scheduler, discover=True, directory=directory)
                setter.assert_not_called()
            self.assertFalse(load_settings(directory)["startup"])
        finally:
            scheduler.destroy()

    def test_normal_launch_does_not_rewrite_unchanged_settings(self):
        from room_brightness.qt_engine import Engine, Scheduler
        from room_brightness.settings import save_settings, validate
        from room_brightness import startup

        directory = Path(self.folder.name) / "already-migrated"
        directory.mkdir()
        save_settings(directory, validate({"startup_defaults_revision": 1, "startup": False}))
        scheduler = Scheduler()
        try:
            with (
                patch.object(Engine, "persist", autospec=True) as persist,
                patch.object(startup, "is_enabled", return_value=False),
            ):
                Engine(scheduler, discover=True, directory=directory)
                persist.assert_not_called()
        finally:
            scheduler.destroy()

    def test_lock_cancels_work_and_unlock_resumes_only_after_all_reasons_clear(self):
        self.engine.running = True
        self.engine.session_pause("lock", True)
        self.assertFalse(self.engine.running)
        self.assertTrue(self.engine.cancel.is_set())
        self.assertTrue(self.engine.resume_pending)
        self.engine.session_pause("sleep", True)
        with patch.object(self.engine, "verify") as verify:
            self.engine.session_pause("lock", False)
            verify.assert_not_called()
            self.engine.session_pause("sleep", False)
            verify.assert_called_once_with(start_after=True)
        self.assertFalse(self.engine.resume_pending)

    def test_stop_cancels_unlock_resume(self):
        self.engine.running = True
        self.engine.session_pause("lock", True)
        self.engine.stop()
        with patch.object(self.engine, "verify") as verify:
            self.engine.session_pause("lock", False)
            verify.assert_not_called()

    def test_first_capture_starts_immediately_and_keeps_pair_spacing(self):
        from room_brightness.ui import App

        self.engine.cycle_seconds = 10
        self.engine.pair_first = {"level": 20}
        with (
            patch("room_brightness.ui.ctypes.windll.kernel32.GetSystemPowerStatus"),
            patch("room_brightness.ui.time.monotonic", return_value=200),
            patch.object(self.engine.root, "after", return_value="timer") as after,
        ):
            App.begin_pair_cycle(self.engine, immediate=True)
            after.assert_called_once_with(1, self.engine.tick)
            self.assertEqual(self.engine.pair_deadline, 205)
            self.assertIsNone(self.engine.pair_first)

            after.reset_mock()
            App.begin_pair_cycle(self.engine)
            after.assert_called_once_with(5000, self.engine.tick)
            self.assertEqual(self.engine.pair_deadline, 210)

    def test_power_profile_reconfigures_production_controller(self):
        from room_brightness.adaptive import AdaptiveController

        self.engine.running = True
        self.engine.controller = AdaptiveController(mapping="image")
        self.engine.preferences["power_profiles"] = True
        self.engine.preferences["ac_limits"] = [0, 100]
        with patch(
            "room_brightness.qt_engine.ctypes.windll.kernel32.GetSystemPowerStatus",
            side_effect=lambda pointer: setattr(pointer._obj, "ac", 1) or 1,
        ):
            self.engine.begin_pair_cycle()
        self.assertEqual((self.engine.controller.low, self.engine.controller.high), (0, 100))
        self.assertTrue(self.engine.controller.options["stability_guard"])

    def test_camera_busy_retry_keeps_brightness_and_stop_cancels_retry(self):
        from room_brightness.adaptive import AdaptiveController

        self.engine.running = True
        self.engine.controller = AdaptiveController(mapping="image")
        self.engine.original = 40
        self.engine.restore.set(False)
        with patch("room_brightness.ui.set_checked") as write:
            self.engine.handle_error("control", "Camera unavailable. Close video apps.")
            self.assertTrue(self.engine.running)
            self.assertEqual(self.engine.diagnostic, "camera_retry")
            self.assertIsNotNone(self.engine.timer)
            self.assertEqual(self.engine.original, 40)
            self.engine.stop()
            self.assertIsNone(self.engine.timer)
            write.assert_not_called()

    def test_profile_apply_is_persistent_and_blocked_during_control(self):
        from room_brightness.settings import load_settings

        self.engine.running = True
        with self.assertRaises(ValueError):
            self.engine.apply_profile("night")
        self.engine.running = False
        self.engine.apply_profile("night")
        self.assertEqual((self.engine.low.get(), self.engine.high.get()), (0, 50))
        self.assertEqual(load_settings(self.engine.directory)["brightness_curve"], "night")

    def test_each_display_restores_its_own_settings(self):
        self.engine.select_display("external")
        self.engine.low.set(0)
        self.engine.high.set(100)
        self.engine.persist()
        self.engine.select_display("internal")
        self.assertEqual((self.engine.low.get(), self.engine.high.get()), (10, 80))
        self.engine.select_display("external")
        self.assertEqual((self.engine.low.get(), self.engine.high.get()), (0, 100))

    def test_selecting_reconnected_display_recovers_only_unambiguous_profile(self):
        import json

        old, new, other = [json.dumps(["device-id", f"route-{i}", i, "Display"]) for i in range(3)]
        self.engine.preferences["display_profiles"][old] = {"low": 24, "high": 70}
        self.engine.displays = [{"id": new}, {"id": other}]
        self.engine.select_display(new)
        self.assertEqual(self.engine.low.get(), 10)
        self.engine.select_display("internal")
        self.engine.preferences["display_profiles"].pop(new)
        self.engine.displays = [{"id": new}]
        self.engine.select_display(new)
        self.assertEqual((self.engine.low.get(), self.engine.high.get()), (24, 70))

    def test_failed_display_save_preserves_runtime_and_profiles(self):
        import copy
        from room_brightness import monitors

        before = copy.deepcopy(self.engine.preferences)
        route = monitors.selected_target
        with patch("room_brightness.settings.save_settings", side_effect=OSError("test")):
            with self.assertRaises(ValueError):
                self.engine.select_display("external")
        self.assertEqual(self.engine.preferences, before)
        self.assertEqual(monitors.selected_target, route)

    def test_undo_restores_previous_saved_curve(self):
        original = [point[:] for point in self.engine.preferences["custom_points"]]
        self.engine.remember_curve()
        self.engine.preferences["custom_points"][1][1] = 55
        self.engine.persist()
        self.engine.undo_curve()
        self.assertEqual(self.engine.preferences["custom_points"], original)

    def test_failed_import_does_not_change_runtime_preferences(self):
        import copy

        settings = copy.deepcopy(self.engine.preferences)
        settings.update(low=0, high=100)
        with patch("room_brightness.settings.save_settings", side_effect=OSError("disk full")):
            with self.assertRaises(ValueError):
                self.engine.apply_preferences(settings)
        self.assertEqual((self.engine.low.get(), self.engine.high.get()), (10, 80))
        self.assertEqual(self.engine.preferences["low"], 10)
        self.assertEqual(self.engine.health_events[-1]["category"], "settings_write_failed")

    def test_camera_permission_failure_stops_instead_of_retrying_forever(self):
        self.engine.running = True
        self.engine.restore.set(False)
        self.engine.handle_error("control", "Camera permission denied")
        self.assertFalse(self.engine.running)
        self.assertEqual(self.engine.retry_attempt, 0)
        self.assertEqual(self.engine.health_events[-1]["category"], "permission_denied")

    def test_timed_pause_preserves_brightness_and_stop_cancels_resume(self):
        self.engine.running = True
        self.engine.restore.set(False)
        with patch("room_brightness.ui.set_checked") as write:
            self.engine.pause_for(15)
            self.assertIn("timed", self.engine.pause_reasons)
            self.assertFalse(self.engine.running)
            self.assertTrue(self.engine.resume_pending)
            self.assertGreater(self.engine.pause_remaining(), 898)
            write.assert_not_called()
            self.engine.stop()
            self.assertIsNone(self.engine.pause_deadline)
            self.assertIsNone(self.engine.pause_timer)
            self.assertFalse(self.engine.resume_pending)

    def test_pause_expiry_waits_for_unlock(self):
        self.engine.running = True
        self.engine.pause_for(15)
        self.engine.session_pause("lock", True)
        self.engine.pause_deadline = time.monotonic() - 1
        with patch.object(self.engine, "verify") as verify:
            self.engine.pause_tick()
            self.assertNotIn("timed", self.engine.pause_reasons)
            verify.assert_not_called()
            self.engine.session_pause("lock", False)
            verify.assert_called_once_with(start_after=True)

    def test_manual_change_during_pause_is_preserved_on_resume(self):
        from room_brightness import ui
        from room_brightness.adaptive import AdaptiveController

        self.engine.running = True
        self.engine.original = 40
        self.engine.controller = AdaptiveController(expected=50)
        self.engine.pause_for(30)
        state = [30]

        def control(value=None):
            if value is not None:
                state[0] = value
            return state[0]

        with (
            patch.object(ui, "brightness", side_effect=control),
            patch.object(ui, "set_checked", side_effect=lambda value: value),
        ):
            self.engine.resume_now()
            self.wait()
        self.assertEqual(self.engine.original, 30)
        self.assertGreater(self.engine.controller.hold_until, time.monotonic())
