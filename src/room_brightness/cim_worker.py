"""Opt-in, bounded Windows CIM worker for internal display control."""

import atexit
import subprocess
from queue import Empty, Queue
from threading import Lock, Thread

from .paths import RESOURCE_DIR


class CimWorker:
    def __init__(self):
        self.lock = Lock()
        self.process = None
        self.replies = None

    @staticmethod
    def read_replies(stream, replies):
        with stream:
            for line in stream:
                replies.put(line.rstrip("\r\n"))
        replies.put(None)

    def start(self):
        self.close()
        self.process = process = subprocess.Popen(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(RESOURCE_DIR / "brightness.ps1"),
                "-Action",
                "worker",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.replies = Queue()
        Thread(target=self.read_replies, args=(process.stdout, self.replies), daemon=True).start()

    def close(self):
        process, self.process = self.process, None
        if process is not None:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=2)
            process.stdin.close()

    def request(self, value, timeout=20):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.start()
            try:
                self.process.stdin.write(f"{-1 if value is None else value}\n")
                self.process.stdin.flush()
                reply = self.replies.get(timeout=timeout)
                if not reply:
                    raise OSError("CIM worker terminated.")
            except (OSError, Empty) as error:
                self.close()
                raise RuntimeError("CIM worker failed or timed out.") from error
            status, separator, payload = reply.partition("|")
            if status == "ERROR" and separator:
                raise RuntimeError(payload)
            if status == "OK" and payload.isdecimal() and 0 <= int(payload) <= 100:
                return int(payload)
            self.close()
            raise RuntimeError("Invalid brightness data from CIM worker.")


worker = CimWorker()
atexit.register(worker.close)
