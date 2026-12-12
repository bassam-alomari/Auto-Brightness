"""Build a standalone portable app and per-user Windows installer (Python 3.12 x64)."""

from pathlib import Path
import shutil
import subprocess
import sys
import importlib.metadata
import tomllib
import zipfile

project = Path(__file__).resolve().parents[1]
version = tomllib.loads(
    (project / "pyproject.toml").read_text(encoding="utf-8")
)["project"]["version"]
subprocess.run([sys.executable, str(project / "packaging/check_install_core.py")], check=True)
out = project / "dist"
subprocess.run(
    [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--console",
        "--name",
        "AutoBrightness",
        "--distpath",
        str(out),
        "--workpath",
        str(project / "build/frozen"),
        "--specpath",
        str(project / "build"),
        "--paths",
        str(project / "src"),
        "--collect-data",
        "room_brightness",
        "--hidden-import",
        "room_brightness.qt_ui",
        "--hidden-import",
        "room_brightness.qt_engine",
        "--icon",
        str(project / "src/room_brightness/app.ico"),
        "--exclude-module",
        "matplotlib",
        "--exclude-module",
        "scipy",
        "--exclude-module",
        "pandas",
        "--exclude-module",
        "torch",
        "--exclude-module",
        "PyQt5",
        "--exclude-module",
        "PyQt6",
        str(project / "packaging/launcher.py"),
    ],
    check=True,
)
app = out / "AutoBrightness"
from room_brightness.package_prune import prune_qt_translations

removed_translation_bytes = prune_qt_translations(app)
print(
    "Removed unused Qt translation catalogs: "
    f"{removed_translation_bytes:,} bytes ({removed_translation_bytes / 1024 / 1024:.2f} MiB)"
)
# Qt uses the unversioned ICU APIs supplied by Windows. A versioned ICU from
# an unrelated build-tool PATH must not shadow the Windows system library.
for name in ("icuuc.dll", "icudt78.dll"):
    conflicting = app / "_internal" / name
    if conflicting.exists():
        conflicting.unlink()
check = subprocess.run(
    [str(app / "AutoBrightness.exe"), "--self-test"], capture_output=True, text=True, timeout=30
)
if check.returncode or "Desktop smoke check passed" not in check.stdout:
    raise RuntimeError("Standalone app smoke check failed: " + check.stdout + check.stderr)
subprocess.run(
    [
        sys.executable,
        str(project / "src/room_brightness/startup_benchmark.py"),
        str(app / "AutoBrightness.exe"),
    ],
    check=True,
)

for name in ("RegisterInstall.ps1", "Uninstall.ps1", "Rollback.ps1"):
    shutil.copy2(project / "packaging" / name, app / name)
for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md", "README.ar.md"):
    shutil.copy2(project / name, app / name)
# Preserve upstream licensing for the runtime and bundled libraries.
licenses = app / "licenses"
for package in (
    "PySide6-Essentials",
    "shiboken6",
    "numpy",
    "opencv-python-headless",
    "Pillow",
    "pystray",
    "pyinstaller",
):
    try:
        distribution = importlib.metadata.distribution(package)
    except importlib.metadata.PackageNotFoundError:
        continue
    for relative in distribution.files or []:
        if any(token in str(relative).lower() for token in ("license", "copying", "notice")):
            source = Path(distribution.locate_file(relative))
            if source.is_file():
                destination = licenses / package / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
for source in (Path(sys.base_prefix) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE"):
    if source.is_file():
        licenses.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, licenses / "Python-LICENSE.txt")
compiler = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
subprocess.run(
    [
        str(compiler),
        "/nologo",
        "/target:library",
        f"/out:{app / 'InstallCore.dll'}",
        str(project / "packaging/InstallCore.cs"),
    ],
    check=True,
)
archive = out / f"AutoBrightness-{version}-portable.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
    for file in app.rglob("*"):
        if file.is_file():
            bundle.write(file, file.relative_to(app))
csc = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
setup = out / f"AutoBrightness-{version}-Setup.exe"
subprocess.run(
    [
        str(csc),
        "/nologo",
        "/target:winexe",
        f"/out:{setup}",
        f"/win32icon:{project / 'src/room_brightness/app.ico'}",
        f"/resource:{archive},payload.zip",
        "/reference:System.Windows.Forms.dll",
        "/reference:System.IO.Compression.dll",
        "/reference:System.IO.Compression.FileSystem.dll",
        str(project / "packaging/Installer.cs"),
        str(project / "packaging/InstallCore.cs"),
    ],
    check=True,
)
print("Portable app and Windows installer built.")
for artifact in (setup, archive):
    size = artifact.stat().st_size
    print(f"Package size: {artifact.name}: {size:,} bytes ({size / 1024 / 1024:.2f} MiB)")
