from __future__ import annotations

import getpass
import http.client
import os
import pwd
import secrets
import select
import shutil
import signal
import socket
import subprocess
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any


TERMINAL_BASE_PATH = "/terminal"
_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
}


def _find_free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_tcp_ready(host: str, port: int, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.25):
                return True
        except OSError:
            time.sleep(0.05)
    return False


class TtydManager:
    """Manages a loopback-only ttyd subprocess behind Web Jtop's single port."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        auth: str | None = None,
        base_path: str = TERMINAL_BASE_PATH,
        ttyd_binary: str | None = None,
    ):
        self.enabled = enabled
        self.requested_auth = auth
        self.base_path = base_path.rstrip("/") or "/terminal"
        self.ttyd_binary = ttyd_binary or shutil.which("ttyd")
        self.port: int | None = None
        self.auth_mode: str = "disabled"
        self.generated_credential: str | None = None
        self._process: subprocess.Popen[bytes] | None = None
        self.last_error: str = ""

    def is_running(self) -> bool:
        return self._process is not None and self._process.poll() is None and self.port is not None

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "available": self.ttyd_binary is not None,
            "running": self.is_running(),
            "base_path": self.base_path,
            "auth_mode": self.auth_mode,
            "error": self.last_error or None,
        }

    def start(self) -> bool:
        if not self.enabled:
            return False
        if self.is_running():
            return True
        self.ttyd_binary = self.ttyd_binary or shutil.which("ttyd")
        if not self.ttyd_binary:
            self.last_error = "未安装 ttyd（可执行 sudo apt-get install -y ttyd）"
            return False

        port = _find_free_loopback_port()
        cmd = [
            self.ttyd_binary,
            "-i", "lo",
            "-p", str(port),
            "-b", self.base_path,
            "-W",
            "-t", "fontSize=14",
            "-t", 'theme={"background":"#0b0f17","foreground":"#e5edf8","cursor":"#76b900","selectionBackground":"#233049"}',
        ]
        shell_cmd = self._build_auth_and_shell_cmd(cmd)
        cmd.extend(shell_cmd)

        try:
            self._process = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
        except OSError as exc:
            self.last_error = f"启动 ttyd 失败: {exc}"
            self._process = None
            return False

        if not _wait_tcp_ready("127.0.0.1", port, timeout=3.0):
            stderr_txt = ""
            if self._process.poll() is not None and self._process.stderr:
                stderr_txt = self._process.stderr.read().decode(errors="replace").strip()
            self.stop()
            self.last_error = f"ttyd 启动超时{(': ' + stderr_txt) if stderr_txt else ''}"
            return False

        self.port = port
        self.last_error = ""
        return True

    def _build_auth_and_shell_cmd(self, cmd: list[str]) -> list[str]:
        if self.requested_auth:
            cmd.extend(["-c", self.requested_auth])
            self.auth_mode = "basic"
            user = self.requested_auth.split(":", 1)[0].strip()
            if os.geteuid() == 0 and user:
                try:
                    pwd.getpwnam(user)
                    return ["su", "-", user]
                except KeyError:
                    pass
            return ["bash", "-l"]

        if os.geteuid() == 0 and shutil.which("login"):
            self.auth_mode = "system-login"
            return [shutil.which("login") or "/bin/login"]

        # Non-root without explicit credentials: auto-generate a session password.
        user = getpass.getuser() or "jetson"
        password = secrets.token_urlsafe(9)
        credential = f"{user}:{password}"
        cmd.extend(["-c", credential])
        self.generated_credential = credential
        self.auth_mode = "generated-basic"
        return ["bash", "-l"]

    def stop(self) -> None:
        proc = self._process
        self._process = None
        self.port = None
        if proc is None:
            return
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                proc.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=2.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        if proc.stderr:
            try:
                proc.stderr.close()
            except OSError:
                pass


def is_websocket_upgrade(handler: BaseHTTPRequestHandler) -> bool:
    upgrade = handler.headers.get("Upgrade", "").lower()
    connection = handler.headers.get("Connection", "").lower()
    return upgrade == "websocket" and "upgrade" in connection


def proxy_http_to_ttyd(handler: BaseHTTPRequestHandler, upstream_port: int, method: str = "GET") -> None:
    conn = http.client.HTTPConnection("127.0.0.1", upstream_port, timeout=10.0)
    forward_headers: dict[str, str] = {}
    for key, value in handler.headers.items():
        low = key.lower()
        if low in _HOP_BY_HOP_HEADERS or low == "host":
            continue
        forward_headers[key] = value
    forward_headers["Host"] = f"127.0.0.1:{upstream_port}"

    body: bytes | None = None
    if method in {"POST", "PUT", "PATCH"}:
        length = int(handler.headers.get("Content-Length", "0") or "0")
        if length > 0:
            body = handler.rfile.read(length)

    try:
        conn.request(method, handler.path, body=body, headers=forward_headers)
        resp = conn.getresponse()
        data = resp.read()
    except OSError as exc:
        msg = f"ttyd upstream error: {exc}".encode("utf-8")
        handler.send_response(HTTPStatus.BAD_GATEWAY)
        handler.send_header("Content-Type", "text/plain; charset=utf-8")
        handler.send_header("Content-Length", str(len(msg)))
        handler.end_headers()
        try:
            handler.wfile.write(msg)
        except OSError:
            pass
        return
    finally:
        conn.close()

    handler.send_response(resp.status, resp.reason)
    for key, value in resp.getheaders():
        low = key.lower()
        if low in _HOP_BY_HOP_HEADERS or low == "content-length":
            continue
        handler.send_header(key, value)
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    if method != "HEAD":
        try:
            handler.wfile.write(data)
        except OSError:
            pass


def proxy_websocket_to_ttyd(handler: BaseHTTPRequestHandler, upstream_port: int) -> None:
    """Transparent bidirectional TCP tunnel after forwarding the WS upgrade."""
    upstream: socket.socket | None = None
    try:
        upstream = socket.create_connection(("127.0.0.1", upstream_port), timeout=5.0)
        upstream.settimeout(None)
        lines = [f"{handler.command} {handler.path} HTTP/1.1"]
        for key, value in handler.headers.items():
            low = key.lower()
            if low == "host":
                lines.append(f"Host: 127.0.0.1:{upstream_port}")
            elif low == "origin":
                lines.append(f"Origin: http://127.0.0.1:{upstream_port}")
            else:
                lines.append(f"{key}: {value}")
        raw_req = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
        upstream.sendall(raw_req)

        client_sock = handler.connection
        client_sock.settimeout(None)
        sockets = [client_sock, upstream]
        while True:
            readable, _, errored = select.select(sockets, [], sockets, 30.0)
            if errored:
                break
            if not readable:
                continue
            for sock in readable:
                data = sock.recv(65536)
                if not data:
                    return
                target = upstream if sock is client_sock else client_sock
                target.sendall(data)
    except OSError:
        pass
    finally:
        handler.close_connection = True
        if upstream is not None:
            try:
                upstream.close()
            except OSError:
                pass
