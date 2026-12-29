"""Qt timer adapter for the established serialized brightness engine."""

import queue
import threading
import time
import ctypes
from collections import deque

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox

from . import ui, startup
from .lifecycle import Lifecycle
from .experience import Experience, effective_curve
from .review import ReviewEngine
from .paths import DATA_DIR
from .settings import load_settings, resolve_language, resolve_theme
from .widgets import PALETTES
from .extras import SamplingBudget, PROFILE_KEYS
import copy


class Value:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Scheduler(QObject):
    qt_native = True

    def __init__(self):
        super().__init__()
        self.alive = True
        self.timers = {}
        self.sequence = 0

    def after(self, milliseconds, callback):
        self.sequence += 1
        key = self.sequence
        timer = QTimer(self)
        timer.setSingleShot(True)

        def invoke():
            self.timers.pop(key, None)
            timer.deleteLater()
            if self.alive:
                callback()

        timer.timeout.connect(invoke)
        self.timers[key] = timer
        timer.start(max(1, milliseconds))
        return key

    def after_cancel(self, key):
        timer = self.timers.pop(key, None)
        if timer:
            timer.stop()
            timer.deleteLater()

    def winfo_exists(self):
        return self.alive

    def destroy(self):
        self.alive = False
        for key in list(self.timers):
            self.after_cancel(key)


class Engine(ReviewEngine, Experience, Lifecycle, ui.App):
    """Share tested control methods without creating a Tcl/Tk interpreter."""

    def __init__(self, scheduler, discover=True, directory=None):
        self.root = scheduler
        self.directory = directory or DATA_DIR
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = self.running = self.verified = False
        self.operation = ""
        self.original = self.controller = self.timer = self.save_timer = None
        self.screen_timer = self.discovery_timer = None
        from .tuning import Performance

        self.performance = Performance()
        self.last_foreground_check = 0
        self.preferences = load_settings(self.directory)
        self.language = resolve_language(self.preferences["language"])
        self.theme = resolve_theme(self.preferences["theme"])
        self.palette = PALETTES[self.theme]
        self.view = "home"
        self.tray_icon = None
        self.manual_offer = None
        self.last_meter = None
        self.last_reliable_level = None
        self.last_reliable_at = None
        self.reliable_reading_stale = True
        self.history = deque(maxlen=180)
        self.health_events = deque(maxlen=50)
        self.pause_reasons = set()
        self.resume_pending = False
        self.pause_deadline = None
        self.pause_timer = None
        self.diagnostic = ""
        self.power_mode = "ac"
        self.sampling_budget = SamplingBudget()
        self.retry_attempt = 0
        self.displays = [{"id": "internal", "name": "Built-in display"}]
        self.wizard_eligible = discover
        from . import monitors

        monitors.select(self.preferences["display_target"])
        self.preview_enabled = False
        self.error_details = ""
        self.devices = []
        self.camera_id = self.preferences["camera_id"]
        self.calibration_id = self.preferences["calibration_id"]
        self.dark = self.preferences["dark"]
        self.light = self.preferences["bright"]
        self.camera = Value(self.preferences["camera_index"])
        self.camera_label = Value(self.t("finding"))
        self.display_value = Value("—")
        self.manual_value = Value(50)
        self.low = Value(self.preferences["low"])
        self.high = Value(self.preferences["high"])
        self.interval_ac = Value(self.preferences["interval_ac"])
        self.interval_battery = Value(self.preferences["interval_battery"])
        self.restore = Value(self.preferences["restore"])
        startup_error = None
        startup_migrated = False
        if discover and self.preferences.get("startup_defaults_revision") != 1:
            try:
                startup.set_enabled(True)
                self.preferences["startup_defaults_revision"] = 1
                startup_migrated = True
            except OSError as exc:
                startup_error = str(exc)
        self.startup_choice = Value(startup.is_enabled())
        startup_changed = self.preferences.get("startup") != self.startup_choice.get()
        self.preferences["startup"] = self.startup_choice.get()
        self.language_mode = Value(self.preferences["language"])
        self.status_title = Value("")
        self.status = Value("")
        self.status_state = ("auto_ready", "auto_welcome", {})
        self.render_status()
        self.poll_timer = scheduler.after(80, self.poll)
        self.environment_timer = scheduler.after(1500, self.sync_environment)
        if discover:
            # Normal launches already have durable preferences. Avoid loading,
            # validating, and serializing the settings file again on every start.
            if startup_migrated or startup_changed:
                self.persist()
            if startup_error:
                self.error_details = startup_error
                self.set_status("error", "startup_error")
            self.discovery_timer = scheduler.after(100, self.refresh_cameras)

        self.init_lifecycle(discover)
        self.init_review()
        self.allow_native_notifications = discover

    def work(self, function, done, operation):
        def completed(result):
            previous = self.controller.expected if self.controller else None
            resuming = operation == "test" and hasattr(self, "resume_original")
            expected = getattr(self, "resume_expected", None)
            manual = resuming and expected is not None and result != expected
            if resuming:
                self.original = result if manual else self.resume_original
                del self.resume_original
                if hasattr(self, "resume_expected"):
                    del self.resume_expected
            done(result)
            if operation == "observe" and previous is not None and result != previous:
                self.capture_preference(result)
            if operation == "test" and self.running:
                self.preferences["resume_was_running"] = True
                self.persist()
            if manual and self.running and self.controller:
                self.controller.hold_until = time.monotonic() + 180
                self.controller.preferred = result
                self.controller.manual_reference = True

        return super().work(function, completed, operation)

    def persist(self):
        from .settings import save_settings

        device = self.selected_device()
        self.preferences.update(
            low=self.low.get(),
            high=self.high.get(),
            restore=self.restore.get(),
            interval_ac=self.interval_ac.get(),
            interval_battery=self.interval_battery.get(),
            camera_id=self.camera_id,
            camera_index=self.camera.get(),
            camera_name=device["name"] if device else self.preferences["camera_name"],
        )
        if self.trial_original is not None:
            return True
        try:
            if hasattr(self, "settings_undo"):
                self.save_camera_options()
            save_settings(self.directory, self.preferences)
            if hasattr(self, "settings_undo"):
                self.record_options(self.preferences)
            return True
        except OSError as exc:
            self.error_details = str(exc)
            self.health_events.append(
                {"time": time.monotonic(), "category": "settings_write_failed"}
            )
            self.set_status("error", "error_settings")
            return False

    def build(self):
        self.render_status()

    def update_controls(self):
        pass

    def update_meter(self):
        if self.last_meter:
            from .recovery import decision_reason

            self.history.append(
                (
                    time.monotonic(),
                    self.last_meter["level"],
                    self.last_meter["target"],
                    self.last_meter["current"],
                    decision_reason(self.last_meter),
                )
            )
            self.diagnostic = self.last_meter.get("reason", "image_curve")
            if self.last_meter.get("quality", 0) >= 0.35 and self.diagnostic not in {
                "exposure_settling",
                "possible_cover",
                "unstable",
            }:
                self.last_reliable_level = round(self.last_meter["level"], 1)
                self.last_reliable_at = time.monotonic()
                self.reliable_reading_stale = False
            self.sampling_budget.observe(self.last_meter)
            self.retry_attempt = 0
            if self.last_meter.get("manual"):
                self.capture_preference(self.last_meter["current"])

    def begin_pair_cycle(self, *, immediate=False):
        if self.pause_reasons or not self.running:
            return
        power = ui.Power()
        try:
            ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power))
            self.power_mode = "ac" if power.ac == 1 else "battery"
        except AttributeError:
            self.power_mode = "ac"
        if self.controller:
            self.controller.options = dict(self.preferences)
            curve = effective_curve(self.preferences, self.power_mode)
            self.controller.image_curve = curve["curve"]
            self.controller.options["custom_points"] = copy.deepcopy(curve["points"])
            if self.preferences["power_profiles"]:
                self.controller.low, self.controller.high = self.preferences[
                    self.power_mode + "_limits"
                ]
            else:
                self.controller.low, self.controller.high = self.low.get(), self.high.get()
        base = self.interval_ac.get() if self.power_mode == "ac" else self.interval_battery.get()
        self.cycle_seconds = self.sampling_budget.interval(
            base,
            self.preferences["max_interval_" + self.power_mode],
            self.preferences["adaptive_sampling"],
        )
        super().begin_pair_cycle(immediate=immediate)

    def session_pause(self, reason, paused):
        if paused:
            self.invalidate_auxiliary_readings()
            if reason in ("sleep", "lock", "device"):
                self.reliable_reading_stale = True
            if reason == "sleep":
                self.pair_first = None
            self.pause_reasons.add(reason)
            self.resume_pending = self.resume_pending or self.running
            self.running = False
            self.cancel.set()
            for key in ("timer", "screen_timer"):
                timer = getattr(self, key, None)
                if timer is not None:
                    self.root.after_cancel(timer)
                    setattr(self, key, None)
            self.diagnostic = (
                "app_paused"
                if reason == "application"
                else "timed_paused"
                if reason == "timed"
                else "paused"
            )
            self.status_title.set(self.t("stopped"))
            self.status.set(
                (
                    "الوضع التلقائي متوقف مؤقتًا؛ السطوع محفوظ والكاميرا متوقفة."
                    if self.language == "ar"
                    else "Automatic mode paused; brightness held and camera stopped."
                )
                if reason == "timed"
                else "الكاميرا متوقفة أثناء القفل أو السكون"
                if self.language == "ar"
                else "Camera paused while locked or sleeping"
            )
        else:
            self.pause_reasons.discard(reason)
            self.try_resume()
            if not self.pause_reasons and not self.resume_pending and not self.running:
                self.finish_stop()

    def try_resume(self):
        if self.pause_reasons or not self.resume_pending:
            return
        if self.busy:
            self.root.after(200, self.try_resume)
            return
        self.resume_pending = False
        self.cancel.clear()
        # Re-verify the display and camera after resume; preserve the initial restore value.
        old = self.original
        self.resume_expected = self.controller.expected if self.controller else None
        self.verify(start_after=True)
        self.resume_original = old

    def pause_for(self, minutes):
        if minutes not in (15, 30, 60):
            raise ValueError("Invalid pause duration.")
        if not self.running and "timed" not in self.pause_reasons:
            return
        self.pause_until_ac = False
        self.clear_pause_timer()
        self.pause_deadline = time.monotonic() + minutes * 60
        self.session_pause("timed", True)
        self.pause_tick()

    def clear_pause_timer(self):
        if self.pause_timer is not None:
            self.root.after_cancel(self.pause_timer)
            self.pause_timer = None

    def pause_remaining(self):
        import math

        return (
            max(0, math.ceil(self.pause_deadline - time.monotonic()))
            if self.pause_deadline is not None
            else 0
        )

    def pause_tick(self):
        self.pause_timer = None
        if self.pause_deadline is None:
            return
        if self.pause_remaining() == 0:
            self.resume_now()
            return
        self.pause_timer = self.root.after(1000, self.pause_tick)

    def resume_now(self):
        self.pause_until_ac = False
        self.clear_pause_timer()
        self.pause_deadline = None
        self.session_pause("timed", False)

    def stop(self):
        self.invalidate_auxiliary_readings()
        if self.trial_original is not None and not self.trial_ending:
            self.end_trial(False)
            return
        self.run_requested = False
        self.startup_resume_pending = False
        self.pause_until_ac = False
        if self.device_retry_timer is not None:
            self.root.after_cancel(self.device_retry_timer)
            self.device_retry_timer = None
        self.pause_reasons.discard("device")
        if not self.exiting:
            self.preferences["resume_was_running"] = False
            self.persist()
        self.clear_pause_timer()
        self.pause_deadline = None
        self.pause_reasons.discard("timed")
        self.resume_pending = False
        super().stop()

    def finish_stop(self):
        if self.pause_reasons or self.resume_pending:
            return
        super().finish_stop()

    def learn_current(self):
        from .comfort import learned_points

        if (
            not self.last_meter
            or self.last_meter.get("quality", 0) < 0.35
            or time.monotonic() - (self.history[-1][0] if self.history else 0) > 60
        ):
            raise ValueError("Take a fresh light reading first.")
        if self.busy:
            raise ValueError("Wait for the current operation to finish.")
        points = learned_points(
            self.preferences["custom_points"],
            self.last_meter["level"],
            int(self.display_value.get()),
        )
        self.remember_curve()
        self.preferences["custom_points"] = points
        self.preferences["brightness_curve"] = "custom"
        if self.controller:
            self.controller.image_curve = "custom"
        self.persist()

    def refresh_displays(self):
        if self.busy or self.running:
            return
        from .monitors import list_displays

        self.work(list_displays, lambda displays: setattr(self, "displays", displays), "displays")

    def select_display(self, identity):
        if self.trial_original is not None:
            raise ValueError("Finish the temporary trial first.")
        if (
            self.running
            or self.busy
            or self.resume_pending
            or self.pause_reasons
            or self.original is not None
        ):
            raise ValueError("Stop automatic mode before changing settings.")
        from . import monitors

        previous = self.preferences["display_target"]
        settings = copy.deepcopy(self.preferences)
        settings["display_profiles"][previous] = {
            key: copy.deepcopy(self.preferences[key]) for key in PROFILE_KEYS
        }
        settings["display_target"] = identity
        profiles = settings["display_profiles"]
        old_route = monitors.previous_profile(identity, profiles, {d["id"] for d in self.displays})
        if old_route is not None:
            profiles[identity] = profiles.pop(old_route)
        settings.update(settings["display_profiles"].get(identity, {}))
        self.apply_preferences(settings)
        monitors.select(identity)
        self.display_value.set("—")

    def remember_curve(self):
        history = self.preferences["curve_history"]
        points = copy.deepcopy(self.preferences["custom_points"])
        if not history or history[-1] != points:
            history.append(points)
            self.preferences["curve_history"] = history[-20:]

    def undo_curve(self):
        if self.running or self.busy:
            raise ValueError("Stop automatic mode before changing settings.")
        if not self.preferences["curve_history"]:
            raise ValueError("No saved curve changes to undo.")
        self.preferences["custom_points"] = self.preferences["curve_history"].pop()
        self.preferences["brightness_curve"] = "custom"
        self.persist()

    def apply_preferences(self, settings):
        if self.trial_original is not None and not self.trial_transition:
            raise ValueError("Finish the temporary trial first.")
        if self.running or self.busy or self.resume_pending:
            raise ValueError("Stop automatic mode before changing settings.")
        from .settings import validate, save_settings

        candidate = validate(settings)
        history = copy.deepcopy(self.preferences["curve_history"])
        if candidate["custom_points"] != self.preferences["custom_points"]:
            points = copy.deepcopy(self.preferences["custom_points"])
            if not history or history[-1] != points:
                history.append(points)
        candidate["curve_history"] = history[-20:]
        if self.camera_id:
            from .lifecycle import CAMERA_KEYS

            candidate["camera_profiles"][self.camera_id] = {
                key: copy.deepcopy(candidate[key]) for key in CAMERA_KEYS
            }
        try:
            if not self.trial_transition:
                save_settings(self.directory, candidate)
        except OSError as error:
            self.error_details = str(error)
            self.health_events.append(
                {"time": time.monotonic(), "category": "settings_write_failed"}
            )
            raise ValueError("Could not save settings. Check folder permissions.") from error
        if not self.trial_transition:
            self.record_options(candidate)
        self.preferences = candidate
        self.save_camera_options()
        for key, var in (
            ("low", self.low),
            ("high", self.high),
            ("interval_ac", self.interval_ac),
            ("interval_battery", self.interval_battery),
            ("restore", self.restore),
        ):
            var.set(candidate[key])
        self.language = resolve_language(candidate["language"])
        self.theme = resolve_theme(candidate["theme"])
        self.palette = PALETTES[self.theme]
        self.controller = None
        self.verified = False
        self.manual_offer = None
        self.last_meter = None
        self.last_reliable_level = None
        self.last_reliable_at = None
        self.reliable_reading_stale = True
        self.history.clear()
        self.sampling_budget.reset()

    def apply_profile(self, name):
        from .extras import profile_settings

        settings = copy.deepcopy(self.preferences)
        settings.update(profile_settings(settings, name))
        self.apply_preferences(settings)

    def save_profile(self, name):
        name = name.strip()
        if not name or len(name) > 40 or name in ("work", "gaming", "night"):
            raise ValueError("Choose a different profile name (1–40 characters).")
        if name not in self.preferences["profiles"] and len(self.preferences["profiles"]) >= 20:
            raise ValueError("Maximum of 20 profiles reached.")
        self.preferences["profiles"][name] = {
            key: copy.deepcopy(self.preferences[key]) for key in PROFILE_KEYS
        }
        self.persist()

    def display_hold_controller(self, identity):
        if identity == self.preferences["display_target"]:
            return self.controller
        return self.secondary_displays.states.get(identity, {}).get("controller")

    def extend_display_hold(self, identity):
        controller = self.display_hold_controller(identity)
        now = time.monotonic()
        if not self.busy and controller and now < controller.hold_until < float("inf"):
            controller.hold_until += 180

    def toggle_hold_notice(self, enabled):
        previous = self.preferences["notify_hold_expiry"]
        self.preferences["notify_hold_expiry"] = enabled
        if not self.persist():
            self.preferences["notify_hold_expiry"] = previous

    def release_display_hold(self, identity):
        controller = self.display_hold_controller(identity)
        if controller is not None:
            controller.hold_until = 0
            controller.needs_anchor = True

    def hold_display_brightness(self, identity, value, minutes=3, confirm_dim=None):
        from .adaptive import AdaptiveController
        from .quality import DisplayControl

        if self.busy or self.pause_reasons or self.trial_original is not None:
            return
        if not any(display["id"] == identity for display in self.displays):
            return
        with self.secondary_work_lock:
            if identity in self.secondary_jobs:
                return
        if minutes not in (3, 15, None):
            raise ValueError("Invalid brightness hold duration.")
        control = DisplayControl(identity)

        def done(actual):
            if identity == self.preferences["display_target"]:
                self.display_value.set(str(actual))
                controller = self.controller
                if self.running:
                    self.original = actual
            else:
                record = self.secondary_displays.states.setdefault(
                    identity, dict(controller=None, original=None, retry=0)
                )
                controller = record["controller"] or AdaptiveController(mapping="image")
                record.update(controller=controller, original=actual, retry=0)
                self.secondary_displays.status[identity] = dict(
                    state="manual_hold", current=actual, target=actual
                )
            if controller is not None:
                now = time.monotonic()
                controller.observe(actual, now)
                controller.hold_until = float("inf") if minutes is None else now + minutes * 60
                controller.needs_anchor = True

        def write():
            import json
            from .recovery import write_atomic

            if value >= 10:
                return control.write(value), True
            if confirm_dim is None:
                raise ValueError("Very low brightness requires confirmation.")
            from threading import Event

            journal = self.directory / "pending-dim.json"
            if journal.exists():
                raise RuntimeError(
                    "Review the previous low brightness trial in Quick controls first."
                )
            previous = control.read()
            journal.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(
                journal, json.dumps({"display": identity, "previous": previous, "dim": value})
            )
            actual = control.write(value)
            confirmed = Event()
            self.events.put(("tray", lambda: confirm_dim(confirmed, identity), None))
            if confirmed.wait(12):
                journal.unlink(missing_ok=True)
                return actual, True
            current = control.read()
            if current == actual:
                current = control.write(previous)
            journal.unlink(missing_ok=True)
            return current, False

        def completed(result):
            actual, keep = result
            if keep:
                done(actual)

        self.work(write, completed, "quick_brightness")

    def recover_dim_trial(self, restore, done):
        import json
        from .quality import DisplayControl

        journal = self.directory / "pending-dim.json"
        if self.busy or self.running or self.resume_pending or self.pause_reasons:
            return

        def recover():
            if not journal.is_file():
                return False
            with journal.open("rb") as stream:
                pending = json.loads(stream.read(8192))
            if not restore:
                journal.unlink()
                return False
            identity, previous, dim = pending["display"], pending["previous"], pending["dim"]
            if (
                not isinstance(identity, str)
                or type(previous) is not int
                or not 0 <= previous <= 100
                or type(dim) is not int
                or not 0 <= dim < 10
                or not any(display["id"] == identity for display in self.displays)
            ):
                raise RuntimeError("The display from the interrupted trial is unavailable.")
            control = DisplayControl(identity)
            restored = control.read() == dim
            if restored:
                control.write(previous)
            journal.unlink()
            return restored

        self.work(recover, done, "recover_dim")

    def tick(self):
        # Probe only between pairs, so two different cameras never form one pair.
        now = time.monotonic()
        if (
            not self.running
            or self.busy
            or self.pause_reasons
            or not getattr(self, "meter_camera_override", None)
            or getattr(self, "pair_first", None) is not None
            or now < getattr(self, "next_primary_probe", 0)
        ):
            return super().tick()

        from .camera import sample
        from .quality import ExposureGate
        from subprocess import TimeoutExpired

        self.timer = None
        self.next_primary_probe = now + 60
        primary_id = self.camera_id
        override = self.meter_camera_override

        def probe():
            try:
                devices = [device for device in ui.list_devices() if device["id"] == primary_id]
                if len(devices) != 1:
                    return None
                chosen = devices[0]
                reading = sample(
                    chosen["index"], self.cancel, timeout=6, expected_identity=primary_id
                )
                if (
                    reading.get("confidence", 0) >= 0.35
                    and not reading.get("possibly_covered")
                    and not reading.get("exposure_unstable")
                ):
                    return chosen, reading["level"]
            except (RuntimeError, OSError, ValueError, TimeoutExpired):
                pass
            return None

        def done(result):
            if not self.running or self.pause_reasons or self.meter_camera_override is not override:
                return
            previous = getattr(self, "primary_probe_level", None)
            self.primary_probe_level = result[1] if result else None
            if result and previous is not None and abs(result[1] - previous) <= 3:
                device = result[0]
                self.devices = [d for d in self.devices if d["id"] != primary_id] + [device]
                self.choose_device(device)
                self.invalidate_auxiliary_readings()
                self.meter_camera_override = None
                self.primary_probe_level = None
                self.controller.stability = None
                self.controller.exposure_gate = ExposureGate()
                self.camera_return_controller = self.controller
            self.begin_pair_cycle(immediate=True)
            # The immediate tick would otherwise probe again after a slow capture.
            self.next_primary_probe = time.monotonic() + 60

        self.work(probe, done, "primary_camera_probe")

    def retry_camera(self):
        self.timer = None
        if not self.running or self.pause_reasons:
            return
        if self.busy:
            self.timer = self.root.after(500, self.retry_camera)
            return

        def done(devices):
            if not self.running:
                return
            primary = [device for device in devices if device["id"] == self.camera_id]
            backup = self.preferences["fallback_camera_id"]
            fallback = [
                device for device in devices if backup != self.camera_id and device["id"] == backup
            ]
            using_backup = getattr(self, "meter_camera_override", None) is not None
            use_fallback = (
                self.preferences["display_target"] != "internal"
                and len(fallback) == 1
                and (not using_backup or len(primary) != 1)
            )
            if use_fallback or len(primary) == 1:
                self.devices = devices
                self.invalidate_auxiliary_readings()
                self.meter_camera_override = fallback[0] if use_fallback else None
                if use_fallback:
                    self.primary_probe_level = None
                    self.next_primary_probe = time.monotonic() + 60
                    self.status.set(
                        "تُستخدم الكاميرا الاحتياطية للشاشة الخارجية."
                        if self.language == "ar"
                        else "Using the backup camera for the external display."
                    )
                else:
                    self.choose_device(primary[0])
                self.cancel.clear()
                self.begin_pair_cycle(immediate=True)
            else:
                self.schedule_retry(disconnected=True)

        self.work(ui.list_devices, done, "retry_devices")

    def retry_camera_now(self):
        if self.diagnostic != "camera_retry" or self.busy or self.pause_reasons or not self.running:
            return
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.retry_camera()

    def schedule_retry(self, *, disconnected=False):
        self.retry_attempt += 1
        delay = min(180, 5 * 2 ** min(self.retry_attempt - 1, 6))
        if self.timer is not None:
            self.root.after_cancel(self.timer)
        self.timer = self.root.after(delay * 1000, self.retry_camera)
        self.reliable_reading_stale = True
        self.diagnostic = "camera_retry"
        self.status_title.set(self.t("watching"))
        if disconnected:
            message = (
                f"The selected camera is disconnected. Brightness held. Retrying in {delay}s.",
                f"الكاميرا المحددة مفصولة. السطوع ثابت. إعادة المحاولة بعد {delay} ثانية.",
            )
        else:
            message = (
                f"Camera unavailable or in use. Brightness held. Retrying in {delay}s.",
                f"الكاميرا غير متاحة أو قيد الاستخدام. السطوع ثابت. إعادة المحاولة بعد {delay} ثانية.",
            )
        self.status.set(message[self.language == "ar"])

    def handle_error(self, operation, error):
        if operation == "test":
            for name in ("resume_original", "resume_expected"):
                if hasattr(self, name):
                    delattr(self, name)
        from .recovery import error_category

        category = error_category(operation, error)
        if category in (
            "permission_denied",
            "brightness_verification_failed",
            "brightness_restore_failed",
        ):
            self.run_requested = False
        if (
            self.run_requested
            and category != "permission_denied"
            and (
                operation == "test"
                or operation in ("observe", "control")
                and "camera" not in str(error).lower()
            )
        ):
            self.error_details = str(error)
            self.wait_for_devices()
            return
        self.health_events.append({"time": time.monotonic(), "category": category})
        if (
            self.running
            and category != "permission_denied"
            and (
                operation == "retry_devices"
                or (operation in ("control", "measure") and "camera" in str(error).lower())
            )
        ):
            self.error_details = str(error)
            self.cancel.clear()
            self.schedule_retry()
            return
        self.diagnostic = "camera_error" if "camera" in str(error).lower() else "display_error"
        super().handle_error(operation, error)

    def update_readings(self):
        pass

    def draw_curve(self):
        pass

    def render_status(self):
        if "device" in self.pause_reasons:
            self.status_title.set(self.t("stopped"))
            self.status.set(
                "بانتظار إعادة توصيل الجهاز المحدد؛ السطوع ثابت."
                if self.language == "ar"
                else "Waiting for the selected device to reconnect; brightness is held."
            )
            return
        if "application" in self.pause_reasons:
            self.status_title.set(self.t("stopped"))
            self.status.set(
                "متوقف مؤقتًا بسبب التطبيق الأمامي المحدد؛ السطوع ثابت."
                if self.language == "ar"
                else "Paused for selected foreground app; brightness is held."
            )
            return
        if "timed" in self.pause_reasons:
            self.status_title.set(self.t("stopped"))
            self.status.set(
                "الوضع التلقائي متوقف مؤقتًا؛ السطوع محفوظ والكاميرا متوقفة."
                if self.language == "ar"
                else "Automatic mode paused; brightness held and camera stopped."
            )
            return
        title, description, values = self.status_state
        self.status_title.set(self.t(title))
        self.status.set(self.t(description, **values))

    def show_details(self):
        QMessageBox.information(None, self.t("details"), self.error_details)

    def refresh_cameras(self):
        self.discovery_timer = None
        if self.busy or self.running:
            return
        self.cancel.clear()
        self.error_details = ""
        self.camera_label.set(self.t("finding"))

        def done(devices):
            self.devices = devices
            if self.cancel.is_set():
                self.finish_stop()
                return
            if not devices:
                self.camera_label.set(self.t("no_camera"))
                self.set_status("no_camera", "no_camera_help")
                return
            device = next((d for d in devices if d["id"] == self.camera_id), None)
            if device is None and self.camera_id:
                self.camera_label.set(self.t("no_camera"))
                return
            device = device or devices[0]
            self.choose_device(device)
            self.set_status("auto_ready", "auto_welcome")

        self.work(ui.list_devices, done, "devices")

    def apply_manual(self):
        if self.running or self.busy:
            return
        value = max(10, min(100, round(self.manual_value.get())))
        self.work(
            lambda: ui.set_checked(value),
            self.manual_applied,
            "control",
        )

    def manual_applied(self, actual):
        self.display_value.set(str(actual))
        self.capture_preference(actual)
        self.manual_offer = None
        if (
            self.last_meter
            and self.last_meter.get("quality", 0) >= 0.35
            and self.history
            and time.monotonic() - self.history[-1][0] <= 60
        ):
            self.manual_offer = (
                self.last_meter["level"],
                int(actual),
                time.monotonic(),
                self.preferences["display_target"],
            )

    def manual_offer_available(self):
        offer = self.manual_offer
        return bool(
            offer
            and time.monotonic() - offer[2] <= 60
            and str(offer[1]) == self.display_value.get()
            and offer[3] == self.preferences["display_target"]
            and not self.running
            and not self.busy
            and not self.resume_pending
        )

    def save_manual_preference(self):
        if not self.manual_offer_available():
            raise ValueError("Take a fresh light reading first.")
        from .comfort import learned_points

        candidate = copy.deepcopy(self.preferences)
        level, actual, _, _ = self.manual_offer
        candidate["custom_points"] = learned_points(candidate["custom_points"], level, actual)
        candidate["brightness_curve"] = "custom"
        self.apply_preferences(candidate)
        self.manual_offer = None

    def sync_environment(self):
        self.check_foreground()
        super().sync_environment()

    def check_foreground(self):
        from .tuning import foreground_app

        configured = self.preferences["pause_apps"]
        if not self.preferences["pause_apps_enabled"] or not configured:
            active = False
        else:
            try:
                name = foreground_app()
            except OSError:
                name = None
            if name is None:
                return  # Transient activation/access failure must not unpause a known match.
            active = name in configured
        if active != ("application" in self.pause_reasons):
            self.session_pause("application", active)
            self.render_status()

    def start(self):
        if not self.running and not self.busy:
            self.meter_camera_override = None
        self.run_requested = True
        self.check_foreground()
        if not self.pause_reasons:
            super().start()
