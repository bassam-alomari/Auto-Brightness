import io
import json
import subprocess
import sys
from threading import Event
import unittest
from unittest.mock import patch

from room_brightness.camera_worker import CameraWorker, serve


def fake_process(command, **kwargs):
    script = (
        "import json,sys\n"
        "for line in sys.stdin:\n"
        "    request = json.loads(line)\n"
        "    if request['index'] >= 0:\n"
        "        reading = {'level': request['index'], 'confidence': 1, 'score': 0}\n"
        "        print(json.dumps({'reading': reading}), flush=True)\n"
    )
    return real_popen([sys.executable, "-c", script], **kwargs)


real_popen = subprocess.Popen


class CameraWorkerTests(unittest.TestCase):
    def test_reuses_process_and_recovers_after_timeout(self):
        worker = CameraWorker()
        self.addCleanup(worker.close)
        stop = Event()
        with patch("room_brightness.camera_worker.subprocess.Popen", side_effect=fake_process):
            self.assertEqual(worker.sample(20, stop)["level"], 20)
            first_process = worker.process
            self.assertEqual(worker.sample(30, stop)["level"], 30)
            self.assertIs(worker.process, first_process)
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                worker.sample(-1, stop, timeout=0.2)
            self.assertIsNone(worker.process)
            self.assertEqual(worker.sample(12, stop)["level"], 12)
            self.assertIsNot(worker.process, first_process)
            stop.set()
            with self.assertRaisesRegex(RuntimeError, "Stopped"):
                worker.sample(15, stop)
            self.assertIsNone(worker.process)

    def test_worker_checks_identity_again_for_every_request(self):
        request = dict(index=0, identity="expected", preview=False, region=None, protection=False)
        input_stream = io.StringIO(json.dumps(request) + "\n" + json.dumps(request) + "\n")
        output = io.StringIO()
        with (
            patch("sys.stdin", input_stream),
            patch("sys.stdout", output),
            patch(
                "room_brightness.devices.native_devices",
                side_effect=[
                    [{"id": "expected", "index": 0}],
                    [{"id": "replacement", "index": 0}],
                ],
            ),
            patch(
                "room_brightness.camera_worker.camera_sample", return_value={"level": 20}
            ) as capture,
        ):
            serve()
        first, second = map(json.loads, output.getvalue().splitlines())
        self.assertEqual(first["reading"]["level"], 20)
        self.assertIn("disconnected or reordered", second["error"])
        capture.assert_called_once_with(0, False, None, False)
