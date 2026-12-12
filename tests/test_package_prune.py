import tempfile
import unittest
from pathlib import Path

from room_brightness.package_prune import prune_qt_translations


class PackagePruneTests(unittest.TestCase):
    def test_removes_only_qt_translation_catalogs_and_reports_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            qt_translations = root / "_internal/PySide6/Qt/translations"
            legacy_translations = root / "_internal/PySide6/translations"
            keep = root / "_internal/PySide6/Qt/plugins/platforms/qwindows.dll"
            qt_translations.mkdir(parents=True)
            legacy_translations.mkdir(parents=True)
            keep.parent.mkdir(parents=True)
            (qt_translations / "qtbase_ar.qm").write_bytes(b"arabic catalog")
            (legacy_translations / "qt_en.qm").write_bytes(b"english")
            keep.write_bytes(b"required plugin")
            expected_bytes = 14 + 7

            self.assertEqual(prune_qt_translations(root), expected_bytes)
            self.assertFalse(qt_translations.exists())
            self.assertFalse(legacy_translations.exists())
            self.assertEqual(keep.read_bytes(), b"required plugin")
            self.assertEqual(prune_qt_translations(root), 0)


if __name__ == "__main__":
    unittest.main()
