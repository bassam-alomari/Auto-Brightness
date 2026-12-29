"""Keep native Windows DDC/CI requests outside the desktop process."""

import json
from queue import Empty, Queue
import subprocess
import sys
from threading import Event, Thread
from time import monotonic


def serve(request_json):
    from . import monitors

    request = json.loads(request_json)
    identity = request["identity"]

    def send(**response):
        print(json.dumps(response), flush=True)

    try:
        if request["operation"] == "enumerate":
            with monitors.Native().handles() as items:
                result = [(identity, name) for identity, name, _ in items]
        elif request["operation"] == "smooth":
            result = monitors.smooth(
                request["start"],
                request["target"],
                Event(),
                lambda value: send(progress=value),
                request["duration"],
                target_identity=identity,
            )
        else:
            result = monitors.brightness(request["value"], target=identity)
        send(result=result)
    except (RuntimeError, OSError, ValueError) as error:
        send(error=str(error))


def request(identity, *, cancel=None, progress=None, timeout=4, **payload):
    from .camera_worker import read_replies

    if cancel is not None and cancel.is_set():
        return payload["start"], False
    command = [sys.executable]
    if not getattr(sys, "frozen", False):
        command += ["-m", "room_brightness"]
    command += ["--ddc-request=" + json.dumps(dict(identity=identity, **payload))]
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    replies = Queue()
    reader = Thread(target=read_replies, args=(process.stdout, replies), daemon=True)
    reader.start()
    started = monotonic()
    deadline = started + timeout
    hard_deadline = deadline + (payload["duration"] + 12 if payload["operation"] == "smooth" else 0)
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise RuntimeError(
                    "External display transition stopped. Brightness needs readback."
                )
            remaining = min(deadline, hard_deadline) - monotonic()
            if remaining <= 0:
                raise RuntimeError("External display did not respond before the DDC/CI timeout.")
            try:
                line = replies.get(timeout=min(remaining, 0.05))
            except Empty:
                continue
            if line is None:
                raise RuntimeError(
                    "The external display worker exited before reporting brightness."
                )
            response = json.loads(line)
            if "error" in response:
                raise RuntimeError(response["error"])
            if "result" in response:
                result = response["result"]
                return tuple(result) if payload["operation"] == "smooth" else result
            if progress is not None:
                progress(response["progress"])
                deadline = monotonic() + timeout
    finally:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=2)
        reader.join(timeout=1)
        process.stdout.close()
