"""Validated, atomic per-user preferences, including legacy calibration migration."""

import copy
import ctypes
import json
import math
from pathlib import Path
from .comfort import DEFAULT_POINTS
from .i18n import LANGUAGES
from .themes import THEME_NAMES

LEGACY_DEFAULT_POINTS = [[12, 0], [15, 50], [20, 70], [25, 90], [27, 100]]


def load_curve_points(points):
    normalized = [list(point) for point in points]
    if normalized in (
        LEGACY_DEFAULT_POINTS,
        [[12, 0], [15, 12], [18, 20], [20, 70], [25, 90], [27, 100]],
    ):
        return copy.deepcopy(DEFAULT_POINTS)
    return normalized


DEFAULTS = {
    "exposure_guard": True,
    "preference_suggestions": True,
    "multi_display_enabled": False,
    "multi_display_targets": [],
    "cover_guard": True,
    "separate_power_curves": False,
    "power_curves": {
        mode: {"curve": "custom", "points": copy.deepcopy(DEFAULT_POINTS)}
        for mode in ("ac", "battery")
    },
    "resume_automatic": False,
    "resume_was_running": False,
    "reduce_motion": False,
    "update_checks": True,
    "auto_download_updates": False,
    "camera_profiles": {},
    "directional_response": False,
    "spatial_protection": False,
    "pause_apps_enabled": False,
    "pause_apps": [],
    "onboarding_done": False,
    "meter_region": [0, 0, 1, 1],
    "adaptive_sampling": False,
    "max_interval_ac": 30,
    "max_interval_battery": 60,
    "shortcuts_enabled": False,
    "profiles": {},
    "curve_history": [],
    "display_target": "internal",
    "display_profiles": {},
    "stability_guard": True,
    "deadband": 3,
    "transition_speed": "balanced",
    "custom_points": copy.deepcopy(DEFAULT_POINTS),
    "power_profiles": False,
    "ac_limits": [10, 100],
    "battery_limits": [10, 80],
    "language": "auto",
    "theme": "auto",
    "glass_tint": 50,
    "glass_defaults_revision": 1,
    "arabic_dialect": "msa",
    "tray_defaults_revision": 1,
    "startup_defaults_revision": 0,
    "brightness_curve": "custom",
    "sensitivity": "balanced",
    "minimize_tray": False,
    "close_tray": True,
    "startup": True,
    "interval_defaults_revision": 1,
    "interval_ac": 5,
    "interval_battery": 10,
    "low": 10,
    "floor_revision": 2,
    "protect_dim": True,
    "high": 80,
    "restore": True,
    "camera_id": "",
    "fallback_camera_id": "",
    "camera_cadences": {},
    "notify_hold_expiry": False,
    "display_camera_sources": {},
    "camera_name": "",
    "camera_index": 0,
    "calibration_id": "",
    "dark": None,
    "bright": None,
}


def system_language():
    # Read the explicit Windows UI override, including changes made while running.
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop") as key:
            preferred = winreg.QueryValueEx(key, "PreferredUILanguages")[0]
        if isinstance(preferred, str):
            preferred = [preferred]
        if isinstance(preferred, list) and preferred:
            code = preferred[0].split("-")[0].lower()
            return code if code in LANGUAGES and code != "auto" else "en"
    except (ImportError, OSError):
        pass
    try:
        language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return {1: "ar", 10: "es", 12: "fr", 7: "de", 22: "pt", 4: "zh", 57: "hi"}.get(
            language_id & 0x3FF, "en"
        )
    except (AttributeError, OSError):
        return "en"


def resolve_language(preference):
    return preference if preference in LANGUAGES and preference != "auto" else system_language()


def system_theme():
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            light = winreg.QueryValueEx(key, "AppsUseLightTheme")[0]
        return "light" if light else "dark"
    except (ImportError, OSError):
        return "light"


def resolve_theme(preference):
    return preference if preference in ("light", "dark", "glass", *THEME_NAMES) else system_theme()


def validate(raw):
    result = copy.deepcopy(DEFAULTS)
    if not isinstance(raw, dict):
        return result
    from .extras import valid_region, PROFILE_KEYS

    for key in (
        "exposure_guard",
        "notify_hold_expiry",
        "preference_suggestions",
        "multi_display_enabled",
        "cover_guard",
        "separate_power_curves",
        "resume_automatic",
        "resume_was_running",
        "reduce_motion",
        "update_checks",
        "auto_download_updates",
        "onboarding_done",
        "adaptive_sampling",
        "shortcuts_enabled",
        "directional_response",
        "spatial_protection",
        "pause_apps_enabled",
    ):
        if type(raw.get(key)) is bool:
            result[key] = raw[key]
    for key in ("max_interval_ac", "max_interval_battery"):
        if type(raw.get(key)) is int and 5 <= raw[key] <= 600:
            result[key] = raw[key]
    targets = raw.get("multi_display_targets", [])
    if isinstance(targets, list):
        result["multi_display_targets"] = list(
            dict.fromkeys(
                value for value in targets if isinstance(value, str) and 0 < len(value) <= 1024
            )
        )[:4]
    from .tuning import app_names

    result["pause_apps"] = app_names(raw.get("pause_apps", []))
    if valid_region(raw.get("meter_region")):
        result["meter_region"] = raw["meter_region"][:]
    if isinstance(raw.get("display_target"), str) and len(raw["display_target"]) <= 1024:
        result["display_target"] = raw["display_target"]
    sources = raw.get("display_camera_sources")
    if isinstance(sources, dict):
        result["display_camera_sources"] = {
            display: camera
            for display, camera in list(sources.items())[:20]
            if isinstance(display, str)
            and 0 < len(display) <= 1024
            and isinstance(camera, str)
            and 0 < len(camera) <= 1024
        }
    for key in ("profiles", "display_profiles"):
        profiles = raw.get(key, {})
        if isinstance(profiles, dict):
            for name, values in list(profiles.items())[:20]:
                if (
                    isinstance(name, str)
                    and 0 < len(name) <= (1024 if key == "display_profiles" else 40)
                    and isinstance(values, dict)
                ):
                    clean = validate({k: v for k, v in values.items() if k in PROFILE_KEYS})
                    profile = {k: clean[k] for k in PROFILE_KEYS if k in values}
                    # A profile can override either endpoint independently.
                    # The effective pair is checked after merging with the active settings.
                    if ("low" in values) != ("high" in values):
                        bound = "low" if "low" in values else "high"
                        value = values[bound]
                        if type(value) is int and (
                            0 <= value < 100 if bound == "low" else 0 < value <= 100
                        ):
                            profile[bound] = value
                    result[key][name] = profile
    cadences = raw.get("camera_cadences")
    if isinstance(cadences, dict):
        result["camera_cadences"] = {
            camera: cadence
            for camera, cadence in list(cadences.items())[:20]
            if isinstance(camera, str)
            and 0 < len(camera) <= 1024
            and type(cadence) is int
            and cadence in (110, 150)
        }
    from .lifecycle import CAMERA_KEYS

    camera_profiles = raw.get("camera_profiles", {})
    if isinstance(camera_profiles, dict):
        for identity, profile in list(camera_profiles.items())[:20]:
            if (
                isinstance(identity, str)
                and 0 < len(identity) <= 1024
                and isinstance(profile, dict)
            ):
                clean = validate({key: profile[key] for key in CAMERA_KEYS if key in profile})
                result["camera_profiles"][identity] = {key: clean[key] for key in CAMERA_KEYS}
    from .comfort import valid_points

    history = raw.get("curve_history", [])
    if isinstance(history, list):
        result["curve_history"] = [
            copy.deepcopy(points) for points in history[-20:] if valid_points(points)
        ]

    for key in ("stability_guard", "power_profiles"):
        if type(raw.get(key)) is bool:
            result[key] = raw[key]
    if type(raw.get("deadband")) is int and 1 <= raw["deadband"] <= 10:
        result["deadband"] = raw["deadband"]
    if raw.get("transition_speed") in ("calm", "balanced", "fast"):
        result["transition_speed"] = raw["transition_speed"]
    if valid_points(raw.get("custom_points")):
        result["custom_points"] = load_curve_points(raw["custom_points"])
    for key in ("ac_limits", "battery_limits"):
        limits = raw.get(key)
        if (
            isinstance(limits, list)
            and len(limits) == 2
            and all(type(v) is int for v in limits)
            and 0 <= limits[0] < limits[1] <= 100
        ):
            result[key] = limits[:]
    from .adaptive import CURVES

    power = raw.get("power_curves", {})
    if isinstance(power, dict):
        for mode in ("ac", "battery"):
            profile = power.get(mode)
            if (
                isinstance(profile, dict)
                and isinstance(profile.get("curve"), str)
                and profile["curve"] in CURVES
                and valid_points(profile.get("points"))
            ):
                result["power_curves"][mode] = {
                    "curve": profile["curve"],
                    "points": load_curve_points(profile["points"]),
                }
    if isinstance(raw.get("brightness_curve"), str) and raw["brightness_curve"] in CURVES:
        result["brightness_curve"] = raw["brightness_curve"]
    if raw.get("arabic_dialect") in ("msa", "jo", "eg", "gulf"):
        result["arabic_dialect"] = raw["arabic_dialect"]
    if raw.get("startup_defaults_revision") == 1:
        result["startup_defaults_revision"] = 1
    if isinstance(raw.get("language"), str) and raw["language"] in LANGUAGES:
        result["language"] = raw["language"]
    if raw.get("theme") in ("auto", "light", "dark", "glass", *THEME_NAMES):
        result["theme"] = raw["theme"]
    if type(raw.get("glass_tint")) is int and 0 <= raw["glass_tint"] <= 100:
        result["glass_tint"] = raw["glass_tint"]
        if raw["glass_tint"] == 30 and raw.get("glass_defaults_revision") != 1:
            result["glass_tint"] = 50
    if type(raw.get("startup")) is bool:
        result["startup"] = raw["startup"]
    for key in ("interval_ac", "interval_battery"):
        if type(raw.get(key)) is int and 5 <= raw[key] <= 600:
            result[key] = raw[key]
    if (
        raw.get("interval_defaults_revision") != 1
        and raw.get("interval_ac") == 15
        and raw.get("interval_battery") == 60
    ):
        result.update(interval_ac=5, interval_battery=10)
    if raw.get("sensitivity") in ("gentle", "balanced", "responsive"):
        result["sensitivity"] = raw["sensitivity"]
    for key in ("minimize_tray", "close_tray", "protect_dim"):
        if type(raw.get(key)) is bool:
            result[key] = raw[key]
    if raw.get("tray_defaults_revision") != 1:
        result["close_tray"] = True
    low, high = raw.get("low"), raw.get("high")
    if type(low) is int and type(high) is int and 0 <= low < high <= 100:
        result.update(low=low, high=high)
        # One-time migration of the former default; other personal floors stay intact.
        if low in (25, 55) and raw.get("floor_revision") != 2:
            result["low"] = 10
    if type(raw.get("restore")) is bool:
        result["restore"] = raw["restore"]
    for key in ("camera_id", "camera_name", "calibration_id", "fallback_camera_id"):
        if isinstance(raw.get(key), str):
            result[key] = raw[key]
    if type(raw.get("camera_index")) is int and raw["camera_index"] >= 0:
        result["camera_index"] = raw["camera_index"]
    for key in ("dark", "bright"):
        value = raw.get(key)
        if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 255:
            result[key] = value
    return result


def load_settings(directory: Path):
    try:
        raw = json.loads((directory / "settings.json").read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("Settings must be an object.")
        return validate(raw)
    except (OSError, ValueError):
        from .recovery import recover_settings

        recovered = recover_settings(directory)
        if recovered is not None:
            return recovered
        try:
            old = json.loads((directory / "calibration.json").read_text(encoding="utf-8"))
            return validate(
                dict(low=old.get("low"), high=old.get("high"), camera_index=old.get("camera", 0))
            )
        except (OSError, ValueError, AttributeError):
            return copy.deepcopy(DEFAULTS)


def save_settings(directory: Path, values):
    from .recovery import snapshot, write_atomic

    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / "settings.json"
    cleaned = validate(values)
    if destination.exists():
        try:
            previous = json.loads(destination.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = None
        if isinstance(previous, dict):
            if validate(previous) == cleaned:
                return
            snapshot(directory, previous, cleaned)
    write_atomic(destination, json.dumps(cleaned, ensure_ascii=False, indent=2))
