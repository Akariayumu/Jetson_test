from __future__ import annotations

import argparse
import hmac
import json
import signal
import socket
import sys
import threading
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Sequence
from urllib.parse import parse_qs, urlparse

from .collector import JetsonCollector, TelemetryHub, format_history_csv, list_lan_ipv4_addresses
from .control import JetsonController
from .service import install_service, service_status, uninstall_service
from .terminal import (
    TERMINAL_BASE_PATH,
    TtydManager,
    is_websocket_upgrade,
    proxy_http_to_ttyd,
    proxy_websocket_to_ttyd,
)
from .ui import INDEX_HTML


DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 1234
DEFAULT_INTERVAL = 1.0
DEFAULT_HISTORY = 300


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _make_handler(
    hub: TelemetryHub,
    controller: JetsonController,
    terminal: TtydManager,
    token: str | None = None,
):
    base_prefix = terminal.base_path

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def do_HEAD(self) -> None:
            parsed = urlparse(self.path)
            if self._is_terminal_path(parsed.path):
                if terminal.is_running() and terminal.port is not None:
                    proxy_http_to_ttyd(self, terminal.port, method="HEAD")
                else:
                    self._send_empty(HTTPStatus.SERVICE_UNAVAILABLE)
                return
            if parsed.path in {
                "/", "/index.html", "/healthz", "/api/info", "/api/metrics",
                "/api/history", "/api/export.csv", "/api/control/status",
            }:
                self._send_empty(HTTPStatus.OK)
                return
            self._send_empty(HTTPStatus.NOT_FOUND)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if self._is_terminal_path(path):
                self._handle_terminal(path, method="GET")
                return
            if path in {"/", "/index.html"}:
                self._send_bytes(INDEX_HTML.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/healthz":
                self._send_json({"ok": True})
                return
            if path == "/api/info":
                info = hub.collector.static_info()
                info["control"] = controller.status()
                info["terminal"] = terminal.status()
                info["token_required"] = bool(token)
                self._send_json(info)
                return
            if path == "/api/control/status":
                latest = hub.latest()
                payload = controller.status()
                payload["power_mode"] = latest.get("power_mode")
                payload["fan"] = latest.get("fan")
                payload["token_required"] = bool(token)
                self._send_json(payload)
                return
            if path == "/api/metrics":
                self._send_json(hub.latest())
                return
            if path == "/api/history":
                query = parse_qs(parsed.query)
                limit: int | None = None
                if "limit" in query:
                    try:
                        limit = int(query["limit"][0])
                    except ValueError:
                        limit = None
                self._send_json({
                    "interval_s": hub.interval_s,
                    "samples": hub.history(limit=limit),
                })
                return
            if path == "/api/export.csv":
                csv_text = format_history_csv(hub.history())
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                host = socket.gethostname()
                headers = {
                    "Content-Disposition": f'attachment; filename="jetson_jtop_{host}_{stamp}.csv"',
                }
                self._send_bytes(csv_text.encode("utf-8"), "text/csv; charset=utf-8", extra_headers=headers)
                return
            if path == "/api/stream":
                self._stream_sse()
                return
            self._send_json({"error": "not found"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if self._is_terminal_path(path):
                self._handle_terminal(path, method="POST")
                return
            if not path.startswith("/api/control/"):
                self._send_json({"ok": False, "message": "not found"}, status=HTTPStatus.NOT_FOUND)
                return
            if not self._authorized_for_control():
                self._send_json(
                    {"ok": False, "message": "访问令牌无效或缺失（请在右上角输入控制令牌）"},
                    status=HTTPStatus.UNAUTHORIZED,
                )
                return
            body = self._read_json_body()
            if body is None:
                self._send_json({"ok": False, "message": "请求体必须为合法 JSON"}, status=HTTPStatus.BAD_REQUEST)
                return

            if path == "/api/control/power-mode":
                try:
                    mode_id = int(body["mode"])
                except (KeyError, TypeError, ValueError):
                    self._send_json({"ok": False, "message": "缺少整数参数 mode"}, status=HTTPStatus.BAD_REQUEST)
                    return
                result = controller.set_power_mode(mode_id)
                if result.ok:
                    hub.collector._read_power_mode(force=True)
                self._send_control_result(result)
                return

            if path == "/api/control/fan":
                mode = str(body.get("mode", "")).strip()
                pwm = body.get("pwm")
                if pwm is not None:
                    try:
                        pwm = int(pwm)
                    except (TypeError, ValueError):
                        self._send_json({"ok": False, "message": "pwm 必须为 0-255 整数"}, status=HTTPStatus.BAD_REQUEST)
                        return
                result = controller.set_fan_mode(mode, pwm=pwm)
                self._send_control_result(result)
                return

            if path == "/api/control/clocks":
                if "locked" not in body or not isinstance(body["locked"], bool):
                    self._send_json({"ok": False, "message": "缺少布尔参数 locked"}, status=HTTPStatus.BAD_REQUEST)
                    return
                result = controller.set_clocks_locked(body["locked"])
                self._send_control_result(result)
                return

            self._send_json({"ok": False, "message": "unknown control action"}, status=HTTPStatus.NOT_FOUND)

        def _is_terminal_path(self, path: str) -> bool:
            return path == base_prefix or path.startswith(base_prefix + "/")

        def _handle_terminal(self, path: str, method: str) -> None:
            if not terminal.enabled:
                self._send_json(
                    {"ok": False, "message": "Web 终端未启用（需使用 --with-terminal 启动）"},
                    status=HTTPStatus.NOT_FOUND,
                )
                return
            if not terminal.is_running() or terminal.port is None:
                self._send_json(
                    {"ok": False, "message": terminal.last_error or "ttyd 终端未运行"},
                    status=HTTPStatus.SERVICE_UNAVAILABLE,
                )
                return
            if path == base_prefix and method == "GET" and not is_websocket_upgrade(self):
                self.send_response(HTTPStatus.MOVED_PERMANENTLY)
                self.send_header("Location", base_prefix + "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if is_websocket_upgrade(self):
                proxy_websocket_to_ttyd(self, terminal.port)
                return
            proxy_http_to_ttyd(self, terminal.port, method=method)

        def _authorized_for_control(self) -> bool:
            if not token:
                return True
            supplied = self.headers.get("X-Jtop-Token", "")
            return bool(supplied) and hmac.compare_digest(supplied, token)

        def _read_json_body(self) -> dict | None:
            try:
                length = int(self.headers.get("Content-Length", "0") or "0")
            except ValueError:
                return None
            if length < 0 or length > 65536:
                return None
            raw = self.rfile.read(length) if length else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None
            return data if isinstance(data, dict) else None

        def _send_control_result(self, result) -> None:
            payload = result.to_dict()
            payload["control"] = controller.status()
            status = HTTPStatus.OK if result.ok else HTTPStatus.BAD_REQUEST
            if not result.ok and not controller.enabled:
                status = HTTPStatus.FORBIDDEN
            self._send_json(payload, status=status)

        def _send_empty(self, status: HTTPStatus) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send_json(self, payload: dict, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status=status)

        def _send_bytes(
            self,
            body: bytes,
            content_type: str,
            *,
            status: HTTPStatus = HTTPStatus.OK,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for key, value in extra_headers.items():
                    self.send_header(key, value)
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

        def _stream_sse(self) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            last_seq, initial = hub.latest_with_seq()
            try:
                self.wfile.write(f"data: {json.dumps(initial, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.flush()
            except OSError:
                return
            while True:
                seq, sample = hub.wait_next(last_seq, timeout=15.0)
                if sample is None:
                    if hub._stop_event.is_set():
                        return
                    try:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                    except OSError:
                        return
                    continue
                last_seq = seq
                try:
                    self.wfile.write(f"data: {json.dumps(sample, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                except OSError:
                    return

    return Handler


class WebJtopServer:
    """LAN-accessible web jtop server with optional hardware control and ttyd terminal."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        interval_s: float = DEFAULT_INTERVAL,
        history_size: int = DEFAULT_HISTORY,
        collector: JetsonCollector | None = None,
        allow_control: bool = False,
        controller: JetsonController | None = None,
        with_terminal: bool = False,
        terminal_auth: str | None = None,
        terminal: TtydManager | None = None,
        token: str | None = None,
    ):
        self.host = host
        self.port = int(port)
        self.collector = collector or JetsonCollector()
        self.hub = TelemetryHub(self.collector, interval_s=interval_s, history_size=history_size)
        self.controller = controller or JetsonController(enabled=allow_control)
        self.terminal = terminal or TtydManager(
            enabled=with_terminal,
            auth=terminal_auth,
            base_path=TERMINAL_BASE_PATH,
        )
        self.token = token
        self._httpd: _ReusableThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def bound_port(self) -> int:
        if self._httpd is not None:
            return int(self._httpd.server_address[1])
        return self.port

    def access_urls(self) -> list[str]:
        port = self.bound_port
        if self.host not in {"0.0.0.0", "::", ""}:
            return [f"http://{self.host}:{port}"]
        urls = [f"http://{ip}:{port}" for ip in list_lan_ipv4_addresses()]
        urls.append(f"http://127.0.0.1:{port}")
        return urls

    def start_background(self) -> None:
        if self._httpd is not None:
            return
        if self.terminal.enabled:
            self.terminal.start()
        self.hub.start()
        self._httpd = _ReusableThreadingHTTPServer(
            (self.host, self.port),
            _make_handler(self.hub, self.controller, self.terminal, token=self.token),
        )
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="web-jtop-http", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self.hub.stop()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self.terminal.stop()


def is_port_listening(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=0.4):
            return True
    except OSError:
        return False


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Jetson 局域网轻量 Web Jtop（支持内嵌 ttyd 终端、硬件控制与自启）")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"监听地址（默认 {DEFAULT_HOST}）")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"监听端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL, help=f"采样周期秒数（默认 {DEFAULT_INTERVAL}）")
    parser.add_argument("--history", type=int, default=DEFAULT_HISTORY, help=f"历史缓冲点数（默认 {DEFAULT_HISTORY}）")
    parser.add_argument("--allow-control", action="store_true", help="启用网页功耗模式/风扇/锁频控制（需 root）")
    parser.add_argument("--token", help="可选：为硬件控制接口设置访问令牌")
    parser.add_argument("--with-terminal", action="store_true", help="启用单端口内嵌 ttyd Web 终端（/terminal/）")
    parser.add_argument("--terminal-auth", help="可选：为 ttyd 设置 Basic Auth 凭据（格式 user:pass）")
    parser.add_argument("--install-service", action="store_true", help="安装并立即启动 systemd 开机自启服务")
    parser.add_argument("--uninstall-service", action="store_true", help="停止并卸载 systemd 开机自启服务")
    parser.add_argument("--service-status", action="store_true", help="查看 systemd 服务运行状态")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not (1 <= args.port <= 65535):
        print(f"无效端口: {args.port}（范围 1-65535）", file=sys.stderr)
        return 2

    project_root = Path(__file__).resolve().parent.parent.parent
    if args.service_status:
        st = service_status()
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return 0 if st["active"] else 1
    if args.uninstall_service:
        ok, msg = uninstall_service()
        print(msg, file=sys.stdout if ok else sys.stderr)
        return 0 if ok else 1
    if args.install_service:
        ok, msg = install_service(
            project_root=project_root,
            host=args.host,
            port=args.port,
            interval_s=args.interval,
            history_size=args.history,
            allow_control=args.allow_control,
            with_terminal=args.with_terminal,
            terminal_auth=args.terminal_auth,
            token=args.token,
        )
        print(msg, file=sys.stdout if ok else sys.stderr)
        if ok:
            for ip in list_lan_ipv4_addresses():
                print(f"  局域网访问: http://{ip}:{args.port}")
        return 0 if ok else 1

    server = WebJtopServer(
        host=args.host,
        port=args.port,
        interval_s=args.interval,
        history_size=args.history,
        allow_control=args.allow_control,
        with_terminal=args.with_terminal,
        terminal_auth=args.terminal_auth,
        token=args.token,
    )

    def _handle_sigterm(signum, frame) -> None:  # noqa: ARG001
        raise KeyboardInterrupt

    previous_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        server.start_background()
        mode_parts = ["监控"]
        if args.allow_control:
            mode_parts.append("控制" + ("" if server.controller.is_root() else "(需root)"))
        if args.with_terminal:
            mode_parts.append("Web终端" if server.terminal.is_running() else "Web终端(不可用)")
        print("========================================")
        print(f" Jetson Web Jtop 已启动（{' + '.join(mode_parts)}）")
        print("========================================")
        for url in server.access_urls():
            print(f"  访问地址: {url}")
        if args.with_terminal:
            if server.terminal.is_running():
                print(f"  终端路径: /terminal/（认证: {server.terminal.auth_mode}）")
                if server.terminal.generated_credential:
                    print(f"  临时凭据: {server.terminal.generated_credential}")
            else:
                print(f"  终端告警: {server.terminal.last_error}", file=sys.stderr)
        print(f"  采样周期: {server.hub.interval_s}s | 历史窗口: {server.hub.history_size} 点")
        print("  按 Ctrl+C 停止服务")
        print("========================================", flush=True)
        while server._thread is not None and server._thread.is_alive():
            server._thread.join(timeout=0.5)
        return 0
    except OSError as exc:
        print(f"启动 Web Jtop 失败（{args.host}:{args.port}）: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nWeb Jtop 已停止。")
        return 0
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
        server.stop()


if __name__ == "__main__":
    raise SystemExit(main())
