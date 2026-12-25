"""Explicit multi-display coordination and non-persistent, review-only learning evidence."""

import time
from threading import Event, Lock, Thread
from .quality import MultiDisplays, PreferenceEvidence
from .experience import effective_curve


class ReviewEngine:
    def init_review(self):
        self.secondary_displays = MultiDisplays()
        self.preference_evidence = PreferenceEvidence()
        self.aux_meter_lock = Lock()
        self.aux_meter_pending = set()
        self.aux_meter_readings = {}
        self.aux_meter_cursor = 0
        self.aux_meter_backoff = {}
        self.aux_meter_session = Event()

    def invalidate_auxiliary_readings(self):
        with self.aux_meter_lock:
            self.aux_meter_session.set()
            self.aux_meter_session = Event()
            self.aux_meter_readings.clear()
            self.aux_meter_backoff.clear()

    def auxiliary_retry_delay(self, identity):
        camera = self.preferences["display_camera_sources"].get(identity)
        with self.aux_meter_lock:
            state = self.aux_meter_backoff.get(camera)
            if state and state[0] is self.controller:
                return max(0, state[2] - time.monotonic())
        return 0

    def auxiliary_reading_age(self, identity):
        camera = self.preferences["display_camera_sources"].get(identity)
        active = getattr(self, "meter_camera_override", None) or self.selected_device()
        if not camera or (active and active["id"] == camera):
            return None
        with self.aux_meter_lock:
            cached = self.aux_meter_readings.get(camera)
            if cached and cached[1] is self.controller:
                return max(0, time.monotonic() - cached[0])
        return float("inf")

    @property
    def multi_active(self):
        return self.preferences.get("multi_display_enabled", False) and any(
            identity != self.preferences["display_target"]
            for identity in self.preferences.get("multi_display_targets", [])
        )

    def update_secondaries(self, reading):
        from .camera import sample

        sources = self.preferences.get("display_camera_sources", {})
        active = getattr(self, "meter_camera_override", None) or self.selected_device()
        controller = self.controller
        session = self.aux_meter_session

        def capture(camera, index):
            measurement = None
            try:
                cadence = self.preferences.get("camera_cadences", {}).get(camera)
                measurement = sample(
                    index, session, timeout=6, expected_identity=camera, cadence=cadence
                )
            except (RuntimeError, OSError, ValueError):
                pass
            finally:
                with self.aux_meter_lock:
                    self.aux_meter_pending.discard(camera)
                    if session is self.aux_meter_session and not session.is_set():
                        if measurement is not None and not self.cancel.is_set():
                            self.aux_meter_readings[camera] = (
                                time.monotonic(),
                                controller,
                                measurement,
                            )
                            self.aux_meter_backoff.pop(camera, None)
                        else:
                            self.aux_meter_readings.pop(camera, None)
                            if not self.cancel.is_set() and self.controller is controller:
                                previous = self.aux_meter_backoff.get(camera)
                                faults = (
                                    previous[1] + 1 if previous and previous[0] is controller else 1
                                )
                                retry = time.monotonic() + min(60, 5 * 2 ** min(faults - 1, 4))
                                self.aux_meter_backoff[camera] = (controller, faults, retry)

        def meter(identity):
            if session.is_set():
                return None
            camera = sources.get(identity)
            if camera is None or (active and camera == active["id"]):
                return reading
            devices = [device for device in self.devices if device["id"] == camera]
            if len(devices) != 1 or self.cancel.is_set():
                return None
            now = time.monotonic()
            with self.aux_meter_lock:
                cached = self.aux_meter_readings.get(camera)
                age = now - cached[0] if cached and cached[1] is controller else float("inf")
                backoff = self.aux_meter_backoff.get(camera)
                waiting = backoff and backoff[0] is controller and now < backoff[2]
                if (
                    age >= 5
                    and not waiting
                    and camera not in self.aux_meter_pending
                    and len(self.aux_meter_pending) < 2
                ):
                    self.aux_meter_pending.add(camera)
                    Thread(target=capture, args=(camera, devices[0]["index"]), daemon=True).start()
                return cached[2] if age <= 12 else None

        preferences = self.preferences
        targets = preferences["multi_display_targets"]
        if sources and targets:
            # Give devices skipped by the two-worker cap the next first chance.
            offset = self.aux_meter_cursor % len(targets)
            self.aux_meter_cursor = (offset + 1) % len(targets)
            preferences = {
                **preferences,
                "multi_display_targets": targets[offset:] + targets[:offset],
            }
        self.secondary_displays.process(
            reading,
            preferences,
            self.power_mode,
            self.cancel,
            meter=meter if sources else None,
        )

    def handle_error(self, operation, error):
        super().handle_error(operation, error)
        if not self.running and not self.resume_pending and not self.pause_reasons:
            if self.busy and self.operation == "restore":
                self.root.after(100, self.restore_after_error)
            else:
                self.restore_after_error()

    def restore_after_error(self):
        if (
            self.running
            or self.resume_pending
            or self.pause_reasons
            or not self.secondary_displays.states
        ):
            return
        if self.busy:
            self.root.after(100, self.restore_after_error)
            return
        self.restore_secondary_displays()

    def restore_secondary_displays(self, done=lambda _: None):
        def completed(results):
            if "restore_failed" in results.values():
                self.health_events.append(
                    dict(time=time.monotonic(), category="secondary_restore_failed")
                )
            done(results)

        enabled = self.restore.get()
        self.work(lambda: self.secondary_displays.restore(enabled), completed, "restore_multi")

    def finish_stop(self):
        if self.busy:
            return
        if hasattr(self, "secondary_displays") and self.secondary_displays.states:

            def done(results):
                if "restore_failed" in results.values():
                    self.health_events.append(
                        dict(time=time.monotonic(), category="secondary_restore_failed")
                    )
                self.finish_stop()

            self.work(
                lambda: self.secondary_displays.restore(self.restore.get()), done, "restore_multi"
            )
            return
        super().finish_stop()

    def capture_preference(self, value):
        meter = self.last_meter
        if (
            self.trial_original is not None
            or not self.preferences["preference_suggestions"]
            or not meter
            or not self.history
        ):
            return
        self.refresh_power()
        now = time.monotonic()
        if (
            now - self.history[-1][0] > 60
            or meter.get("quality", 0) < 0.35
            or meter.get("reason") in ("exposure_settling", "possible_cover", "uncertain")
        ):
            return
        context = (self.camera_id, self.preferences["display_target"], self.power_mode)
        self.preference_evidence.observe(meter["level"], int(value), context, now)

    def suggested_curve(self):
        self.refresh_power()
        curve = effective_curve(self.preferences, self.power_mode)
        if curve["curve"] != "custom":
            return None
        context = (self.camera_id, self.preferences["display_target"], self.power_mode)
        return self.preference_evidence.proposal(curve["points"], context, time.monotonic())
