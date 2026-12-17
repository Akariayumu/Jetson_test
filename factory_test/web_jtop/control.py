from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any


STRESS_STATUS_PATH = Path("/tmp/jetson-factory-stress.json")
CLOCKS_STATE_PATH = Path("/run/jetson-web-jtop-clocks.conf")


def _run_cmd(cmd: list[str], timeout: float = 20.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def list_power_modes(conf_path: Path = Path("/etc/nvpmodel.conf")) -> list[dict[str, Any]]:
    """Parse available nvpmodel power modes from /etc/nvpmodel.conf."""
    try:
        text = conf_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    modes: list[dict[str, Any]] = []
    seen: set[int] = set()
    for match in re.finditer(r"<\s*POWER_MODEL\s+ID=(\d+)\s+NAME=([^\s>]+)\s*>", text):
        mode_id = int(match.group(1))
        if mode_id in seen:
            continue
        seen.add(mode_id)
        modes.append({"id": mode_id, "name": match.group(2)})
    return sorted(modes, key=lambda item: item["id"])


def _find_pwm_nodes(sys_root: Path = Path("/sys")) -> list[Path]:
    patterns = (
        "devices/platform/pwm-fan*/hwmon/hwmon*/pwm[0-9]",
        "bus/i2c/drivers/f75308/*/hwmon/hwmon*/pwm[0-9]",
    )
    nodes: list[Path] = []
    for pattern in patterns:
        for path in sorted(sys_root.glob(pattern)):
            if path.is_file():
                nodes.append(path)
    return nodes


def _find_fan_cooling_devices(sys_root: Path = Path("/sys")) -> list[Path]:
    devices: list[Path] = []
    for cdev in sorted((sys_root / "class" / "thermal").glob("cooling_device*")):
        try:
            ctype = (cdev / "type").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if "fan" in ctype and (cdev / "cur_state").is_file():
            devices.append(cdev / "cur_state")
    return devices


def _find_tj_policy(sys_root: Path = Path("/sys")) -> Path | None:
    for zone in sorted((sys_root / "class" / "thermal").glob("thermal_zone*")):
        try:
            ztype = (zone / "type").read_text(encoding="utf-8").strip().lower()
        except OSError:
            continue
        if ztype == "tj-thermal" and (zone / "policy").is_file():
            return zone / "policy"
    return None


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def write_stress_status(payload: dict[str, Any], path: Path = STRESS_STATUS_PATH) -> None:
    """Atomically update shared stress-test status for Web Jtop linkage."""
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        tmp.replace(path)
    except OSError:
        pass


def read_stress_status(path: Path = STRESS_STATUS_PATH) -> dict[str, Any]:
    """Read live dual-stress / GPU-stress status, clearing stale dead PIDs."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"active": False}
    if not isinstance(raw, dict):
        return {"active": False}
    if raw.get("active"):
        pid = int(raw.get("pid", 0) or 0)
        if pid and not _pid_alive(pid):
            return {"active": False}
        started = float(raw.get("started_at", 0) or 0)
        duration = max(1, int(raw.get("duration_s", 0) or 1))
        elapsed = max(0.0, time.time() - started) if started else 0.0
        raw["elapsed_s"] = round(elapsed, 1)
        raw["remaining_s"] = round(max(0.0, duration - elapsed), 1)
        raw["progress_pct"] = round(min(100.0, elapsed * 100.0 / duration), 1)
    return raw


@dataclass
class ControlResult:
    ok: bool
    message: str
    detail: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": self.ok, "message": self.message}
        if self.detail is not None:
            payload["detail"] = self.detail
        return payload


class JetsonController:
    """Safe, opt-in hardware control for nvpmodel, fan PWM, and jetson_clocks."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        sys_root: Path = Path("/sys"),
        nvpmodel_conf: Path = Path("/etc/nvpmodel.conf"),
        clocks_state_path: Path = CLOCKS_STATE_PATH,
        runner=_run_cmd,
    ):
        self.enabled = enabled
        self.sys_root = sys_root
        self.nvpmodel_conf = nvpmodel_conf
        self.clocks_state_path = clocks_state_path
        self._run = runner

    def is_root(self) -> bool:
        return os.geteuid() == 0

    def status(self) -> dict[str, Any]:
        fan_mode = self._detect_fan_mode()
        return {
            "enabled": self.enabled,
            "is_root": self.is_root(),
            "ready": self.enabled and self.is_root(),
            "power_modes": list_power_modes(self.nvpmodel_conf),
            "fan_mode": fan_mode,
            "clocks_locked": self._detect_clocks_locked(),
        }

    def _require_ready(self) -> ControlResult | None:
        if not self.enabled:
            return ControlResult(False, "控制功能未启用（需使用 --allow-control 启动）")
        if not self.is_root():
            return ControlResult(False, "硬件控制需要 root 权限（请使用 sudo 或 systemd 服务运行）")
        return None

    def _detect_fan_mode(self) -> str:
        rc, out, _ = self._run(["systemctl", "is-active", "nvfancontrol"], 5.0)
        if rc == 0 and out.strip() == "active":
            return "auto"
        nodes = _find_pwm_nodes(self.sys_root)
        if nodes:
            try:
                pwm = int(nodes[0].read_text(encoding="utf-8").strip())
                if pwm == 0:
                    return "silent"
                if pwm >= 250:
                    return "max"
            except (OSError, ValueError):
                pass
        return "manual"

    def _detect_clocks_locked(self) -> bool:
        if self.clocks_state_path.is_file():
            return True
        cpu0 = self.sys_root / "devices" / "system" / "cpu" / "cpu0" / "cpufreq"
        try:
            min_f = int((cpu0 / "scaling_min_freq").read_text(encoding="utf-8").strip())
            max_f = int((cpu0 / "scaling_max_freq").read_text(encoding="utf-8").strip())
            return min_f > 0 and min_f == max_f
        except (OSError, ValueError):
            return False

    def set_power_mode(self, mode_id: int) -> ControlResult:
        if err := self._require_ready():
            return err
        modes = list_power_modes(self.nvpmodel_conf)
        valid_ids = {item["id"]: item["name"] for item in modes}
        if valid_ids and mode_id not in valid_ids:
            return ControlResult(False, f"不支持的功耗模式 ID: {mode_id}")
        rc, out, err_txt = self._run(["nvpmodel", "-m", str(mode_id)], 20.0)
        if rc != 0:
            detail = err_txt or out or f"exit {rc}"
            return ControlResult(False, f"切换功耗模式失败: {detail}")
        name = valid_ids.get(mode_id, str(mode_id))
        note = "（部分模式切换后需重启生效）" if "reboot" in (out + err_txt).lower() else ""
        return ControlResult(True, f"已切换功耗模式为 {name} (ID {mode_id}){note}", {"id": mode_id, "name": name})

    def set_fan_mode(self, mode: str, pwm: int | None = None) -> ControlResult:
        if err := self._require_ready():
            return err
        mode = mode.strip().lower()
        if mode == "auto":
            tj_policy = _find_tj_policy(self.sys_root)
            if tj_policy is not None:
                try:
                    tj_policy.write_text("step_wise\n", encoding="utf-8")
                except OSError:
                    pass
            rc, out, err_txt = self._run(["systemctl", "start", "nvfancontrol"], 15.0)
            if rc != 0:
                return ControlResult(False, f"启动 nvfancontrol 失败: {err_txt or out}")
            return ControlResult(True, "已恢复风扇自动温控（nvfancontrol）", {"fan_mode": "auto"})
        if mode == "silent":
            target_pwm = 0
        elif mode == "max":
            target_pwm = 255
        elif mode == "manual":
            if pwm is None or not (0 <= int(pwm) <= 255):
                return ControlResult(False, "手动 PWM 必须在 0–255 之间")
            target_pwm = int(pwm)
        else:
            return ControlResult(False, f"未知风扇模式: {mode}")

        self._run(["systemctl", "stop", "nvfancontrol"], 15.0)
        tj_policy = _find_tj_policy(self.sys_root)
        if tj_policy is not None:
            try:
                tj_policy.write_text("user_space\n", encoding="utf-8")
            except OSError:
                pass
        nodes = _find_pwm_nodes(self.sys_root)
        if not nodes:
            return ControlResult(False, "未检测到 PWM 风扇控制节点")
        if target_pwm == 0:
            for cdev in _find_fan_cooling_devices(self.sys_root):
                try:
                    cdev.write_text("0\n", encoding="utf-8")
                except OSError:
                    pass
        written = 0
        for pwm_path in nodes:
            enable_path = pwm_path.with_name(f"{pwm_path.name}_enable")
            if enable_path.is_file():
                try:
                    enable_path.write_text("1\n", encoding="utf-8")
                except OSError:
                    pass
            try:
                pwm_path.write_text(f"{target_pwm}\n", encoding="utf-8")
                written += 1
            except OSError as exc:
                return ControlResult(False, f"写入风扇 PWM 失败: {exc}")
        if not written:
            return ControlResult(False, "未能写入风扇 PWM")
        labels = {"silent": "静音（PWM 0）", "max": "满速（PWM 255）", "manual": f"手动（PWM {target_pwm}）"}
        return ControlResult(True, f"风扇已设为{labels[mode]}", {"fan_mode": mode, "pwm": target_pwm})

    def set_clocks_locked(self, locked: bool) -> ControlResult:
        if err := self._require_ready():
            return err
        if locked:
            if not self.clocks_state_path.is_file():
                self.clocks_state_path.parent.mkdir(parents=True, exist_ok=True)
                rc, out, err_txt = self._run(["jetson_clocks", "--store", str(self.clocks_state_path)], 30.0)
                if rc != 0:
                    return ControlResult(False, f"保存时钟状态失败: {err_txt or out}")
            rc, out, err_txt = self._run(["jetson_clocks"], 30.0)
            if rc != 0:
                return ControlResult(False, f"锁频失败: {err_txt or out}")
            return ControlResult(True, "已锁定 CPU/GPU/EMC 最高频率（jetson_clocks）", {"clocks_locked": True})

        # Unlock: restore saved clocks state if available, otherwise reset dynamic scaling.
        if self.clocks_state_path.is_file():
            rc, out, err_txt = self._run(["jetson_clocks", "--restore", str(self.clocks_state_path)], 30.0)
            combined = out + "\n" + err_txt
            try:
                self.clocks_state_path.unlink(missing_ok=True)
            except OSError:
                pass
            if rc != 0 and ".jetsonclocks_gpu_rm.txt" not in combined:
                return ControlResult(False, f"恢复动态调频失败: {err_txt or out}")
        else:
            self._reset_dynamic_clocks()
        return ControlResult(True, "已恢复动态调频", {"clocks_locked": False})

    def _reset_dynamic_clocks(self) -> None:
        cpu_root = self.sys_root / "devices" / "system" / "cpu"
        for cpufreq in sorted(cpu_root.glob("cpu[0-9]*/cpufreq")):
            try:
                (cpufreq / "scaling_governor").write_text("schedutil\n", encoding="utf-8")
            except OSError:
                pass
            try:
                min_freq = (cpufreq / "cpuinfo_min_freq").read_text(encoding="utf-8").strip()
                if min_freq:
                    (cpufreq / "scaling_min_freq").write_text(f"{min_freq}\n", encoding="utf-8")
            except OSError:
                pass
        gpu_devfreq = self.sys_root / "class" / "devfreq" / "17000000.gpu"
        if (gpu_devfreq / "available_frequencies").is_file():
            try:
                freqs = [int(v) for v in (gpu_devfreq / "available_frequencies").read_text(encoding="utf-8").split() if v.isdigit()]
                if freqs:
                    (gpu_devfreq / "min_freq").write_text(f"{min(freqs)}\n", encoding="utf-8")
            except OSError:
                pass
        emc_min = self.sys_root / "class" / "devfreq" / "bwmgr" / "min_freq"
        if emc_min.is_file():
            try:
                emc_min.write_text("204000000\n", encoding="utf-8")
            except OSError:
                pass
