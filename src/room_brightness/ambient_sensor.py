"""Opt-in Windows ambient sensor control without opening a camera."""

import math
import subprocess
import time

from .brightness import brightness

READ_SENSOR = """
$ErrorActionPreference = 'Stop'
$sensor = [Windows.Devices.Sensors.LightSensor,Windows.Devices.Sensors,ContentType=WindowsRuntime]::GetDefault()
if ($null -eq $sensor) { throw 'No Windows ambient light sensor is available.' }
$sample = $sensor.GetCurrentReading()
if ($null -eq $sample) { throw 'The ambient light sensor has no reading.' }
$sample.IlluminanceInLux.ToString([Globalization.CultureInfo]::InvariantCulture)
"""


def read_lux():
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", READ_SENSOR],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Windows light sensor did not respond.") from error
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Could not read the ambient light sensor.")
    value = float(result.stdout.strip())
    if not math.isfinite(value) or value < 0:
        raise ValueError("The sensor returned an invalid lux reading.")
    return value


def lux_target(lux):
    # Logarithmic response gives dim rooms more resolution than bright daylight.
    return round(10 + 70 * min(1, math.log1p(lux) / math.log1p(500)))


def run_sensor(mode):
    if mode == "check":
        lux = read_lux()
        print(f"{lux:.1f} lux; suggested brightness {lux_target(lux)}%")
        return
    expected = brightness(display="internal")
    while True:
        lux = read_lux()
        current = brightness(display="internal")
        if current != expected:
            print("Brightness changed outside this command. Automatic sensor control stopped.")
            return
        target = lux_target(lux)
        if abs(target - current) >= 3:
            expected = brightness(target, display="internal")
            if expected != target:
                raise RuntimeError("Brightness readback did not match the sensor target.")
        print(f"{lux:.1f} lux; brightness {expected}%", flush=True)
        time.sleep(10)
