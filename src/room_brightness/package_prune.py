"""Remove Qt language catalogs that the app does not use from frozen packages."""

from pathlib import Path
import shutil


TRANSLATION_DIRS = (
    Path("_internal/PySide6/Qt/translations"),
    Path("_internal/PySide6/translations"),
)


def prune_qt_translations(package_dir):
    """Delete bundled Qt translation catalogs and return their original byte size."""
    package_dir = Path(package_dir)
    removed_bytes = 0
    for relative in TRANSLATION_DIRS:
        directory = package_dir / relative
        if not directory.is_dir():
            continue
        removed_bytes += sum(
            item.stat().st_size for item in directory.rglob("*") if item.is_file()
        )
        shutil.rmtree(directory)
    return removed_bytes
