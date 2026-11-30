"""Smoke-test the packaged Linux window without real camera and display devices."""

from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from room_brightness.linux_ui import LinuxWindow


def run():
    app = QApplication([])
    with (
        TemporaryDirectory() as directory,
        patch.dict("os.environ", {"XDG_CONFIG_HOME": directory}),
    ):

        def devices(window):
            window.camera.addItems(["Camera A", "Camera B"])
            window.display.addItem("Internal", "/sys/class/backlight/internal")
            window.display.addItem("External", "edid:" + "ab" * 128)

        with patch.object(LinuxWindow, "refresh_devices", devices):
            window = LinuxWindow()
            assert window.monitor.isChecked()
            window.additional_displays.item(0).setCheckState(Qt.Checked)
            window.set_light_sample("dim", 20)
            window.set_light_sample("bright", 80)
            assert window.save_current_profile()
            window.camera.setCurrentIndex(1)
            assert window.light_range() is None
            window.camera.setCurrentIndex(0)
            assert window.light_range() == [20, 80]
            window.high.setValue(65)
            with patch(
                "room_brightness.linux_ui.capture",
                return_value={"level": 100, "score": 0, "confidence": 1},
            ):
                window.launch(check=True, measure="preview")
                window.worker.join(timeout=5)
                assert not window.worker.is_alive()
                app.processEvents()
            assert "Saved settings 80% | Proposed settings 65%" in window.details.text()
            window.show()
            app.processEvents()
            window.close()
            reopened = LinuxWindow()
            assert reopened.high.value() == 80
            assert reopened.light_range() == [20, 80]
            assert reopened.additional_displays.item(0).checkState() == Qt.Checked
            reopened.close()


if __name__ == "__main__":
    run()
