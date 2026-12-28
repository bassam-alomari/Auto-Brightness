"""Windows CIM brightness control; no WMIC executable is required."""

import os
import subprocess
from collections.abc import Callable
from time import monotonic

from .paths import RESOURCE_DIR


cim_retry_at = 0.0


def brightness(value: int | None = None, display=None) -> int:
    if value is not None and (type(value) is not int or not 0 <= value <= 100):
        raise ValueError("Brightness must be an integer between 0 and 100.")
    if os.name != "nt":
        raise RuntimeError("Brightness control requires Windows.")
    from . import monitors

    identity = monitors.selected_target if display is None else display
    if identity != "internal":
        from .ddc_worker import request

        return request(identity, operation="brightness", value=value)
    global cim_retry_at
    if os.environ.get("AUTO_BRIGHTNESS_REUSE_CIM") != "0" and monotonic() >= cim_retry_at:
        from .cim_worker import worker

        try:
            return worker.request(value, timeout=4)
        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            cim_retry_at = monotonic() + 60
            if value is not None:
                raise
    args = [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(RESOURCE_DIR / "brightness.ps1"),
        "-Action",
        "read" if value is None else "set",
    ]
    if value is not None:
        if type(value) is not int or not 0 <= value <= 100:
            raise ValueError("Brightness must be an integer between 0 and 100.")
        args += ["-Value", str(value)]
    result = subprocess.run(
        args, capture_output=True, text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "CIM brightness control failed.")
    try:
        actual = int(result.stdout.strip())
    except ValueError as exc:
        raise RuntimeError("Windows returned an invalid brightness reading.") from exc
    if not 0 <= actual <= 100:
        raise RuntimeError("Windows returned brightness outside 0–100%.")
    return actual


def set_checked(value: int, control: Callable = brightness) -> int:
    actual = control(value)
    if actual != value:
        from . import monitors

        if (
            monitors.selected_target != "internal"
            and abs(actual - value) <= monitors.quantization_error
        ):
            return actual
        raise RuntimeError("Brightness readback does not match the requested value.")
    return actual


def verify_control(control: Callable = brightness, original: int | None = None) -> int:
    """Always attempt restoration, even if the test write or readback fails."""
    original = control() if original is None else original
    test_value = original + 5 if original <= 95 else original - 5
    try:
        set_checked(test_value, control)
    finally:
        try:
            set_checked(original, control)
        except Exception as exc:
            raise RuntimeError(
                "Could not confirm restoration. Restore brightness manually."
            ) from exc
    return original


def smooth_to(start, target, cancel, progress, duration=4, display=None):
    """Cancellable verified transitions for the selected internal or external display."""
    if (
        type(duration) is not int
        or duration not in (1, 4, 8)
        or type(start) is not int
        or type(target) is not int
        or not 0 <= start <= 100
        or not 0 <= target <= 100
    ):
        raise ValueError("Invalid brightness transition.")
    from . import monitors

    identity = monitors.selected_target if display is None else display
    if identity != "internal":
        from .ddc_worker import request

        return request(
            identity,
            operation="smooth",
            start=start,
            target=target,
            duration=duration,
            cancel=cancel,
            progress=progress,
        )
    import queue
    import threading
    import time

    if duration not in (1, 4, 8):
        raise ValueError("Invalid transition duration.")
    if not 0 <= start <= 100 or not 0 <= target <= 100:
        raise ValueError("Brightness outside 0–100%.")
    process = subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(RESOURCE_DIR / "smooth.ps1"),
            "-Start",
            str(start),
            "-Target",
            str(target),
            "-Duration",
            str(duration),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    lines = queue.Queue()

    def read():
        try:
            for line in process.stdout:
                lines.put(line.strip())
        finally:
            lines.put(None)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    actual = start
    manual = False
    error = None
    deadline = time.monotonic() + 120
    try:
        while True:
            if cancel.is_set():
                process.terminate()
                process.wait(timeout=5)
                # Cancel any remaining native fade by reapplying its current level.
                actual = brightness(display=display) if display is not None else brightness()
                if display is not None:
                    if brightness(actual, display=display) != actual:
                        raise RuntimeError("Brightness readback mismatch while cancelling.")
                else:
                    set_checked(actual)
                break
            if time.monotonic() > deadline:
                raise RuntimeError("Brightness transition timed out.")
            try:
                line = lines.get(timeout=0.05)
            except queue.Empty:
                continue
            if line is None:
                break
            if line.startswith(("P ", "M ")):
                value = int(line[2:])
                if not 0 <= value <= 100:
                    raise RuntimeError("Invalid brightness readback.")
                actual = value
                manual = line.startswith("M ")
                if not manual:
                    progress(actual)
            elif line.startswith("E "):
                error = line[2:]
        process.wait(timeout=5)
        if not cancel.is_set() and (error or process.returncode):
            raise RuntimeError(error or "Brightness transition failed.")
        return actual, manual
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=5)
        reader.join(timeout=1)
        process.stdout.close()
