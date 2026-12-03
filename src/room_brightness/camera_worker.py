"""Optional camera process reuse; every request opens and releases its camera."""

import json
from queue import Empty, Queue
import subprocess
import sys
from threading import Lock, Thread
import time

from .camera import camera_sample, validate_measurement


def serve():
    from .devices import native_devices

    for line in sys.stdin:
        try:
            request = json.loads(line)
            index = request["index"]
            if not any(
                device["id"] == request["identity"] and device["index"] == index
                for device in native_devices()
            ):
                raise RuntimeError(
                    "Selected camera disconnected or reordered. Refresh cameras and try again."
                )
            reading = camera_sample(
                index, request["preview"], request["region"], request["protection"]
            )
            response = {"reading": reading}
        except (RuntimeError, ValueError, OSError) as error:
            response = {"error": str(error)}
        print(json.dumps(response), flush=True)


def read_replies(stdout, replies):
    try:
        for line in stdout:
            replies.put(line)
    finally:
        replies.put(None)


class CameraWorker:
    def __init__(self):
        self.process = None
        self.replies = None
        self.reader = None
        self.lock = Lock()

    def start(self):
        command = [sys.executable] + (
            [] if getattr(sys, "frozen", False) else ["-m", "room_brightness"]
        )
        self.process = subprocess.Popen(
            command + ["--camera-worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.replies = Queue()
        self.reader = Thread(
            target=read_replies, args=(self.process.stdout, self.replies), daemon=True
        )
        self.reader.start()

    def close(self):
        with self.lock:
            self.close_process()

    def close_process(self):
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.reader.join()
        self.process.stdin.close()
        self.process.stdout.close()
        self.process = self.reader = self.replies = None

    def sample(
        self,
        index,
        cancel,
        timeout=15,
        preview=False,
        region=None,
        protection=False,
        expected_identity=None,
    ):
        with self.lock:
            if cancel.is_set():
                self.close_process()
                raise RuntimeError("Stopped.")
            if self.process is not None and self.process.poll() is not None:
                self.close_process()
            if self.process is None:
                self.start()
            try:
                self.process.stdin.write(
                    json.dumps(
                        dict(
                            index=index,
                            identity=expected_identity,
                            preview=preview,
                            region=region,
                            protection=protection,
                        )
                    )
                    + "\n"
                )
                self.process.stdin.flush()
                deadline = time.monotonic() + timeout
                while True:
                    if cancel.is_set():
                        raise RuntimeError("Stopped.")
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise RuntimeError(
                            "Camera timed out. Refresh the camera list and try again."
                        )
                    try:
                        response = self.replies.get(timeout=min(0.1, remaining))
                        break
                    except Empty:
                        continue
                if cancel.is_set():
                    raise RuntimeError("Stopped.")
                if response is None:
                    raise RuntimeError("Camera worker stopped unexpectedly.")
                payload = json.loads(response)
                if "error" in payload:
                    raise RuntimeError("Could not measure camera light: " + payload["error"])
                return validate_measurement(payload["reading"])
            except (OSError, ValueError, RuntimeError, KeyError):
                self.close_process()
                raise
