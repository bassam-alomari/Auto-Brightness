import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from room_brightness.linux_backup import read_backup


class LinuxBackupTests(unittest.TestCase):
    def test_round_trip_and_reject_invalid_device(self):
        display = "/sys/class/backlight/test"
        camera = "/dev/v4l/by-id/camera"
        settings = dict(
            camera=camera,
            display=display,
            edid="",
            additional_displays=[],
            display_profiles={display: {"low": 10, "high": 80, "curve": "custom"}},
            camera_calibrations={display: {camera: [20, 80]}},
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "backup.json"
            document = {"app": "Auto Brightness Linux", "format": 1, "settings": settings}
            path.write_text(json.dumps(document))
            self.assertEqual(read_backup(path), settings)
            settings["display"] = "/sys/class/backlight/../other"
            path.write_text(json.dumps(document))
            with self.assertRaisesRegex(ValueError, "primary display"):
                read_backup(path)
