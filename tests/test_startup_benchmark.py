import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from room_brightness.startup_benchmark import camera_seconds_per_minute, measure, print_comparison


class StartupBenchmarkTests(unittest.TestCase):
    def test_comparison_is_ascii_and_keeps_numeric_json_values(self):
        from io import StringIO
        from contextlib import redirect_stdout

        output = StringIO()
        with redirect_stdout(output):
            result = print_comparison("Startup", 1, 1.25, "s")
        self.assertEqual(output.getvalue().encode("ascii"), b"Startup: 1.00 -> 1.25 s (+0.25 s)\n")
        self.assertEqual(result["delta"], 0.25)
        self.assertIsNone(print_comparison("Startup", None, 1.25, "s", emit=False)["delta"])

    def test_camera_activity_rate_needs_valid_session_duration(self):
        self.assertEqual(
            camera_seconds_per_minute({"camera_seconds": 15, "uptime_seconds": 120}), 7.5
        )
        self.assertIsNone(camera_seconds_per_minute({"camera_seconds": 15, "uptime_seconds": 0}))
        self.assertIsNone(
            camera_seconds_per_minute({"camera_seconds": float("nan"), "uptime_seconds": 60})
        )

    def test_reports_median_of_successful_smoke_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / "AutoBrightness.exe"
            executable.touch()
            times = iter([0.0, 1.0, 3.0, 5.0, 9.0, 14.0])
            runner = Mock(
                return_value=SimpleNamespace(
                    returncode=0, stdout="Desktop smoke check passed", stderr=""
                )
            )

            result = measure(executable, 3, runner=runner, clock=lambda: next(times))

        self.assertEqual(result["samples_seconds"], [1.0, 2.0, 5.0])
        self.assertEqual(result["median_seconds"], 2.0)
        self.assertEqual(runner.call_count, 3)

    def test_rejects_unusable_sample_count_and_failed_launch(self):
        with tempfile.TemporaryDirectory() as folder:
            executable = Path(folder) / "AutoBrightness.exe"
            executable.touch()
            with self.assertRaises(ValueError):
                measure(executable, 2)
            with self.assertRaisesRegex(RuntimeError, "smoke check failed"):
                measure(
                    executable,
                    3,
                    runner=lambda *args, **kwargs: SimpleNamespace(
                        returncode=1, stdout="", stderr="failed"
                    ),
                )


if __name__ == "__main__":
    unittest.main()
