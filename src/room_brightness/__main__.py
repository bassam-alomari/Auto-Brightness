"""CLI entry point and single-instance Windows desktop launcher."""

import argparse
import json
import os
import sys

from . import __version__


def main():
    parser = argparse.ArgumentParser(
        description="Local camera-based screen brightness for Windows."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--camera-worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--ddc-request", help=argparse.SUPPRESS)
    parser.add_argument("--sample", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--meter", type=int, help=argparse.SUPPRESS)
    parser.add_argument(
        "--autostart", action="store_true", help="Open the app after Windows sign-in."
    )
    parser.add_argument("--list-cameras", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--meter-cadence", type=int, choices=(110, 150), default=150, help=argparse.SUPPRESS
    )
    parser.add_argument("--preview", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--protection", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--region", default="0,0,1,1", help=argparse.SUPPRESS)
    parser.add_argument("--camera-identity-json", help=argparse.SUPPRESS)
    parser.add_argument(
        "--compare-curve",
        nargs=2,
        metavar=("REPORT", "PRESET"),
        help="Compare a saved diagnostic report against a built-in brightness curve.",
    )
    parser.add_argument(
        "--ambient-sensor",
        choices=("check", "apply"),
        help="Read the Windows ambient sensor or use it to control the built-in display.",
    )
    args = parser.parse_args()
    if args.compare_curve:
        from pathlib import Path
        from .recovery import compare_curve

        path, curve = args.compare_curve
        try:
            with Path(path).open("rb") as report:
                data = report.read(262145)
            if len(data) > 262144:
                raise ValueError("Diagnostics report exceeds 256 KiB.")
            print(json.dumps(compare_curve(json.loads(data.decode("utf-8-sig")), curve), indent=2))
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        return
    if os.name != "nt":
        parser.exit(1, "Auto Brightness requires Windows 10 or Windows 11.\n")
    if args.ambient_sensor:
        import subprocess
        from .ambient_sensor import run_sensor

        try:
            run_sensor(args.ambient_sensor)
        except KeyboardInterrupt:
            pass
        except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
            parser.error(str(exc))
        return
    if args.ddc_request:
        from .ddc_worker import serve

        serve(args.ddc_request)
        return
    if args.camera_worker:
        from .camera_worker import serve

        serve()
        return
    if args.list_cameras:
        from .devices import native_devices

        try:
            sys.stdout.reconfigure(encoding="utf-8")
            print(json.dumps(native_devices(), ensure_ascii=False))
        except Exception as exc:
            parser.exit(1, str(exc) + "\n")
        return
    if args.sample is not None or args.meter is not None:
        index = args.sample if args.sample is not None else args.meter
        if index < 0:
            parser.exit(1, "Invalid camera selection.\n")
        from .camera import camera_sample

        try:
            if args.camera_identity_json is not None:
                from .devices import native_devices

                identity = json.loads(args.camera_identity_json)
                if not any(
                    device["id"] == identity and device["index"] == index
                    for device in native_devices()
                ):
                    raise RuntimeError(
                        "Selected camera disconnected or reordered. Refresh cameras and try again."
                    )
            reading = camera_sample(
                index,
                preview=args.preview,
                region=[float(v) for v in args.region.split(",")],
                protection=args.protection,
                cadence=args.meter_cadence,
            )
            print(json.dumps(reading) if args.meter is not None else reading["level"])
        except Exception as exc:
            parser.exit(1, str(exc) + "\n")
        return

    if getattr(sys, "frozen", False):
        import ctypes

        handle = ctypes.windll.kernel32.GetConsoleWindow()
        if handle:
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(handle), 0)
    import msvcrt
    from .paths import DATA_DIR
    from .i18n import text
    from .settings import system_language

    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        from .qt_engine import Scheduler, Engine
        from .qt_ui import run_desktop
    except ImportError as exc:
        parser.exit(1, "Run Setup.cmd to install the updated interface. " + str(exc) + "\n")
    _app = QApplication.instance() or QApplication(sys.argv[:1])
    if args.self_test:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            settings = directory / "settings.json"
            curve = [[12, 0], [19, 25], [40, 100]]
            profiles = {"saved-external-display": {"low": 13, "high": 72}}
            settings.write_text(
                json.dumps(
                    dict(
                        low=13,
                        high=72,
                        brightness_curve="custom",
                        custom_points=curve,
                        display_profiles=profiles,
                    )
                ),
                encoding="utf-8",
            )
            root = Scheduler()
            engine = Engine(root, discover=False, directory=directory)
            root._brightness_backend = engine
            root.after(500, engine.close)
            run_desktop(root)
            from .settings import load_settings

            loaded = load_settings(directory)
            if loaded["custom_points"] != curve or loaded["display_profiles"] != profiles:
                parser.exit(
                    1, "Desktop smoke check did not preserve the saved curve or display profile.\n"
                )
            if (loaded["low"], loaded["high"]) != (13, 72):
                parser.exit(1, "Desktop smoke check did not preserve the saved brightness range.\n")
        print("Desktop smoke check passed: " + __version__)
        return
    language = system_language()
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with (DATA_DIR / "instance.lock").open("a+b") as instance:
            instance.seek(0, 2)
            if instance.tell() == 0:
                instance.write(b"0")
                instance.flush()
            instance.seek(0)
            try:
                msvcrt.locking(instance.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                QMessageBox.information(None, text(language, "app"), text(language, "already"))
                return
            root = Scheduler()
            root._brightness_backend = Engine(root)
            run_desktop(root)
    except OSError as exc:
        QMessageBox.critical(None, text(language, "cannot_start"), str(exc))
        sys.exit(1)


if __name__ == "__main__":
    main()
