from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any


SERVICE_NAME = "jetson-web-jtop.service"
SERVICE_PATH = Path("/etc/systemd/system") / SERVICE_NAME


def render_service_unit(
    *,
    project_root: Path,
    python_executable: str | None = None,
    host: str = "0.0.0.0",
    port: int = 1234,
    interval_s: float = 1.0,
    history_size: int = 300,
    allow_control: bool = True,
    with_terminal: bool = True,
    terminal_auth: str | None = None,
    token: str | None = None,
) -> str:
    py = python_executable or sys.executable
    cmd = [
        py, "-m", "factory_test.web_jtop",
        "--host", str(host),
        "--port", str(port),
        "--interval", str(interval_s),
        "--history", str(history_size),
    ]
    if allow_control:
        cmd.append("--allow-control")
    if with_terminal:
        cmd.append("--with-terminal")
    if terminal_auth:
        cmd.extend(["--terminal-auth", terminal_auth])
    if token:
        cmd.extend(["--token", token])
    exec_start = shlex.join(cmd)
    return (
        "[Unit]\n"
        "Description=Jetson_test LAN Web Jtop Monitor\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={project_root.resolve()}\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        "Environment=PYTHONDONTWRITEBYTECODE=1\n"
        f"ExecStart={exec_start}\n"
        "Restart=on-failure\n"
        "RestartSec=3\n"
        "KillMode=control-group\n"
        "\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def _run_systemctl(args: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(["systemctl", *args], capture_output=True, text=True, check=False, timeout=20)
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def install_service(
    *,
    project_root: Path,
    service_path: Path = SERVICE_PATH,
    host: str = "0.0.0.0",
    port: int = 1234,
    interval_s: float = 1.0,
    history_size: int = 300,
    allow_control: bool = True,
    with_terminal: bool = True,
    terminal_auth: str | None = None,
    token: str | None = None,
) -> tuple[bool, str]:
    if os.geteuid() != 0 and service_path == SERVICE_PATH:
        return False, "安装 systemd 开机自启服务需要 root 权限（请使用 sudo）"
    unit = render_service_unit(
        project_root=project_root,
        host=host,
        port=port,
        interval_s=interval_s,
        history_size=history_size,
        allow_control=allow_control,
        with_terminal=with_terminal,
        terminal_auth=terminal_auth,
        token=token,
    )
    service_path.parent.mkdir(parents=True, exist_ok=True)
    service_path.write_text(unit, encoding="utf-8")
    if service_path != SERVICE_PATH:
        return True, f"已生成服务文件: {service_path}"
    # Disable Ubuntu's unauthenticated standalone ttyd service if installed.
    _run_systemctl(["disable", "--now", "ttyd.service"])
    rc, out = _run_systemctl(["daemon-reload"])
    if rc != 0:
        return False, f"systemctl daemon-reload 失败: {out}"
    rc, out = _run_systemctl(["enable", "--now", SERVICE_NAME])
    if rc != 0:
        return False, f"启动 {SERVICE_NAME} 失败: {out}"
    return True, f"已安装并启动开机自启服务 {SERVICE_NAME}（端口 {port}）"


def uninstall_service(service_path: Path = SERVICE_PATH) -> tuple[bool, str]:
    if os.geteuid() != 0 and service_path == SERVICE_PATH:
        return False, "卸载 systemd 服务需要 root 权限（请使用 sudo）"
    if service_path == SERVICE_PATH:
        _run_systemctl(["disable", "--now", SERVICE_NAME])
    try:
        service_path.unlink(missing_ok=True)
    except OSError as exc:
        return False, f"删除服务文件失败: {exc}"
    if service_path == SERVICE_PATH:
        _run_systemctl(["daemon-reload"])
    return True, f"已卸载并停止 {SERVICE_NAME}"


def service_status(service_path: Path = SERVICE_PATH) -> dict[str, Any]:
    installed = service_path.is_file()
    rc_active, active = _run_systemctl(["is-active", SERVICE_NAME]) if installed else (3, "inactive")
    rc_enabled, enabled = _run_systemctl(["is-enabled", SERVICE_NAME]) if installed else (1, "disabled")
    return {
        "name": SERVICE_NAME,
        "installed": installed,
        "active": rc_active == 0 and active.strip() == "active",
        "enabled": rc_enabled == 0 and enabled.strip() == "enabled",
        "state": active.strip() or "unknown",
        "path": str(service_path),
    }
