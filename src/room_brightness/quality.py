"""Exposure settling, bounded preference evidence and explicit secondary display sessions."""

import copy
import math
import time
from collections import deque


def number(value):
    return type(value) in (float, int) and math.isfinite(value)


class ExposureGate:
    def __init__(self):
        self.previous = None
        self.settling = False
        self.stable = 0
        self.fallback_levels = deque(maxlen=3)

    def allow(self, reading):
        exposure = reading.get("exposure")
        gain = reading.get("gain")
        current = (exposure if number(exposure) else None, gain if number(gain) else None)
        unstable = reading.get("exposure_unstable") is True
        if self.previous:
            a, b = self.previous
            unstable |= number(exposure) and number(a) and abs(exposure - a) > 0.25
            unstable |= number(gain) and number(b) and abs(gain - b) > max(2, abs(b) * 0.1)
        self.previous = current
        if unstable:
            self.fallback_levels.clear()
            self.settling = True
            self.stable = 0
            return False
        if self.settling:
            if current == (None, None):
                level = reading.get("level")
                confidence = reading.get("confidence")
                if number(level) and number(confidence) and confidence >= 0.75:
                    self.fallback_levels.append(level)
                else:
                    self.fallback_levels.clear()
                if (
                    len(self.fallback_levels) == 3
                    and max(self.fallback_levels) - min(self.fallback_levels) <= 2
                ):
                    self.settling = False
                    self.fallback_levels.clear()
                    return True
                self.stable = 0
                return False
            self.fallback_levels.clear()
            self.stable += 1
            if self.stable < 2:
                return False
            self.settling = False
        return True


class PreferenceEvidence:
    def __init__(self):
        self.samples = deque(maxlen=60)
        self.last_context = None
        self.last_time = -math.inf

    def observe(self, level, value, context, now):
        if (
            not number(level)
            or not 12 < level < 254
            or type(value) is not int
            or not 0 <= value <= 100
        ):
            return
        # Repeated callbacks for one adjustment do not become independent evidence.
        if any(row[3] == context and 0 <= now - row[0] < 30 for row in self.samples):
            return
        self.samples.append((now, level, value, context))
        self.last_context, self.last_time = context, now

    def proposal(self, points, context, now):
        from .comfort import learned_points, target
        import statistics

        recent = [row for row in self.samples if row[3] == context and 0 <= now - row[0] <= 86400]
        if len(recent) < 3:
            return None
        anchor = recent[-1][1]
        cluster = [row for row in recent if abs(row[1] - anchor) <= 1.5]
        if len(cluster) < 3:
            return None
        level = statistics.median(row[1] for row in cluster)
        values = [row[2] for row in cluster]
        if max(values) - min(values) > 12:
            return None
        wanted = round(statistics.median(values))
        if abs(target(level, 0, 100, points) - wanted) < 3:
            return None
        try:
            return learned_points(points, level, wanted)
        except ValueError:
            return None


class DisplayControl:
    def __init__(self, identity, performance=None):
        self.identity = identity
        self.performance = performance

    def read(self):
        from .brightness import brightness

        if self.performance and self.identity != "internal":
            return self.performance.measure_display(
                self.identity, "ddc_read", brightness, display=self.identity
            )
        return brightness(display=self.identity)

    def write(self, value):
        from .brightness import brightness

        if self.performance and self.identity != "internal":
            actual = self.performance.measure_display(
                self.identity, "ddc_write", brightness, value, display=self.identity
            )
        else:
            actual = brightness(value, display=self.identity)
        if self.identity == "internal" and actual != value:
            raise RuntimeError("Brightness readback mismatch.")
        return actual

    def verify(self):
        old = self.read()
        try:
            self.write(old + 5 if old <= 95 else old - 5)
        finally:
            self.write(old)
        return old

    def smooth(self, current, wanted, cancel, progress, duration):
        from .brightness import smooth_to

        return smooth_to(current, wanted, cancel, progress, duration, display=self.identity)


class MultiDisplays:
    def __init__(self, performance=None, directory=None):
        self.performance = performance
        self.states = {}
        self.status = {}
        self.profile_cache = {}
        import json

        self.restore_journal = directory / "pending-external-restore.json" if directory else None
        self.pending_restore = {}
        if self.restore_journal:
            try:
                with self.restore_journal.open("rb") as stream:
                    payload = json.loads(stream.read(65537))
                self.pending_restore = {
                    key: tuple(pair)
                    for key, pair in payload.items()
                    if 0 < len(key) <= 1024
                    and isinstance(pair, list)
                    and len(pair) == 2
                    and all(type(value) is int and 0 <= value <= 100 for value in pair)
                }
            except (OSError, ValueError, AttributeError):
                pass
        self.status.update({key: {"state": "restore_failed"} for key in self.pending_restore})

    def save_restore_journal(self):
        import json
        import logging
        from .recovery import write_atomic

        if self.restore_journal:
            try:
                self.restore_journal.parent.mkdir(parents=True, exist_ok=True)
                write_atomic(self.restore_journal, json.dumps(dict(self.pending_restore)))
            except OSError:
                logging.getLogger(__name__).warning(
                    "Could not save pending brightness restoration."
                )

    def process(self, reading, preferences, power, cancel, now=None, factory=None, meter=None):
        from .adaptive import AdaptiveController
        from .experience import effective_curve
        from .tuning import transition_duration
        from .settings import validate
        from .extras import PROFILE_KEYS

        now = time.monotonic() if now is None else now
        targets = (
            preferences["multi_display_targets"] if preferences["multi_display_enabled"] else []
        )
        for identity in targets:
            if identity == preferences["display_target"] or cancel.is_set():
                continue
            if self.pending_restore.pop(identity, None) is not None:
                self.save_restore_journal()
            record = self.states.setdefault(identity, dict(controller=None, original=None, retry=0))
            if now < record["retry"]:
                continue
            measurement = meter(identity) if meter else reading
            if measurement is None or cancel.is_set():
                self.status[identity] = dict(state="camera_unavailable")
                continue
            control = factory(identity) if factory else DisplayControl(identity, self.performance)
            try:
                current = control.read()
                if cancel.is_set():
                    continue
                if record["controller"] is None:
                    record["original"] = control.verify()
                    record["controller"] = AdaptiveController(mapping="image", expected=current)
                inputs = {key: preferences[key] for key in PROFILE_KEYS}
                inputs.update(preferences["display_profiles"].get(identity, {}))
                cached = self.profile_cache.get(identity)
                if cached is None or cached[0] != inputs:
                    cached = (copy.deepcopy(inputs), validate(inputs))
                    self.profile_cache[identity] = cached
                profile = cached[1]
                curve = effective_curve(profile, power)
                controller = record["controller"]
                controller.low, controller.high = (
                    profile[power + "_limits"]
                    if profile["power_profiles"]
                    else (profile["low"], profile["high"])
                )
                controller.options = {**profile, "custom_points": curve["points"]}
                controller.image_curve = curve["curve"]
                wanted = controller.update(measurement, current, now)
                if now < controller.hold_until:
                    record["original"] = current
                if wanted != current and not cancel.is_set():
                    current, manual = control.smooth(
                        current,
                        wanted,
                        cancel,
                        controller.committed,
                        transition_duration(profile, current, wanted),
                    )
                    if manual:
                        controller.observe(current, time.monotonic())
                        record["original"] = current
                    else:
                        controller.committed(current)
                record["failures"] = 0
                record["retry"] = 0
                self.status[identity] = dict(
                    state="manual_hold"
                    if now < controller.hold_until
                    else controller.reason or "following",
                    current=current,
                    target=wanted,
                )
            except Exception as error:
                from .recovery import error_category

                category = error_category("control", error)
                record["failures"] = record.get("failures", 0) + 1
                delay = min(60, 5 * 2 ** min(record["failures"] - 1, 4))
                record["retry"] = (
                    math.inf
                    if category
                    in (
                        "permission_denied",
                        "brightness_verification_failed",
                        "brightness_restore_failed",
                    )
                    else now + delay
                )
                self.status[identity] = dict(
                    state=category,
                    waiting_for_display=math.isfinite(record["retry"]),
                    retry_at=record["retry"] if math.isfinite(record["retry"]) else None,
                )

    def restore(self, enabled, cancel=None, factory=None):
        from concurrent.futures import ThreadPoolExecutor
        from .recovery import error_category

        def restore_one(item):
            identity, record = item
            if (
                record["original"] is None
                and self.status.get(identity, {}).get("state") == "brightness_verification_failed"
            ):
                return identity, "restore_failed", "brightness_verification_failed"
            if not enabled or record["original"] is None:
                return identity, None, None
            try:
                control = (
                    factory(identity) if factory else DisplayControl(identity, self.performance)
                )
                current = control.read()
                controller = record["controller"]
                if controller and controller.observe(current, time.monotonic()):
                    return identity, "manual_preserved", None
                control.write(record["original"])
                return identity, "restored", None
            except Exception as error:
                return identity, "restore_failed", error_category("restore", error)

        with ThreadPoolExecutor(max_workers=8) as executor:
            outcomes = list(executor.map(restore_one, self.states.items()))
        results = {identity: state for identity, state, _ in outcomes if state}
        for identity, state, _ in outcomes:
            record = self.states[identity]
            controller = record["controller"]
            if state == "restore_failed" and record["original"] is not None and controller:
                if controller.expected is not None:
                    self.pending_restore[identity] = (record["original"], controller.expected)
        self.save_restore_journal()
        self.states.clear()
        self.profile_cache.clear()
        self.status = {identity: dict(state=state) for identity, state in results.items()}
        for identity, _, reason in outcomes:
            if reason:
                self.status[identity]["reason"] = reason
        return results

    def retry_restore(self, identity, factory=None):
        from .recovery import error_category

        previous, expected = self.pending_restore[identity]
        try:
            control = factory(identity) if factory else DisplayControl(identity, self.performance)
            current = control.read()
            if current == expected and current != previous:
                control.write(previous)
            state = "restored" if current in (expected, previous) else "manual_preserved"
        except (RuntimeError, OSError) as error:
            self.status[identity] = dict(
                state="restore_failed", reason=error_category("restore", error)
            )
            return
        self.pending_restore.pop(identity)
        self.save_restore_journal()
        self.status[identity] = dict(state=state)
