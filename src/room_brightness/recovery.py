"""Bounded atomic settings snapshots and redacted diagnostic reports."""

from datetime import datetime, timezone
from pathlib import Path
import json
import os
import uuid
import time

KEEP_BACKUPS = 10
DECISION_REASONS = {
    "image_curve": ("Following the brightness curve.", "السطوع يتبع المنحنى."),
    "manual_hold": ("Keeping your manual brightness.", "السطوع ثابت على اختيارك اليدوي."),
    "deadband": ("The change was too small to apply.", "التغيّر صغير، فبقي السطوع ثابتًا."),
    "uncertain": ("Waiting for a reliable reading.", "بانتظار قراءة موثوقة."),
    "transient": ("The two light readings differed.", "اختلفت قراءتا الإضاءة."),
    "confirming_change": ("Confirming a large change.", "جارٍ تأكيد تغيّر كبير في الإضاءة."),
    "exposure_settling": (
        "Waiting for camera exposure to settle.",
        "بانتظار استقرار تعريض الكاميرا.",
    ),
    "possible_cover": ("The camera may be covered.", "قد تكون الكاميرا مغطّاة."),
}


def decision_reason(meter):
    reason = (meter or {}).get("reason")
    return reason if isinstance(reason, str) and reason in DECISION_REASONS else "unknown"


def write_atomic(path, text):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def snapshot(directory, previous, new):
    from .settings import validate

    if validate(previous) == validate(new):
        return
    folder = directory / "settings-backups"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    document = {
        "app": "Auto Brightness",
        "format": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "settings": validate(previous),
    }
    file = folder / ("settings-" + stamp + "-" + uuid.uuid4().hex[:8] + ".json")
    write_atomic(file, json.dumps(document, ensure_ascii=False, indent=2))
    files = sorted(folder.glob("settings-*.json"), key=lambda path: path.name, reverse=True)
    for expired in files[KEEP_BACKUPS:]:
        expired.unlink()


def list_backups(directory):
    rows = []
    for file in sorted((directory / "settings-backups").glob("settings-*.json"), reverse=True):
        try:
            document = read_backup(directory, file.name)
            rows.append(
                {
                    "name": file.name,
                    "created_utc": document["created_utc"],
                    "low": document["settings"]["low"],
                    "high": document["settings"]["high"],
                }
            )
        except (OSError, ValueError, KeyError):
            continue
    return rows[:KEEP_BACKUPS]


def read_backup(directory, name):
    if (
        not isinstance(name, str)
        or Path(name).name != name
        or not name.startswith("settings-")
        or not name.endswith(".json")
    ):
        raise ValueError("Invalid backup name.")
    file = directory / "settings-backups" / name
    if file.is_symlink() or file.stat().st_size > 262144:
        raise ValueError("Invalid backup file.")
    document = json.loads(file.read_text(encoding="utf-8"))
    if (
        not isinstance(document, dict)
        or document.get("app") != "Auto Brightness"
        or document.get("format") != 1
        or not isinstance(document.get("settings"), dict)
        or not isinstance(document.get("created_utc"), str)
    ):
        raise ValueError("Invalid settings backup.")
    from .settings import validate

    document["settings"] = validate(document["settings"])
    return document


def recover_settings(directory):
    try:
        backups = list_backups(directory)
    except OSError:
        return None
    for backup in backups:
        try:
            return read_backup(directory, backup["name"])["settings"]
        except (OSError, ValueError):
            continue
    return None


def restore_preferences(directory, name, current):
    import copy
    from .extras import PORTABLE_KEYS
    from .settings import validate

    old = read_backup(directory, name)["settings"]
    result = copy.deepcopy(current)
    for key in (*PORTABLE_KEYS, "close_tray", "minimize_tray"):
        result[key] = copy.deepcopy(old[key])
    return validate(result)


def error_category(operation, message):
    lower = str(message).lower()
    if any(
        word in lower
        for word in (
            "permission denied",
            "access denied",
            "access is denied",
            "camera access blocked",
            "denied by privacy",
            "disabled by policy",
        )
    ):
        return "permission_denied"
    if "camera" in lower or operation in ("devices", "retry_devices", "measure"):
        if "disconnect" in lower or "reorder" in lower:
            return "camera_disconnected"
        if "timed out" in lower or "timeout" in lower:
            return "camera_timeout"
        return "camera_unavailable"
    if "readback" in lower or "restoration" in lower:
        return "brightness_verification_failed"
    if operation == "displays" or "monitor" in lower:
        return "display_unavailable"
    if operation in ("settings", "persist"):
        return "settings_write_failed"
    if operation == "restore":
        return "brightness_restore_failed"
    return "display_control_failed"


def compare_curve(report, curve):
    """Compare exported targets with a candidate curve before runtime guards."""
    from .adaptive import CURVES, image_target

    if curve not in CURVES or curve == "custom":
        raise ValueError("Choose a built-in comparison curve.")
    if not isinstance(report, dict) or report.get("app") != "Auto Brightness":
        raise ValueError("Choose an Auto Brightness diagnostics report.")
    control, readings = report.get("control"), report.get("readings")
    if not isinstance(control, dict) or not isinstance(readings, list):
        raise ValueError("Expected report control settings and readings.")
    low, high = control.get("low"), control.get("high")
    if type(low) is not int or type(high) is not int or not 0 <= low <= high <= 100:
        raise ValueError("Invalid brightness bounds in report.")
    rows = []
    for reading in readings[-60:]:
        if not isinstance(reading, dict):
            raise ValueError("Invalid reading in report.")
        image, target = reading.get("image"), reading.get("target")
        if type(image) not in (int, float) or not 0 <= image <= 255:
            raise ValueError("Invalid camera level in report.")
        if type(target) not in (int, float) or not 0 <= target <= 100:
            raise ValueError("Invalid recorded target in report.")
        rows.append(
            {
                "image": image,
                "recorded_target": target,
                "candidate_before_guards": image_target(image, low, high, curve),
            }
        )
    return rows


def diagnostic_report(engine, version, now=None):
    now = time.monotonic() if now is None else now
    preferences = engine.preferences
    # Only fixed field names, enum values and numerical summaries are exported.
    report = {
        "app": "Auto Brightness",
        "version": version,
        "report_format": 1,
        "mode": {
            "running": bool(engine.running),
            "busy": bool(engine.busy),
            "paused": bool(engine.pause_reasons),
            "display": "internal" if preferences["display_target"] == "internal" else "external",
        },
        "control": {
            key: preferences[key]
            for key in (
                "low",
                "high",
                "brightness_curve",
                "stability_guard",
                "deadband",
                "transition_speed",
                "interval_ac",
                "interval_battery",
                "adaptive_sampling",
            )
        },
        "events": [
            {"seconds_ago": max(0, round(now - event["time"], 1)), "category": event["category"]}
            for event in engine.health_events
        ],
        "readings": [
            {
                "seconds_ago": max(0, round(now - row[0], 1)),
                "image": round(row[1], 2),
                "target": row[2],
                "screen": row[3],
                "reason": decision_reason({"reason": row[4]}) if len(row) > 4 else "unknown",
            }
            for row in list(engine.history)[-60:]
        ],
    }
    performance = getattr(engine, "performance", None)
    if performance is not None:
        report["stage_median_ms"] = performance.timing_summary()
        report["stage_p95_ms"] = performance.timing_p95()
        report["session_performance"] = performance.session_metrics()
    return report
