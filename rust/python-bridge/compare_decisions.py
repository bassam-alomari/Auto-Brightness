"""Replay identical custom curve decisions with Python and the optional Rust bridge."""

import random
from statistics import median
from timeit import repeat

from room_brightness import comfort
from room_brightness.adaptive import AdaptiveController
from room_brightness.settings import DEFAULTS


def readings():
    rng = random.Random(571)
    for light in (16, 16, 20, 20, 24, 24, 16, 16):
        yield {"level": light, "confidence": 1}
    for _ in range(4000):
        light = rng.choice((16, 18, 20, 22, 26)) + rng.uniform(-1, 1)
        yield {
            "level": light,
            "confidence": rng.choice((0.15, 0.3, 0.9, 1)),
            "pair_levels": [light, light + rng.choice((0, 2, 8))],
        }


def replay(sequence):
    controller = AdaptiveController(
        low=10,
        high=80,
        mapping="image",
        image_curve="custom",
        options=DEFAULTS.copy(),
        expected=15,
    )
    current = 15
    trace = []
    for i, reading in enumerate(sequence):
        target = controller.update(reading, current, i * 10)
        trace.append((target, controller.reason))
        if target != current:
            controller.committed(target)
            current = target
    return trace


def main():
    rust = comfort._rust_decide_curve
    if rust is None:
        raise SystemExit("Build the extension and enable AUTO_BRIGHTNESS_RUST_CURVE first.")
    sequence = tuple(readings())
    try:
        measurements = {}
        for name, backend in (("Python", None), ("Rust via PyO3", rust)):
            comfort._rust_decide_curve = backend
            trace = replay(sequence)
            timings = repeat(lambda: replay(sequence), number=15, repeat=7)
            measurements[name] = trace, median(timings) * 1e6 / (len(sequence) * 15)
        baseline, _ = measurements["Python"]
        for name, (trace, microseconds) in measurements.items():
            assert trace == baseline, f"{name} brightness decision or reason diverged"
            values = [15, *(target for target, _ in trace)]
            writes = sum(a != b for a, b in zip(values, values[1:]))
            print(
                f"{name}: {len(trace)} decisions, {writes} brightness changes, {microseconds:.3f} us/reading"
            )
    finally:
        comfort._rust_decide_curve = rust


if __name__ == "__main__":
    main()
