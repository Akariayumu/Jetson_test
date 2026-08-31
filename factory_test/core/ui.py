from __future__ import annotations

import sys
import threading
import time


def interactive() -> bool:
    return sys.stdout.isatty()


def progress_bar(current: int, total: int, width: int = 24) -> str:
    ratio = current / total if total else 1.0
    filled = min(width, max(0, round(width * ratio)))
    return f"[{'#' * filled}{'-' * (width - filled)}] {ratio:6.1%}"


class TestPulse:
    def __init__(self, name: str, current: int, total: int):
        self.name = name
        self.current = current
        self.total = total
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = 0.0

    def __enter__(self) -> "TestPulse":
        if not interactive():
            return self
        self._started = time.monotonic()
        self._thread = threading.Thread(target=self._animate, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_: object) -> None:
        if not self._thread:
            return
        self._stop.set()
        self._thread.join()
        sys.stdout.write("\r\033[2K")
        sys.stdout.flush()

    def _animate(self) -> None:
        frames = "|/-\\"
        frame = 0
        while not self._stop.wait(0.1):
            elapsed = time.monotonic() - self._started
            text = (
                f"\r\033[2K{progress_bar(self.current - 1, self.total)} "
                f"{frames[frame % len(frames)]} 正在测试 {self.name}  {elapsed:6.1f}s"
            )
            sys.stdout.write(text)
            sys.stdout.flush()
            frame += 1
