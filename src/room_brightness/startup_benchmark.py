"""Measure cold startup latency for the frozen desktop application's smoke path."""

import argparse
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("executable", type=Path)
    parser.add_argument("--samples", type=int, default=5)
    args = parser.parse_args()
    result = measure(args.executable, args.samples)
    values = ", ".join(f"{value:.2f}" for value in result["samples_seconds"])
    print(f"Cold startup smoke samples (seconds): {values}")
    print(f"Cold startup smoke median: {result['median_seconds']:.2f} seconds")


if __name__ == "__main__":
    main()
