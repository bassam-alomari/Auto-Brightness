"""Linux device adapter and explicit terminal entry point."""

import argparse
import json
import os
import posixpath
from pathlib import Path
import re
import subprocess
import sys
from threading import Event
import time

from .adaptive import AdaptiveController
from .control_session import ControlSession
from .metering import average_pair
from .settings import DEFAULTS


class Backlight:
    def __init__(self, path):
        self.path = Path(path)
        self.maximum = self._read("max_brightness")
        if self.maximum < 1:
            raise ValueError("Invalid backlight maximum")

    def _read(self, key):
        return int((self.path / key).read_text(encoding="ascii"))

    def read(self):
        value = self._read("actual_brightness")
        if not 0 <= value <= self.maximum:
            raise ValueError("Invalid backlight reading")
        return round(value * 100 / self.maximum)

    def native_levels(self):
        return self._read("brightness"), self.maximum

    def set_native(self, value):
        (self.path / "brightness").write_text(str(value), encoding="ascii")

    def write(self, value):
        if type(value) is not int or not 1 <= value <= 100:
            raise ValueError("Linux backlight target must be between 1 and 100")
        raw = max(1, round(value * self.maximum / 100))
        self.set_native(raw)
        actual = self.read()
        if abs(actual - round(raw * 100 / self.maximum)) > 1:
            raise RuntimeError("Backlight readback did not match the requested value")
        return actual


class DisplayDisconnected(RuntimeError):
    pass


class DdcDisplay:
    def __init__(self, edid):
        if not re.fullmatch(r"[0-9a-fA-F]{256}", edid):
            raise ValueError("Expected the 256 hex characters of a monitor's base EDID")
        self.edid = edid.lower()

    def require_connected(self):
        matches = 0
        for path in Path("/sys/class/drm").glob("*/edid"):
            try:
                matches += path.read_bytes()[:128].hex() == self.edid
            except FileNotFoundError:
                continue
        if not matches:
            raise DisplayDisconnected("The selected display is disconnected.")
        if matches != 1:
            raise RuntimeError("The selected display EDID is ambiguous.")

    def _command(self, *args):
        self.require_connected()
        try:
            result = subprocess.run(
                ["ddcutil", "--edid", self.edid, *args],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except FileNotFoundError as error:
            raise RuntimeError("Install ddcutil to control external displays.") from error
        except PermissionError as error:
            raise RuntimeError("Permission denied when starting ddcutil.") from error
        if result.returncode:
            self.require_connected()
            output = (result.stdout + result.stderr).lower()
            if any(message in output for message in ("permission denied", "eacces")):
                raise RuntimeError("Permission denied accessing the monitor's I²C bus.")
            raise RuntimeError(
                "The monitor did not respond to DDC/CI. Check the monitor menu and cable."
            )
        return result.stdout

    def native_levels(self):
        match = re.search(r"^VCP 10 C (\d+) (\d+)$", self._command("--terse", "getvcp", "10"), re.M)
        if match:
            value, maximum = map(int, match.groups())
            if maximum > 0 and 0 <= value <= maximum:
                return value, maximum
        raise RuntimeError("Unexpected DDC brightness response")

    def read(self):
        value, maximum = self.native_levels()
        return round(value * 100 / maximum)

    def set_native(self, value):
        self._command("setvcp", "10", str(value))

    def write(self, value):
        if type(value) is not int or not 1 <= value <= 100:
            raise ValueError("Display target must be between 1 and 100")
        _, maximum = self.native_levels()
        raw = max(1, round(value * maximum / 100))
        self.set_native(raw)
        actual, new_maximum = self.native_levels()
        if actual != raw or new_maximum != maximum:
            raise RuntimeError("DDC brightness readback did not match")
        return round(actual * 100 / maximum)


def capture(path, cancelled=lambda: False):
    worker = (
        "import json,sys; from room_brightness.camera import camera_sample; "
        "print(json.dumps(camera_sample(sys.argv[1])))"
    )
    deadline = time.monotonic() + 15
    with subprocess.Popen(
        [sys.executable, "-c", worker, str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            while not cancelled() and time.monotonic() < deadline:
                try:
                    output, _ = process.communicate(timeout=0.1)
                except subprocess.TimeoutExpired:
                    continue
                if process.returncode:
                    if not Path(path).exists():
                        raise FileNotFoundError(f"Camera disconnected: {path}")
                    raise RuntimeError("Camera capture failed. Check device permissions.")
                return json.loads(output)
            if cancelled():
                raise InterruptedError("Capture stopped")
            raise TimeoutError("Camera capture timed out")
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()


class DisplaySession:
    def __init__(self, device, monitor, low, high, curve, light_range=None, *, gradual=False):
        self.device = device
        self.original = device.read()
        self.last_write = None
        self.write_ms = None
        self.write_attempts = 0
        self.controller = AdaptiveController(
            low=low,
            high=high,
            image_curve=curve,
            image_light_range=light_range,
            mapping="image",
            options=DEFAULTS.copy(),
            expected=self.original,
        )
        self.session = ControlSession(
            self.controller, device.read, self.write, monitor=monitor, gradual=gradual
        )

    def write(self, target):
        self.write_attempts += 1
        started = time.monotonic()
        self.last_write = self.device.write(target)
        self.write_ms = round((time.monotonic() - started) * 1000)
        return self.last_write

    def evaluate(self, reading, generation, cancelled):
        self.write_ms = None
        started = time.monotonic()
        decision = self.session.evaluate(reading, generation, cancelled)
        return {
            **vars(decision),
            "decision_and_io_ms": round((time.monotonic() - started) * 1000),
            "write_and_readback_ms": self.write_ms,
        }

    def restore(self):
        if self.last_write is not None and not self.controller.manual_reference:
            if self.device.read() == self.last_write:
                self.device.write(self.original)


def run_session(
    camera,
    device,
    stop,
    report,
    *,
    monitor=True,
    watch=True,
    restore=False,
    low=10,
    high=80,
    curve="custom",
    additional=(),
    light_range=None,
    adaptive_interval=True,
    metrics=None,
    wake=None,
    diagnose=None,
    paused=lambda: False,
    new_displays=tuple,
    gradual=False,
):
    def cancelled():
        return stop.is_set() or paused()

    def wait(seconds):
        if wake is None:
            return stop.wait(seconds)
        wake.wait(seconds)
        return stop.is_set()

    primary = None
    try:
        primary = DisplaySession(device, monitor, low, high, curve, light_range, gradual=gradual)
    except DisplayDisconnected:
        if not watch:
            raise
        report({"paused": "Display disconnected. Waiting for the selected display."})
    others = {}
    pending = {name: values for name, *values in additional}
    camera_path = Path(camera)
    original_camera = camera_path.stat().st_rdev if camera_path.exists() else None
    stable_camera = camera_path.is_symlink()
    waiting_for_display = primary is None
    stable_count = 0
    stable_level = None
    camera_attempts = 0
    session_started = time.monotonic()
    try:
        while not stop.is_set():
            for name, *values in new_displays():
                if name not in others:
                    pending[name] = values
            if wake is not None and wake.is_set():
                wake.clear()
                if not stop.is_set() and diagnose is not None:
                    diagnose()
            if paused():
                if wait(1):
                    break
                continue
            primary_ready = True
            if waiting_for_display:
                try:
                    if primary is None:
                        primary = DisplaySession(
                            device, monitor, low, high, curve, light_range, gradual=gradual
                        )
                    else:
                        device.require_connected()
                except DisplayDisconnected:
                    primary_ready = False
                    if not others and not pending:
                        if wait(2):
                            break
                        continue
                else:
                    waiting_for_display = False
            generation = primary.session.generation() if primary_ready else None
            capture_started = time.monotonic()
            clock = getattr(time, "CLOCK_BOOTTIME", None)
            boot_started = time.clock_gettime(clock) if clock is not None else None
            try:
                if original_camera is not None:
                    current_camera = camera_path.stat().st_rdev
                    if not stable_camera and current_camera != original_camera:
                        raise RuntimeError("Camera identity changed. Select the camera again.")
                camera_attempts += 1
                first = capture(camera, stop.is_set)
                if cancelled():
                    continue
                camera_attempts += 1
                second = capture(camera, stop.is_set)
            except FileNotFoundError:
                if not watch or not stable_camera or camera_path.exists():
                    raise
                stable_count, stable_level = 0, None
                report({"paused": "Camera disconnected. Waiting for the selected camera."})
                if wait(2):
                    return
                continue
            capture_ms = round((time.monotonic() - capture_started) * 1000)
            if (
                boot_started is not None
                and time.clock_gettime(clock) - boot_started > capture_ms / 1000 + 1
            ):
                stable_count, stable_level = 0, None
                report({"paused": "System resumed. Discarded the old camera readings."})
                continue
            if cancelled():
                continue
            reading = average_pair(first, second)
            if primary_ready:
                try:
                    row = primary.evaluate(reading, generation, cancelled)
                except DisplayDisconnected:
                    if not watch:
                        raise
                    waiting_for_display = True
                    stable_count, stable_level = 0, None
                    report({"paused": "Display disconnected. Waiting for the selected display."})
                    row = None
                else:
                    report({**row, "capture_ms": capture_ms})
            else:
                row = None
            for name, args in tuple(pending.items()):
                if stop.is_set():
                    break
                try:
                    others[name] = DisplaySession(args[0], monitor, *args[1:], gradual=gradual)
                except DisplayDisconnected:
                    continue
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                    report({"display_error": f"{name}: {error}"})
                del pending[name]
            secondary_settled = True
            for name, endpoint in others.items():
                if stop.is_set():
                    break
                try:
                    result = endpoint.evaluate(reading, endpoint.session.generation(), cancelled)
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                    report({"display_error": f"{name}: {error}"})
                    secondary_settled = False
                else:
                    report({**result, "display": name, "capture_ms": capture_ms})
                    secondary_settled &= (
                        result["current"] == result["target"] and not result["applied"]
                    )
            if waiting_for_display and not others and not pending:
                if wait(2):
                    break
                continue
            power = power_mode()
            interval = DEFAULTS["interval_" + power]
            level = reading["level"]
            settled = (
                row is not None
                and row["current"] == row["target"]
                and not row["applied"]
                and row["reason"] == "image_curve"
                and secondary_settled
            )
            if not settled or stable_level is None or abs(level - stable_level) > 3:
                stable_level = level if settled else None
                stable_count = 1 if settled else 0
            else:
                stable_count += 1
            if adaptive_interval and stable_count >= 3:
                interval *= 2
            if metrics is not None:
                metrics(
                    {
                        "camera_attempts": camera_attempts,
                        "brightness_write_attempts": (primary.write_attempts if primary else 0)
                        + sum(endpoint.write_attempts for endpoint in others.values()),
                        "elapsed_ms": round((time.monotonic() - session_started) * 1000),
                        "light_level": level,
                        "primary_target": row["target"] if row is not None else None,
                        "poll_interval_s": interval,
                        "power": power,
                    }
                )
            if not watch or wait(interval):
                break
    except InterruptedError:
        if not stop.is_set():
            raise
    finally:
        if restore:
            for name, endpoint in others.items():
                try:
                    endpoint.restore()
                except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                    report({"display_error": f"{name}: could not restore brightness: {error}"})
            try:
                if primary is not None:
                    primary.restore()
            except DisplayDisconnected as error:
                raise RuntimeError(
                    "Could not restore brightness: the display is disconnected."
                ) from error


def power_mode(root=Path("/sys/class/power_supply")):
    external = []
    for supply in root.iterdir() if root.is_dir() else ():
        try:
            if (supply / "type").read_text().strip() in {"Mains", "USB", "USB_C", "USB_PD"}:
                external.append((supply / "online").read_text().strip() == "1")
        except OSError:
            continue
    return "battery" if external and not any(external) else "ac"


def device_permissions(cameras, backlights, *, access=os.access):
    """Report basic device-node and sysfs permissions without opening hardware."""
    return {
        "cameras": {
            str(path): {
                "readable": bool(access(path, os.R_OK)),
                "writable": bool(access(path, os.W_OK)),
            }
            for path in cameras
        },
        "backlights": {
            str(path): {
                "readable": bool(access(posixpath.join(str(path), "actual_brightness"), os.R_OK)),
                "writable": bool(access(posixpath.join(str(path), "brightness"), os.W_OK)),
            }
            for path in backlights
        },
    }


def trial_brightness(device, target, keep, stop, wake, on_applied, seconds=8):
    original, maximum = device.native_levels()
    if not 0 <= original <= maximum or maximum < 1 or not 1 <= target <= 100:
        raise ValueError("Invalid brightness for trial.")
    proposed = max(1, round(target * maximum / 100))
    if proposed == original:
        return "Brightness already matches the proposed value."
    if stop.is_set():
        return "Brightness trial cancelled."

    kept = False
    try:
        device.set_native(proposed)
        if device.native_levels() != (proposed, maximum):
            raise RuntimeError("The display did not confirm the trial brightness.")
        on_applied()
        wake.wait(seconds)
        kept = keep.is_set() and not stop.is_set()
    finally:
        if not kept:
            try:
                current = device.native_levels()
                if current == (proposed, maximum):
                    device.set_native(original)
                    if device.native_levels() != (original, maximum):
                        raise RuntimeError("The original value did not match the readback.")
                elif current[1] != maximum:
                    raise RuntimeError("The display brightness range changed during the trial.")
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                raise RuntimeError(
                    f"Could not verify restoration after the brightness trial: {error}"
                ) from error
    if kept:
        return "Trial brightness kept on this display."
    if current == (proposed, maximum) or current == (original, maximum):
        return "Original brightness restored."
    return "The display brightness changed during the trial. Leaving it as set."


def check_write(device):
    original, maximum = device.native_levels()
    if not 0 < original <= maximum or maximum < 2:
        raise ValueError("Brightness must be above zero and have room to change.")
    step = max(1, round(maximum * 0.05))
    target = min(maximum, original + step) if original < maximum else max(1, original - step)
    try:
        device.set_native(target)
        if device.native_levels() != (target, maximum):
            raise RuntimeError("The display did not confirm the test brightness.")
    finally:
        try:
            device.set_native(original)
            if device.native_levels() != (original, maximum):
                raise RuntimeError("The original value did not match the readback.")
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(
                f"Could not verify restoration of original brightness: {error}"
            ) from error


def main(argv=None):
    parser = argparse.ArgumentParser(description="Experimental Linux brightness control")
    parser.add_argument("--list", action="store_true", help="List camera and backlight paths")
    parser.add_argument("--camera", type=Path)
    display = parser.add_mutually_exclusive_group()
    display.add_argument("--backlight", type=Path)
    display.add_argument("--ddc-edid")
    parser.add_argument(
        "--apply", action="store_true", help="Allow writes to the selected backlight"
    )
    parser.add_argument("--watch", action="store_true", help="Continue until Ctrl+C")
    parser.add_argument(
        "--check", action="store_true", help="Check selected devices without writing"
    )
    parser.add_argument(
        "--restore", action="store_true", help="Restore brightness on exit after an automatic write"
    )
    parser.add_argument(
        "--fixed-interval", action="store_true", help="Disable adaptive camera intervals"
    )
    parser.add_argument(
        "--metrics", action="store_true", help="Print camera attempts and target timing"
    )
    parser.add_argument(
        "--gradual",
        action="store_true",
        help="Limit brightness steps and ignore changes below 3 points",
    )
    options = parser.parse_args(argv)
    if options.check and (options.apply or options.watch):
        parser.error("--check cannot be combined with --apply or --watch.")
    if not sys.platform.startswith("linux"):
        parser.error("This entry point requires Linux.")
    if options.list:
        cameras = sorted(str(p) for p in Path("/dev/v4l/by-id").glob("*") if p.exists())
        if not cameras:
            cameras = sorted(str(p) for p in Path("/dev").glob("video[0-9]*"))
        backlights = sorted(str(p) for p in Path("/sys/class/backlight").glob("*"))
        print(
            json.dumps(
                {
                    "cameras": cameras,
                    "backlights": backlights,
                    "access": device_permissions(cameras, backlights),
                },
                indent=2,
            )
        )
        return
    if options.camera is None or not (options.backlight or options.ddc_edid):
        parser.error("Specify --camera and either --backlight or --ddc-edid.")
    if options.backlight is not None and (
        Path("/sys/class/backlight") not in options.backlight.absolute().parents
        or ".." in options.backlight.parts
    ):
        parser.error("Select a backlight under /sys/class/backlight.")
    try:
        device = DdcDisplay(options.ddc_edid) if options.ddc_edid else Backlight(options.backlight)
        current = device.read()
        if options.check:
            reading = capture(options.camera)
            print(
                json.dumps(
                    {
                        "camera": str(options.camera),
                        "display": str(options.backlight or "DDC/CI"),
                        "current": current,
                        "camera_level": reading["level"],
                        "power": power_mode(),
                        "write_tested": False,
                    }
                )
            )
            return
        run_session(
            options.camera,
            device,
            Event(),
            lambda row: print(json.dumps(row), flush=True),
            monitor=not options.apply,
            watch=options.watch,
            restore=options.restore,
            adaptive_interval=not options.fixed_interval,
            gradual=options.gradual,
            metrics=(lambda row: print(json.dumps({"metrics": row}), flush=True))
            if options.metrics
            else None,
        )
    except KeyboardInterrupt:
        return
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        parser.exit(1, str(error) + "\n")


if __name__ == "__main__":
    main()
