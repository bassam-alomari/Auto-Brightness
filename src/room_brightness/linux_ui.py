"""Desktop controls for the Linux preview."""

from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
from shutil import which
import sys
from subprocess import TimeoutExpired
import time
from threading import Event, Thread

from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QLabel,
    QMessageBox,
    QMenu,
    QSystemTrayIcon,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QHBoxLayout,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .adaptive import CURVES, image_target, valid_light_range
from .metering import average_pair
from .linux_backup import read_backup, validate_preferences
from .recovery import write_atomic
from .linux_control import (
    Backlight,
    DdcDisplay,
    DisplayDisconnected,
    capture,
    check_write,
    run_session,
    trial_brightness,
)


REASONS = {
    "manual_hold": "Keeping your manual brightness temporarily.",
    "possible_cover": "The camera may be covered.",
    "uncertain": "Waiting for a clearer light reading.",
    "exposure_settling": "Waiting for the camera exposure to settle.",
    "confirming_dim": "Checking that the room is getting darker.",
    "confirming_light": "Checking that the room is getting brighter.",
    "dark_floor": "Using the minimum brightness in low light.",
    "light_recovery": "Increasing brightness as the light returns.",
    "scene_changed": "The room lighting changed.",
    "cancelled": "Measurement stopped.",
    "within_threshold": "The proposed change is smaller than 3 points.",
}


def diagnose_device(action):
    try:
        return f"Ready | {action()}"
    except InterruptedError:
        raise
    except (DisplayDisconnected, FileNotFoundError):
        return "Disconnected or unavailable."
    except PermissionError:
        return "Permission denied. Check device access for your account."
    except (OSError, RuntimeError, ValueError, TimeoutExpired) as error:
        return str(error)


class LinuxWindow(QWidget):
    status = Signal(str)
    done = Signal()
    light_sample = Signal(str, float)
    diagnostics_status = Signal(str)
    trial_applied = Signal()
    event_recorded = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Auto Brightness · Linux preview")
        self.resize(520, 680)
        self.stop = Event()
        self.wake = Event()
        self.keep = Event()
        self.paused = Event()
        self.recheck_requested = Event()
        self.monitoring = False
        self.display_requests = SimpleQueue()
        self.live_display_keys = set()
        self.display_timer = QTimer(self)
        self.display_timer.setInterval(3000)
        self.display_timer.timeout.connect(self.refresh_display_list)
        self.pause_timer = QTimer(self)
        self.pause_timer.setSingleShot(True)
        self.pause_timer.timeout.connect(self.resume_control)
        self.stop_requested_at = None
        self.worker = None
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        self.settings_path = config / "auto-brightness" / "linux-preview.json"
        try:
            saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict):
                saved = {}
        except (OSError, ValueError):
            saved = {}
        layout = QVBoxLayout(self)
        content = QWidget()
        controls = QVBoxLayout(content)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        layout.addWidget(scroll)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.camera = QComboBox()
        self.display = QComboBox()
        self.edid = QLineEdit()
        self.edid.setPlaceholderText("External monitor EDID (256 hex characters)")
        self.refresh = QPushButton("Refresh devices")
        self.refresh.clicked.connect(self.refresh_devices)
        self.refresh_devices()
        self.additional_displays = QListWidget()
        self.additional_displays.setMaximumHeight(100)
        self.additional_displays.setAccessibleName("Additional displays to control")
        self.additional_displays.itemChanged.connect(self.update_enabled_display)
        self.monitor = QCheckBox("Monitor only (no brightness changes)")
        self.monitor.setChecked(True)
        self.restore = QCheckBox("Restore brightness when stopped")
        self.restore.setChecked(True)
        self.gradual = QCheckBox("Change brightness gradually")
        self.curve = QComboBox()
        self.curve.addItems(list(CURVES))
        self.low, self.high = QSpinBox(), QSpinBox()
        for field in (self.low, self.high):
            field.setRange(1, 100)
        self.load_preferences(saved)
        self.display.currentIndexChanged.connect(self.switch_profile)
        self.display.currentIndexChanged.connect(self.update_display_choices)
        self.edid.editingFinished.connect(self.switch_profile)
        self.edid.editingFinished.connect(self.update_display_choices)
        self.sample_dim = QPushButton("Measure dim room")
        self.sample_bright = QPushButton("Measure bright room")
        self.reset_calibration = QPushButton("Clear light calibration")
        self.calibration_status = QLabel()
        self.update_calibration_status()
        self.sample_dim.clicked.connect(lambda: self.launch(check=True, measure="dim"))
        self.sample_bright.clicked.connect(lambda: self.launch(check=True, measure="bright"))
        self.reset_calibration.clicked.connect(self.clear_calibration)
        self.light_sample.connect(self.set_light_sample)
        self.camera.currentTextChanged.connect(self.load_calibration)
        self.preview = QPushButton("Preview target brightness (read-only)")
        self.trial = QPushButton("Try proposed brightness for 8 seconds")
        self.keep_trial = QPushButton("Keep brightness")
        self.trial.clicked.connect(lambda: self.launch(check=True, measure="trial"))
        self.keep_trial.clicked.connect(self.keep_trial_brightness)
        self.trial_applied.connect(self.enable_trial_keep)
        self.save_profile = QPushButton("Save display settings")
        self.preview.clicked.connect(lambda: self.launch(check=True, measure="preview"))
        self.save_profile.clicked.connect(self.save_current_profile)
        self.export_backup = QPushButton("Export saved settings")
        self.import_backup = QPushButton("Import settings backup")
        self.export_backup.clicked.connect(self.export_preferences)
        self.import_backup.clicked.connect(self.import_preferences)
        self.setup = QPushButton("Setup guide and device check")
        self.setup.clicked.connect(self.open_setup)
        self.check = QPushButton("Check compatibility (read-only)")
        self.write_check = QPushButton("Test brightness change and restore")
        self.display_diagnostics = QPushButton("Diagnose selected display")
        self.display_diagnostics.clicked.connect(self.diagnose_selected_display)
        self.copy_diagnostics = QPushButton("Copy diagnostics")
        self.copy_diagnostics.clicked.connect(self.copy_display_diagnostics)
        self.recheck = QPushButton("Recheck displays")
        self.recheck.clicked.connect(self.request_display_check)
        self.pause_button = QPushButton("Pause 15 min")
        self.pause_button.clicked.connect(self.toggle_pause)
        self.tray = QSystemTrayIcon(QIcon(str(Path(__file__).with_name("app.ico"))), self)
        menu = QMenu(self)
        menu.addAction("Show window", self.show_from_tray)
        self.tray_pause = menu.addAction("Pause 15 min", self.toggle_pause)
        menu.addAction("Hide window", self.hide)
        menu.addAction("Quit", self.close)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self.tray_activated)
        if self.tray.isSystemTrayAvailable():
            self.tray.show()
        self.start = QPushButton("Start")
        self.stop_button = QPushButton("Stop")
        self.details = QLabel(
            "First setup: choose your camera and displays, then open the setup guide."
            if not saved
            else "Choose a camera and display."
        )
        self.details.setWordWrap(True)
        self.history = QListWidget()
        self.history.setAccessibleName("Recent brightness events")
        self.history.setMaximumHeight(130)
        self.event_recorded.connect(self.add_history_entry)
        self.diagnostics = QLabel()
        self.diagnostics.setWordWrap(True)
        self.diagnostics_status.connect(self.diagnostics.setText)
        for control in (
            QLabel("Camera"),
            self.camera,
            QLabel("Display"),
            self.display,
            self.edid,
            self.refresh,
            QLabel("Additional displays to control"),
            self.additional_displays,
            self.monitor,
            self.restore,
            self.gradual,
            QLabel("Curve"),
            self.curve,
            QLabel("Minimum brightness"),
            self.low,
            QLabel("Maximum brightness"),
            self.high,
            self.sample_dim,
            self.sample_bright,
            self.reset_calibration,
            self.calibration_status,
            self.preview,
            self.trial,
            self.save_profile,
            self.export_backup,
            self.import_backup,
            self.setup,
            self.check,
            self.write_check,
            self.display_diagnostics,
            self.copy_diagnostics,
            QLabel("Recent brightness events"),
            self.history,
        ):
            controls.addWidget(control)
        feedback = QWidget()
        feedback_layout = QVBoxLayout(feedback)
        feedback_layout.addWidget(self.details)
        feedback_layout.addWidget(self.diagnostics)
        feedback_scroll = QScrollArea()
        feedback_scroll.setWidgetResizable(True)
        feedback_scroll.setWidget(feedback)
        feedback_scroll.setMaximumHeight(145)
        layout.insertWidget(1, feedback_scroll)
        for button in (
            self.start,
            self.stop_button,
            self.recheck,
            self.keep_trial,
            self.pause_button,
        ):
            footer.addWidget(button)
        self.check.clicked.connect(lambda: self.launch(check=True))
        self.write_check.clicked.connect(lambda: self.launch(check=True, write_check=True))
        self.start.clicked.connect(lambda: self.launch(check=False))
        self.stop_button.clicked.connect(self.request_stop)
        self.status.connect(self.details.setText)
        self.done.connect(lambda: self.set_busy(False))
        self.set_busy(False)

    def load_preferences(self, saved):
        selected = saved.get("additional_displays")
        self.enabled_displays = (
            {key for key in selected if isinstance(key, str)}
            if isinstance(selected, list)
            else set()
        )
        with QSignalBlocker(self.camera), QSignalBlocker(self.display):
            if isinstance(saved.get("camera"), str):
                self.camera.setCurrentIndex(self.camera.findText(saved["camera"]))
            elif "camera" in saved:
                self.camera.setCurrentIndex(-1)
            self.edid.setText(saved["edid"] if isinstance(saved.get("edid"), str) else "")
            if isinstance(saved.get("display"), str):
                self.select_display(saved["display"])
        profiles = saved.get("display_profiles")
        self.display_profiles = profiles if isinstance(profiles, dict) else {}
        calibrations = saved.get("camera_calibrations")
        self.camera_calibrations = (
            {
                key: {
                    camera: reading
                    for camera, reading in entry.items()
                    if valid_light_range(reading)
                }
                for key, entry in calibrations.items()
                if isinstance(entry, dict)
            }
            if isinstance(calibrations, dict)
            else {}
        )
        saved_camera = saved.get("camera")
        if isinstance(saved_camera, str) and not isinstance(calibrations, dict):
            for key, profile in self.display_profiles.items():
                if isinstance(profile, dict) and valid_light_range(profile.get("light_range")):
                    self.camera_calibrations[key] = {saved_camera: profile["light_range"]}
        self.calibration_drafts = {}
        self.active_profile = self.profile_key()
        if self.active_profile and self.active_profile not in self.display_profiles:
            self.display_profiles[self.active_profile] = {
                key: saved[key] for key in ("curve", "low", "high") if key in saved
            }
        self.record_saved_profiles()
        self.load_profile()
        self.update_display_choices()

    def profile_key(self):
        target = self.display.currentData()
        if target == "ddc":
            edid = self.edid.text().strip().lower()
            if len(edid) != 256 or any(char not in "0123456789abcdef" for char in edid):
                return None
            return "edid:" + edid
        return target

    def remember_profile(self):
        if self.active_profile and self.low.value() < self.high.value():
            self.display_profiles[self.active_profile] = {
                "curve": self.curve.currentText(),
                "low": self.low.value(),
                "high": self.high.value(),
            }

    def load_profile(self):
        values = self.display_profiles.get(self.active_profile)
        values = values if isinstance(values, dict) else {}
        self.load_calibration()
        low, high = values.get("low"), values.get("high")
        if type(low) is not int or type(high) is not int or not 1 <= low < high <= 100:
            low, high = 10, 80
        self.low.setValue(low)
        self.high.setValue(high)
        curve = values.get("curve")
        self.curve.setCurrentText(
            curve if isinstance(curve, str) and curve in CURVES else next(iter(CURVES))
        )

    def load_calibration(self):
        camera = self.camera.currentText()
        key = (self.active_profile, camera)
        stored = self.camera_calibrations.get(self.active_profile, {}).get(camera)
        initial = dict(zip(("dim", "bright"), stored)) if valid_light_range(stored) else {}
        self.calibration = self.calibration_drafts.setdefault(key, initial)
        if hasattr(self, "calibration_status"):
            self.update_calibration_status()

    def calibration_for(self, key, camera):
        draft = self.calibration_drafts.get((key, camera))
        if draft is not None:
            values = [draft.get("dim"), draft.get("bright")]
            return values if valid_light_range(values) else None
        return self.camera_calibrations.get(key, {}).get(camera)

    def light_range(self):
        values = [self.calibration.get("dim"), self.calibration.get("bright")]
        return values if valid_light_range(values) else None

    def update_calibration_status(self):
        values = ", ".join(f"{key}: {value:.1f}" for key, value in self.calibration.items())
        self.calibration_status.setText(values or "Using the preset light range.")

    def clear_calibration(self):
        self.calibration.clear()
        self.update_calibration_status()

    def set_light_sample(self, kind, level):
        candidate = {**self.calibration, kind: level}
        if len(candidate) == 2 and not valid_light_range([candidate["dim"], candidate["bright"]]):
            self.details.setText("Bright light must measure at least 3 points above dim light.")
            return
        self.calibration.update(candidate)
        self.update_calibration_status()
        self.details.setText(f"Recorded {kind} light. Set the matching brightness limit above.")

    def switch_profile(self):
        target = self.profile_key()
        if target != self.active_profile:
            self.remember_profile()
            self.active_profile = target
            self.load_profile()

    def select_display(self, key):
        index = self.display.findData(key)
        if index < 0 and key.startswith("edid:") and len(key) == 261:
            self.display.addItem("Saved external display (disconnected)", key)
            index = self.display.count() - 1
        self.display.setCurrentIndex(index)

    def update_enabled_display(self, item):
        key = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked:
            self.enabled_displays.add(key)
            if self.monitoring and key not in self.live_display_keys:
                self.live_display_keys.add(key)
                with QSignalBlocker(self.additional_displays):
                    item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
                self.display_requests.put(
                    self.additional_profile(item.text(), key, self.camera.currentText())
                )
                self.wake.set()
        else:
            self.enabled_displays.discard(key)

    def update_display_choices(self):
        blocked = self.additional_displays.blockSignals(True)
        self.additional_displays.clear()
        for index in range(self.display.count()):
            key = self.display.itemData(index)
            if key in ("ddc", self.profile_key()):
                continue
            item = QListWidgetItem(self.display.itemText(index))
            item.setData(Qt.UserRole, key)
            selected = key in (self.live_display_keys if self.monitoring else self.enabled_displays)
            item.setCheckState(Qt.Checked if selected else Qt.Unchecked)
            if self.monitoring and selected:
                item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
            self.additional_displays.addItem(item)
        self.additional_displays.blockSignals(blocked)

    def refresh_devices(self):
        camera = self.camera.currentText()
        cameras = sorted(Path("/dev/v4l/by-id").glob("*")) or sorted(
            Path("/dev").glob("video[0-9]*")
        )
        self.camera.clear()
        self.camera.addItems([str(path) for path in cameras])
        if camera:
            self.camera.setCurrentIndex(self.camera.findText(camera))
        self.refresh_display_list()

    def refresh_display_list(self):
        from collections import Counter

        target = self.display.currentData()
        rows = [(path.name, str(path)) for path in sorted(Path("/sys/class/backlight").glob("*"))]
        edids = []
        for path in sorted(Path("/sys/class/drm").glob("*/edid")):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if len(data) >= 128:
                name = path.parent.name
                for offset in range(54, 126, 18):
                    descriptor = data[offset : offset + 18]
                    if descriptor[:5] == b"\x00\x00\x00\xfc\x00":
                        label = descriptor[5:].decode("ascii", errors="ignore").strip()
                        label = "".join(char for char in label if char.isprintable())
                        if label:
                            name = f"{label} · {name}"
                        break
                edids.append((name, data[:128].hex()))
        counts = Counter(edid for _, edid in edids)
        rows.extend(
            (name + " (DDC/CI)", "edid:" + edid) for name, edid in edids if counts[edid] == 1
        )
        rows.append(("External monitor (manual EDID)", "ddc"))
        if target and target.startswith("edid:") and not any(key == target for _, key in rows):
            rows.append(("Saved external display (disconnected)", target))
        existing = [
            (self.display.itemText(i), self.display.itemData(i))
            for i in range(self.display.count())
        ]
        if rows == existing:
            return
        with QSignalBlocker(self.display):
            self.display.clear()
            for label, key in rows:
                self.display.addItem(label, key)
            if target is not None:
                self.select_display(target)
        if hasattr(self, "active_profile"):
            self.switch_profile()
            self.update_display_choices()

    def set_busy(self, busy):
        for control in (
            self.camera,
            self.display,
            self.edid,
            self.refresh,
            self.additional_displays,
            self.monitor,
            self.restore,
            self.gradual,
            self.curve,
            self.low,
            self.high,
            self.sample_dim,
            self.sample_bright,
            self.reset_calibration,
            self.preview,
            self.trial,
            self.save_profile,
            self.start,
            self.export_backup,
            self.import_backup,
            self.setup,
            self.check,
            self.write_check,
            self.display_diagnostics,
            self.copy_diagnostics,
        ):
            control.setEnabled(not busy)
        self.stop_button.setEnabled(busy)
        if not busy:
            self.monitoring = False
            self.display_timer.stop()
            self.update_display_choices()
            self.paused.clear()
            self.pause_timer.stop()
            self.update_pause_controls()
            self.recheck.setEnabled(False)
            self.keep_trial.setEnabled(False)

    def add_history_entry(self, message):
        self.history.insertItem(0, f"{datetime.now():%H:%M:%S} | {message}")
        if self.history.count() > 30:
            self.history.takeItem(self.history.count() - 1)

    def show_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def tray_activated(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.show_from_tray()

    def update_pause_controls(self):
        text = "Resume" if self.paused.is_set() else "Pause 15 min"
        self.pause_button.setText(text)
        self.tray_pause.setText(text)
        self.pause_button.setEnabled(self.monitoring)
        self.tray_pause.setEnabled(self.monitoring)
        state = "Paused" if self.paused.is_set() else "Running" if self.monitoring else "Idle"
        self.tray.setToolTip(f"Auto Brightness | {state}")

    def toggle_pause(self):
        if not self.monitoring:
            return
        if self.paused.is_set():
            self.resume_control()
            return
        self.paused.set()
        self.wake.set()
        self.pause_timer.start(15 * 60 * 1000)
        self.details.setText("Automatic brightness paused for 15 minutes.")
        self.add_history_entry("Automatic brightness paused for 15 minutes.")
        self.update_pause_controls()

    def resume_control(self):
        self.pause_timer.stop()
        self.paused.clear()
        if self.monitoring:
            self.wake.set()
            self.details.setText("Resuming automatic brightness.")
            self.add_history_entry("Automatic brightness resumed.")
        self.update_pause_controls()

    def request_stop(self):
        if self.stop_requested_at is None:
            self.stop_requested_at = time.monotonic()
        self.stop.set()
        self.wake.set()

    def enable_trial_keep(self):
        self.keep_trial.setEnabled(
            bool(self.worker and self.worker.is_alive() and not self.stop.is_set())
        )

    def keep_trial_brightness(self):
        self.keep_trial.setEnabled(False)
        self.keep.set()
        self.wake.set()

    def request_display_check(self):
        self.details.setText("Rechecking display connections after the current operation.")
        self.recheck_requested.set()
        self.wake.set()

    def copy_display_diagnostics(self):
        if self.diagnostics.text():
            QApplication.clipboard().setText(self.diagnostics.text())

    def diagnose_selected_display(self):
        if self.worker and self.worker.is_alive():
            return
        target = self.display.currentData()
        if not target:
            self.diagnostics.setText("Select a display first.")
            return
        if target == "ddc":
            target = "edid:" + self.edid.text().strip()
        self.stop.clear()
        self.set_busy(True)
        self.diagnostics.setText("Checking the display without writing brightness…")

        def work():
            try:
                lines = []
                if target.startswith("edid:"):
                    installed = which("ddcutil") is not None
                    lines.append("ddcutil: installed" if installed else "ddcutil: missing")
                    buses = list(Path("/dev").glob("i2c-*"))
                    access = sum(os.access(bus, os.R_OK | os.W_OK) for bus in buses)
                    lines.append(f"I²C buses accessible to your account: {access}/{len(buses)}")
                lines.extend(self.read_selected_displays([("Selected display", target)]))
                self.diagnostics_status.emit("\n".join(lines))
            finally:
                self.done.emit()

        self.worker = Thread(target=work)
        self.worker.start()

    def read_selected_displays(self, selections):
        rows = []
        for name, key in selections:
            if self.stop.is_set():
                break

            def display_check():
                selected = DdcDisplay(key[5:]) if key.startswith("edid:") else Backlight(key)
                return f"brightness {selected.read()}%"

            rows.append(f"{name}: {diagnose_device(display_check)}")
        return rows

    def record_saved_profiles(self):
        self.saved_profiles = deepcopy(self.display_profiles)
        self.saved_calibrations = deepcopy(self.camera_calibrations)

    def saved_curve(self, camera):
        profile = self.saved_profiles.get(self.active_profile)
        curve = profile.get("curve") if isinstance(profile, dict) else None
        low = profile.get("low") if isinstance(profile, dict) else None
        high = profile.get("high") if isinstance(profile, dict) else None
        if type(low) is not int or type(high) is not int or not 1 <= low < high <= 100:
            low, high = 10, 80
        if not isinstance(curve, str) or curve not in CURVES:
            curve = "custom"
        light_range = self.saved_calibrations.get(self.active_profile, {}).get(camera)
        return low, high, curve, light_range

    def save_current_profile(self):
        self.switch_profile()
        if not self.active_profile or self.low.value() >= self.high.value():
            self.details.setText("Choose a display and set minimum brightness below maximum.")
            return False
        self.remember_profile()
        for (key, camera), draft in self.calibration_drafts.items():
            if not key or not camera:
                continue
            values = [draft.get("dim"), draft.get("bright")]
            if valid_light_range(values):
                self.camera_calibrations.setdefault(key, {})[camera] = values
            elif not draft:
                self.camera_calibrations.get(key, {}).pop(camera, None)
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(
                self.settings_path,
                json.dumps(
                    dict(
                        camera=self.camera.currentText() or None,
                        display=self.display.currentData(),
                        edid=self.edid.text().strip(),
                        display_profiles=self.display_profiles,
                        additional_displays=sorted(self.enabled_displays),
                        camera_calibrations=self.camera_calibrations,
                    )
                ),
            )
        except OSError as error:
            self.details.setText(f"Could not save preferences: {error}")
            return False
        self.record_saved_profiles()
        self.details.setText("Display settings saved.")
        return True

    def export_preferences(self):
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export saved Linux settings", "auto-brightness-linux.json", "JSON (*.json)"
        )
        if not filename:
            return
        try:
            if Path(filename).resolve() == self.settings_path.resolve():
                raise ValueError("Choose a separate file for your backup.")
            settings = validate_preferences(
                json.loads(self.settings_path.read_text(encoding="utf-8"))
            )
            write_atomic(
                Path(filename),
                json.dumps(
                    {"app": "Auto Brightness Linux", "format": 1, "settings": settings}, indent=2
                ),
            )
        except FileNotFoundError:
            self.details.setText("Save display settings before exporting.")
        except (OSError, ValueError) as error:
            self.details.setText(f"Could not export settings: {error}")
        else:
            self.details.setText("Saved settings exported.")

    def import_preferences(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Import Linux settings", "", "JSON (*.json)"
        )
        if not filename:
            return
        try:
            settings = read_backup(Path(filename))
            calibration_count = sum(map(len, settings["camera_calibrations"].values()))
            preview = (
                f"Camera: {settings['camera'] or 'None'}\n"
                f"Display profiles: {len(settings['display_profiles'])}\n"
                f"Additional displays: {len(settings['additional_displays'])}\n"
                f"Camera calibrations: {calibration_count}\n\n"
                "Replace saved Linux settings and discard unsaved edits?"
            )
            if (
                QMessageBox.question(
                    self,
                    "Preview settings backup",
                    preview,
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                != QMessageBox.Yes
            ):
                return
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            write_atomic(self.settings_path, json.dumps(settings))
        except (OSError, ValueError) as error:
            self.details.setText(f"Could not import settings: {error}")
        else:
            self.load_preferences(settings)
            self.details.setText("Settings imported. Check available devices before starting.")

    def open_setup(self):
        prompt = QMessageBox(self)
        prompt.setWindowTitle("Linux setup")
        prompt.setText(
            "1. Choose a camera and primary display. Tick any additional displays you want.\n"
            "2. Check the selected devices. The check reads brightness and light only.\n"
            "3. Start in monitor mode to preview targets. Turn monitor mode off to apply them."
        )
        check = prompt.addButton("Check selected devices", QMessageBox.AcceptRole)
        prompt.addButton(QMessageBox.Close)
        prompt.exec()
        if prompt.clickedButton() == check:
            self.launch(check=True, measure="setup")

    def additional_profile(self, name, key, camera):
        profile = self.display_profiles.get(key)
        profile = profile if isinstance(profile, dict) else {}
        floor, ceiling = profile.get("low"), profile.get("high")
        if type(floor) is not int or type(ceiling) is not int or not 1 <= floor < ceiling <= 100:
            floor, ceiling = 10, 80
        preset = profile.get("curve")
        if not isinstance(preset, str) or preset not in CURVES:
            preset = "custom"
        return name, key, floor, ceiling, preset, self.calibration_for(key, camera)

    def launch(self, check, write_check=False, measure=None):
        if self.worker and self.worker.is_alive():
            return
        camera = self.camera.currentText()
        if not camera:
            self.details.setText("No camera is listed. Connect one and reopen the preview.")
            return
        target = self.display.currentData()
        if target is None:
            self.details.setText("Select a display from the list.")
            return
        external = target == "ddc" or target.startswith("edid:")
        edid = target[5:] if target.startswith("edid:") else self.edid.text().strip()
        selected_primary = "edid:" + edid if external else target
        monitor, restore = self.monitor.isChecked(), self.restore.isChecked()
        gradual = self.gradual.isChecked()
        self.switch_profile()
        curve, low, high = self.curve.currentText(), self.low.value(), self.high.value()
        if low >= high and measure != "setup":
            self.details.setText("Minimum brightness must be below maximum.")
            return
        light_range = self.light_range()
        baseline = self.saved_curve(camera) if measure == "preview" else None
        if not check and not self.save_current_profile():
            return
        additional = []
        if not check or measure == "setup":
            for index in range(self.display.count()):
                key = self.display.itemData(index)
                if key not in self.enabled_displays or key in ("ddc", self.active_profile):
                    continue
                additional.append(
                    self.additional_profile(self.display.itemText(index), key, camera)
                )
        selections = [("Primary display", selected_primary)] + [
            (name, key) for name, key, *_ in additional
        ]
        self.stop.clear()
        self.wake.clear()
        self.keep.clear()
        self.recheck_requested.clear()
        self.stop_requested_at = None
        self.set_busy(True)
        self.monitoring = not check
        self.display_requests = SimpleQueue()
        self.live_display_keys = {key for _, key, *_ in additional}
        if self.monitoring:
            self.additional_displays.setEnabled(True)
            self.display_timer.start()
            self.update_display_choices()
        self.update_pause_controls()
        self.recheck.setEnabled(not check)
        self.diagnostics.clear()
        self.details.setText("Reading devices…")

        def work():
            try:
                if measure == "setup":

                    def camera_check():
                        return f"light {capture(camera, self.stop.is_set)['level']:.1f}/255"

                    rows = [f"Camera: {diagnose_device(camera_check)}"]
                    rows.extend(self.read_selected_displays(selections))
                    if self.stop.is_set():
                        self.report_stop()
                        return
                    self.status.emit("\n".join(rows))
                    return
                if measure:
                    reading = average_pair(
                        capture(camera, self.stop.is_set), capture(camera, self.stop.is_set)
                    )
                    if not self.stop.is_set():
                        if reading.get("possibly_covered"):
                            raise ValueError(
                                "Check that the camera is uncovered and measure again."
                            )
                        level = reading["level"]
                        if measure == "trial":
                            device = DdcDisplay(edid) if external else Backlight(target)
                            predicted = image_target(level, low, high, curve, light_range)

                            def on_applied():
                                self.status.emit(
                                    f"Trying {predicted}% for 8 seconds. Keep it or wait for restoration."
                                )
                                self.trial_applied.emit()

                            result = trial_brightness(
                                device, predicted, self.keep, self.stop, self.wake, on_applied
                            )
                            self.status.emit(result)
                        elif measure == "preview":
                            current = image_target(level, *baseline)
                            predicted = image_target(level, low, high, curve, light_range)
                            self.status.emit(
                                f"Camera level {level:.1f}/255 | Saved settings {current}% | Proposed settings {predicted}%"
                            )
                        else:
                            self.light_sample.emit(measure, level)
                    return
                device = DdcDisplay(edid) if external else Backlight(target)
                if check:
                    current = device.read()
                    reading = capture(camera, self.stop.is_set)
                    if write_check and not self.stop.is_set():
                        check_write(device)
                    self.status.emit(
                        f"Display: {current}% · Camera level: {reading['level']:.1f}/255"
                        + (
                            " · Write and restore passed"
                            if write_check and not self.stop.is_set()
                            else ""
                        )
                    )
                else:
                    statuses = {}
                    previous = {}

                    def record(name, state, message):
                        if previous.get(name) != state:
                            previous[name] = state
                            self.event_recorded.emit(f"{name}: {message}")

                    diagnostics = []

                    def recheck_displays():
                        if not self.recheck_requested.is_set():
                            return
                        self.recheck_requested.clear()
                        diagnostics[:] = self.read_selected_displays(selections)
                        self.diagnostics_status.emit("\n".join(diagnostics))

                    def report(row):
                        if self.paused.is_set():
                            return
                        if "paused" in row:
                            statuses["primary"] = row["paused"]
                            key = (
                                "Primary display"
                                if row["paused"].startswith("Display disconnected")
                                else "Session"
                            )
                            record(key, ("waiting", row["paused"]), row["paused"])
                            self.status.emit("\n".join(statuses.values()))
                            return
                        if "display_error" in row:
                            name = row["display_error"].split(":", 1)[0]
                            statuses[name] = row["display_error"]
                            record(
                                name,
                                ("error", row["display_error"]),
                                row["display_error"].partition(": ")[2],
                            )
                            self.status.emit("\n".join(statuses.values()))
                            return
                        action = (
                            "Monitor only" if monitor else "Applied" if row["applied"] else "Held"
                        )
                        default = (
                            "The current brightness matches the light reading."
                            if row["current"] == row["target"] and not row["applied"]
                            else "Target calculated from the light reading."
                        )
                        reason = REASONS.get(row["reason"], default)
                        name = row.get("display", "primary")
                        label = row.get("display", "Primary display")
                        if previous.get("Session", ("",))[0] == "waiting":
                            record("Session", ("ready",), "Fresh readings available.")
                        if previous.get(label, ("",))[0] in ("waiting", "error"):
                            record(label, ("ready",), "Display responding again.")
                        if row["applied"]:
                            record(
                                label,
                                ("applied", row["current"]),
                                f"Brightness changed to {row['current']}%. {reason}",
                            )
                        elif row["reason"] in ("manual_hold", "possible_cover", "scene_changed"):
                            record(label, (row["reason"],), reason)
                        elif previous.get(label, ("",))[0] != "applied":
                            previous[label] = ("ready",)

                        statuses[name] = (
                            (f"{name}: " if name != "primary" else "")
                            + f"{action} | Screen {row['current']}% | Target {row['target']}%"
                            f"\n{reason}"
                            f"\nCapture: {row['capture_ms']} ms · Decision and display I/O:"
                            f" {row['decision_and_io_ms']} ms"
                            + (
                                f" · Write and verification: {row['write_and_readback_ms']} ms"
                                if row["write_and_readback_ms"] is not None
                                else ""
                            )
                        )

                        self.status.emit("\n".join(statuses.values()))

                    def endpoints_for(configs):
                        for name, key, floor, ceiling, preset, calibration in configs:
                            try:
                                selected = (
                                    DdcDisplay(key[5:])
                                    if key.startswith("edid:")
                                    else Backlight(key)
                                )
                            except (OSError, ValueError, RuntimeError) as error:
                                report({"display_error": f"{name}: {error}"})
                            else:
                                yield name, selected, floor, ceiling, preset, calibration

                    def new_displays():
                        while not self.stop.is_set():
                            try:
                                config = self.display_requests.get_nowait()
                            except Empty:
                                break
                            selections.append(config[:2])
                            yield from endpoints_for((config,))

                    run_session(
                        camera,
                        device,
                        self.stop,
                        report,
                        monitor=monitor,
                        restore=restore,
                        low=low,
                        high=high,
                        curve=curve,
                        additional=endpoints_for(additional),
                        new_displays=new_displays,
                        light_range=light_range,
                        wake=self.wake,
                        diagnose=recheck_displays,
                        paused=self.paused.is_set,
                        gradual=gradual,
                    )
                if self.stop.is_set():
                    self.report_stop()
            except InterruptedError:
                self.report_stop()
            except PermissionError:
                self.status.emit(
                    "Permission denied. Check your camera or display device permissions."
                )
            except (OSError, RuntimeError, ValueError, TimeoutExpired) as error:
                self.status.emit(str(error))
            finally:
                self.done.emit()

        self.worker = Thread(target=work)
        self.worker.start()

    def report_stop(self):
        started = self.stop_requested_at
        if started is None:
            self.status.emit("Stopped.")
        else:
            self.status.emit(f"Stopped in {round((time.monotonic() - started) * 1000)} ms.")

    def closeEvent(self, event):
        if self.worker and self.worker.is_alive():
            self.request_stop()
            self.details.setText("Stopping… Close again when finished.")
            event.ignore()
            return
        super().closeEvent(event)


def main():
    if not sys.platform.startswith("linux"):
        raise SystemExit("This preview requires Linux.")
    app = QApplication(sys.argv)
    window = LinuxWindow()
    window.show()
    return app.exec()
