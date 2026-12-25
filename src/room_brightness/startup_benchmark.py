"""Measure cold startup latency for the frozen desktop application's smoke path."""

import argparse
import json
import math
import statistics
import subprocess
import time
from pathlib import Path


def measure(executable, samples=5, runner=subprocess.run, clock=time.perf_counter):
    executable = Path(executable)
    if not executable.is_file():
        raise FileNotFoundError(executable)
    if type(samples) is not int or not 3 <= samples <= 15:
        raise ValueError("samples must be an integer between 3 and 15")

    elapsed = []
    for _ in range(samples):
        started = clock()
        result = runner(
            [str(executable), "--self-test"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        duration = clock() - started
        if result.returncode != 0 or "Desktop smoke check passed" not in result.stdout:
            raise RuntimeError("The desktop startup smoke check failed: " + result.stderr[-2000:])
        elapsed.append(duration)
    return {"samples_seconds": elapsed, "median_seconds": statistics.median(elapsed)}


def print_comparison(label, baseline, candidate, unit):
    def valid(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0

    if valid(baseline) and valid(candidate):
        print(
            f"{label}: {baseline:.2f} → {candidate:.2f} {unit} ({candidate - baseline:+.2f} {unit})"
        )
    else:
        print(f"{label}: no comparable data")


def camera_seconds_per_minute(session):
    uptime = session.get("uptime_seconds")
    active = session.get("camera_seconds")
    if (
        type(uptime) in (int, float)
        and math.isfinite(uptime)
        and uptime > 0
        and type(active) in (int, float)
        and math.isfinite(active)
        and active >= 0
    ):
        return active * 60 / uptime
    return None


def compare_reports(paths, scenario=None):
    reports = []
    for path in paths:
        with path.open("rb") as stream:
            data = stream.read(262145)
        if len(data) > 262144:
            raise ValueError("Diagnostics report exceeds 256 KiB.")
        report = json.loads(data)
        if not isinstance(report, dict) or report.get("app") != "Auto Brightness":
            raise ValueError("Expected an Auto Brightness diagnostics report.")
        session = report.get("session_performance")
        if not isinstance(session, dict):
            raise ValueError(
                "Export diagnostics with session performance metrics in both versions."
            )
        reports.append(session)
    before, after = reports
    if scenario:
        print(f"Scenario: {scenario}")
    print_comparison(
        "Camera active seconds per minute of session",
        camera_seconds_per_minute(before),
        camera_seconds_per_minute(after),
        "s/min",
    )
    print_comparison(
        "First verified automatic change",
        before.get("first_change_ms"),
        after.get("first_change_ms"),
        "ms",
    )
    print_comparison(
        "Total camera active time", before.get("camera_seconds"), after.get("camera_seconds"), "s"
    )
    print_comparison(
        "Session uptime", before.get("uptime_seconds"), after.get("uptime_seconds"), "s"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    parser.add_argument(
        "--baseline", type=Path, help="Compare startup against an older executable."
    )
    parser.add_argument("--reports", nargs=2, type=Path, metavar=("BASELINE", "CANDIDATE"))
    parser.add_argument("--scenario", help="Label the shared lighting and hardware scenario.")
    args = parser.parse_args()
    result = measure(args.executable, args.samples)
    values = ", ".join(f"{value:.2f}" for value in result["samples_seconds"])
    print(f"Cold startup smoke samples (seconds): {values}")
    print(f"Cold startup smoke median: {result['median_seconds']:.2f} seconds")
    if args.baseline:
        baseline = measure(args.baseline, args.samples)
        print_comparison(
            "Startup smoke median", baseline["median_seconds"], result["median_seconds"], "s"
        )
    if args.reports:
        try:
            compare_reports(args.reports, args.scenario)
        except (OSError, ValueError) as error:
            parser.error(str(error))


if __name__ == "__main__":
    main()
