"""Regression checks for a stuck driver and a healthy independent display."""

from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from threading import Event
import time
import unittest
from unittest.mock import patch

from room_brightness.ddc_worker import request


class DdcDeadlineTests(unittest.TestCase):
    def test_slow_driver_is_terminated_without_waiting_to_read_another_display(self):
        launch = subprocess.Popen
        slow_started = Event()
        children = []

        def fake_driver(command, **kwargs):
            slow = '"identity": "slow"' in command[-1]
            script = "import time; time.sleep(30)" if slow else "print('{\"result\": 52}')"
            child = launch([sys.executable, "-c", script], **kwargs)
            children.append(child)
            if slow:
                slow_started.set()
            return child

        started = time.monotonic()
        with (
            patch("room_brightness.ddc_worker.subprocess.Popen", side_effect=fake_driver),
            ThreadPoolExecutor(max_workers=2) as workers,
        ):
            slow = workers.submit(request, "slow", operation="brightness", value=None, timeout=1.5)
            self.assertTrue(slow_started.wait(3))
            healthy = workers.submit(request, "healthy", operation="brightness", value=None)
            self.assertEqual(healthy.result(timeout=3), 52)
            with self.assertRaisesRegex(RuntimeError, "DDC/CI timeout"):
                slow.result(timeout=3)
        self.assertLess(time.monotonic() - started, 6)
        self.assertTrue(all(child.poll() is not None for child in children))
