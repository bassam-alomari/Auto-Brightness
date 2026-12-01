"""Validate portable settings for the Linux preview."""

import json
import re

from .adaptive import CURVES, valid_light_range

MAX_BACKUP_BYTES = 256 * 1024


def display_key(value):
    return isinstance(value, str) and (
        re.fullmatch(r"edid:[0-9a-f]{256}", value) is not None
        or re.fullmatch(r"/sys/class/backlight/[A-Za-z0-9_-][A-Za-z0-9_.:-]*", value) is not None
    )


def camera_key(value):
    return (
        isinstance(value, str)
        and re.fullmatch(r"/dev/(?:video[0-9]+|v4l/by-id/[A-Za-z0-9_-][A-Za-z0-9_.:+-]*)", value)
        is not None
    )


def validate_preferences(settings):
    if not isinstance(settings, dict):
        raise ValueError("Missing Linux settings.")
    selected = settings.get("display")
    camera = settings.get("camera")
    edid = settings.get("edid", "")
    additional = settings.get("additional_displays", [])
    profiles = settings.get("display_profiles", {})
    calibrations = settings.get("camera_calibrations", {})
    if selected != "ddc" and not display_key(selected):
        raise ValueError("Invalid primary display in backup.")
    if camera is not None and not camera_key(camera):
        raise ValueError("Invalid camera in backup.")
    if not isinstance(edid, str) or (selected == "ddc" and not display_key("edid:" + edid.lower())):
        raise ValueError("Invalid external display ID in backup.")
    if not isinstance(additional, list) or not all(map(display_key, additional)):
        raise ValueError("Invalid additional displays in backup.")
    if not isinstance(profiles, dict) or not isinstance(calibrations, dict):
        raise ValueError("Invalid profiles or calibrations in backup.")
    cleaned = {}
    for key, profile in profiles.items():
        if not display_key(key) or not isinstance(profile, dict):
            raise ValueError("Invalid display profile in backup.")
        low, high, curve = profile.get("low"), profile.get("high"), profile.get("curve")
        if (
            type(low) is not int
            or type(high) is not int
            or not 1 <= low < high <= 100
            or not isinstance(curve, str)
            or curve not in CURVES
        ):
            raise ValueError("Invalid brightness limits or curve in backup.")
        cleaned[key] = {"low": low, "high": high, "curve": curve}
    for key, values in calibrations.items():
        if (
            not display_key(key)
            or not isinstance(values, dict)
            or any(
                not camera_key(name) or not valid_light_range(reading)
                for name, reading in values.items()
            )
        ):
            raise ValueError("Invalid camera calibration in backup.")
    return dict(
        camera=camera,
        display=selected,
        edid=edid if selected == "ddc" else "",
        additional_displays=sorted(set(additional)),
        display_profiles=cleaned,
        camera_calibrations=calibrations,
    )


def read_backup(path):
    with path.open("rb") as source:
        raw = source.read(MAX_BACKUP_BYTES + 1)
    if len(raw) > MAX_BACKUP_BYTES:
        raise ValueError("The backup is too large.")
    document = json.loads(raw)
    if (
        not isinstance(document, dict)
        or document.get("app") != "Auto Brightness Linux"
        or type(document.get("format")) is not int
        or document["format"] != 1
    ):
        raise ValueError("Choose an Auto Brightness Linux settings backup.")
    return validate_preferences(document.get("settings"))
