"""Limit the number of factory runs that start agents at once.

Each invocation of `run`, `resume` or `retry` takes one slot lock under
`<state>/slots`. Locks use `flock`, so a killed process releases its slot
automatically. When every slot is busy, the next run prints who holds the
slots, waits without starting any agent, and reports when it gets a slot.
"""
from __future__ import annotations

import fcntl
import json
import os
import sys
import time
from pathlib import Path


class SlotLimiter:
    def __init__(
        self,
        state_dir: Path,
        thread: str,
        *,
        limit: int = 2,
        command: str = "run",
        poll_seconds: float = 1.0,
        announce_seconds: float = 60.0,
        stream=None,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.thread = thread
        self.limit = max(1, int(limit))
        self.command = command
        self.poll_seconds = poll_seconds
        self.announce_seconds = announce_seconds
        self.stream = stream
        self.slot: int | None = None
        self._fd: int | None = None
        self._thread_fd: int | None = None

    def _print(self, message: str) -> None:
        out = self.stream or sys.stdout
        print(message, file=out, flush=True)

    def _owner(self, slots_dir: Path, slot: int) -> str:
        path = slots_dir / f"slot-{slot}.lock"
        try:
            raw = path.read_text(encoding="utf-8").strip()
            data = json.loads(raw) if raw else {}
        except (OSError, json.JSONDecodeError):
            data = {}
        thread = data.get("thread") or "unknown run"
        pid = data.get("pid")
        since = data.get("since")
        parts = [f"slot {slot}: {thread}"]
        if pid:
            parts.append(f"pid {pid}")
        if isinstance(since, (int, float)):
            parts.append(time.strftime("%H:%M", time.localtime(since)))
        if data.get("command"):
            parts.append(str(data["command"]))
        return ", ".join(parts)

    def _print_waiting(self, slots_dir: Path, waited: float) -> None:
        self._print(
            f"[slots] waiting for a free factory slot ({self.limit}/{self.limit} busy):"
        )
        for slot in range(1, self.limit + 1):
            self._print(f"  - {self._owner(slots_dir, slot)}")
        self._print(
            f"[slots] {self.thread} waits here and starts automatically when a slot frees "
            f"(waited {int(waited)} s, Ctrl+C cancels)"
        )

    def _lock_thread(self, slots_dir: Path) -> None:
        """One process per thread: starting the same run twice waits for the first."""
        path = slots_dir / f"thread-{self.thread}.lock"
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        announced = False
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    self._thread_fd = fd
                    return
                except OSError:
                    if not announced:
                        self._print(f"[slots] {self.thread} is already running; waiting for it to finish")
                        announced = True
                    time.sleep(self.poll_seconds)
        except BaseException:
            os.close(fd)
            raise

    def __enter__(self) -> "SlotLimiter":
        slots_dir = self.state_dir / "slots"
        slots_dir.mkdir(parents=True, exist_ok=True)
        self._lock_thread(slots_dir)
        started = time.monotonic()
        waited_reported = False
        last_announce = 0.0
        try:
            while True:
                for slot in range(1, self.limit + 1):
                    path = slots_dir / f"slot-{slot}.lock"
                    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except OSError:
                        os.close(fd)
                        continue
                    if waited_reported:
                        self._print(f"[slots] slot {slot} free; starting {self.thread}")
                    self.slot = slot
                    self._fd = fd
                    owner = {
                        "thread": self.thread,
                        "pid": os.getpid(),
                        "command": self.command,
                        "since": time.time(),
                    }
                    os.ftruncate(fd, 0)
                    os.write(fd, (json.dumps(owner) + "\n").encode("utf-8"))
                    return self
                now = time.monotonic()
                if not waited_reported or now - last_announce >= self.announce_seconds:
                    self._print_waiting(slots_dir, now - started)
                    waited_reported = True
                    last_announce = now
                time.sleep(self.poll_seconds)
        except BaseException:
            self._release()
            raise

    def _release(self) -> None:
        if self._fd is not None:
            try:
                os.ftruncate(self._fd, 0)
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            finally:
                os.close(self._fd)
        self._fd = None
        self.slot = None
        if self._thread_fd is not None:
            try:
                fcntl.flock(self._thread_fd, fcntl.LOCK_UN)
            finally:
                os.close(self._thread_fd)
        self._thread_fd = None

    def __exit__(self, exc_type, exc, tb) -> None:
        self._release()
