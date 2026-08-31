from __future__ import annotations

import json
import logging
import os
import pty
import select
import shlex
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
    duration: float
    timed_out: bool = False


class CommandRunner:
    def __init__(self, log_path: Path | None = None):
        self.log_path = log_path
        self.logger = logging.getLogger("factory_test.command")

    def run(
        self,
        cmd: list[str],
        timeout: float = 30,
        check: bool = False,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        terminate_process_group: bool = False,
    ) -> CommandResult:
        if not cmd or not all(isinstance(part, str) for part in cmd):
            raise ValueError("cmd must be a non-empty list of strings")
        started = time.monotonic()
        timed_out = False
        try:
            if terminate_process_group:
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                    cwd=cwd,
                    start_new_session=True,
                )
                try:
                    stdout, stderr = process.communicate(timeout=timeout)
                    result = CommandResult(
                        process.returncode, stdout, stderr, time.monotonic() - started,
                    )
                except subprocess.TimeoutExpired as exc:
                    timed_out = True
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        stdout, stderr = process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        stdout, stderr = process.communicate()
                    result = CommandResult(
                        124,
                        _as_text(exc.stdout) + _new_output(stdout, exc.stdout),
                        _as_text(exc.stderr) + _new_output(stderr, exc.stderr),
                        time.monotonic() - started,
                        timed_out=True,
                    )
            else:
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                    env=env,
                    cwd=cwd,
                )
                result = CommandResult(
                    proc.returncode, proc.stdout, proc.stderr,
                    time.monotonic() - started,
                )
        except FileNotFoundError as exc:
            result = CommandResult(127, "", str(exc), time.monotonic() - started)
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            result = CommandResult(
                124,
                _as_text(exc.stdout),
                _as_text(exc.stderr) or f"command timed out after {timeout}s",
                time.monotonic() - started,
                timed_out=True,
            )
        self._record(cmd, result, cwd)
        if check and result.returncode != 0:
            reason = "timed out" if timed_out else f"exited {result.returncode}"
            raise RuntimeError(f"{shlex.join(cmd)} {reason}: {result.stderr.strip()}")
        return result

    def run_live(
        self,
        cmd: list[str],
        timeout: float = 30,
        cwd: Path | None = None,
    ) -> CommandResult:
        """Run a command through a pseudo-terminal, teeing its progress to stdout."""
        if not cmd or not all(isinstance(part, str) for part in cmd):
            raise ValueError("cmd must be a non-empty list of strings")
        started = time.monotonic()
        master, slave = pty.openpty()
        output = bytearray()
        timed_out = False
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=None,
                stdout=slave,
                stderr=slave,
                cwd=cwd,
                start_new_session=True,
            )
            os.close(slave)
            slave = -1
            while True:
                if time.monotonic() - started > timeout:
                    timed_out = True
                    os.killpg(proc.pid, signal.SIGTERM)
                    break
                ready, _, _ = select.select([master], [], [], 0.1)
                if ready:
                    try:
                        chunk = os.read(master, 4096)
                    except OSError:
                        chunk = b""
                    if chunk:
                        output.extend(chunk)
                        sys.stdout.buffer.write(chunk)
                        sys.stdout.buffer.flush()
                    else:
                        break
                if proc.poll() is not None and not ready:
                    break
            try:
                returncode = proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                returncode = proc.wait()
            if timed_out:
                returncode = 124
        except FileNotFoundError as exc:
            output.extend(str(exc).encode())
            returncode = 127
        finally:
            if slave >= 0:
                os.close(slave)
            os.close(master)
        text = output.decode(errors="replace")
        result = CommandResult(returncode, text, "command timed out" if timed_out else "", time.monotonic() - started, timed_out)
        self._record(cmd, result, cwd)
        return result

    def _record(self, cmd: list[str], result: CommandResult, cwd: Path | None = None) -> None:
        self.logger.debug("command=%s rc=%s duration=%.3fs", shlex.join(cmd), result.returncode, result.duration)
        if not self.log_path:
            return
        payload = {
            "command": cmd,
            "cwd": str(cwd) if cwd else None,
            "returncode": result.returncode,
            "duration": round(result.duration, 3),
            "timed_out": result.timed_out,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _as_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    return value.decode(errors="replace") if isinstance(value, bytes) else value


def _new_output(complete: str, partial: str | bytes | None) -> str:
    """Return only data not already carried by TimeoutExpired."""
    prefix = _as_text(partial)
    return complete[len(prefix):] if complete.startswith(prefix) else complete
