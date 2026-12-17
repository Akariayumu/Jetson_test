from __future__ import annotations

import csv
import io
import os
import platform
import re
import shutil
import socket
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .control import STRESS_STATUS_PATH, read_stress_status
from factory_test.dtb_manager import current_dtb_summary


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _read_int(path: Path) -> int | None:
    text = _read_text(path)
    if not text:
        return None
    try:
        return int(text.split()[0])
    except ValueError:
        return None


def _read_float(path: Path) -> float | None:
    text = _read_text(path)
    if not text:
        return None
    try:
        return float(text.split()[0])
    except ValueError:
        return None


def _capture(cmd: list[str], timeout: float = 3.0) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
        return proc.stdout.strip() if proc.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _parse_proc_stat(text: str) -> dict[str, tuple[int, int]]:
    """Return {cpu_name: (total_jiffies, idle_jiffies)} from /proc/stat text."""
    result: dict[str, tuple[int, int]] = {}
    for line in text.splitlines():
        if not line.startswith("cpu"):
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        name = parts[0]
        if name != "cpu" and not name[3:].isdigit():
            continue
        try:
            values = [int(v) for v in parts[1:]]
        except ValueError:
            continue
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        total = sum(values)
        result[name] = (total, idle)
    return result


def _parse_proc_meminfo(text: str) -> dict[str, int]:
    """Return selected /proc/meminfo fields in KiB."""
    values: dict[str, int] = {}
    for line in text.splitlines():
        if match := re.match(r"^(\w+):\s+(\d+)\s+kB", line):
            values[match.group(1)] = int(match.group(2))
    return values


def _parse_proc_net_dev(text: str) -> dict[str, tuple[int, int]]:
    """Return {iface: (rx_bytes, tx_bytes)} from /proc/net/dev text."""
    result: dict[str, tuple[int, int]] = {}
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        iface, data = line.split(":", 1)
        iface = iface.strip()
        if not iface or iface == "lo":
            continue
        fields = data.split()
        if len(fields) < 9:
            continue
        try:
            result[iface] = (int(fields[0]), int(fields[8]))
        except ValueError:
            continue
    return result


def list_lan_ipv4_addresses() -> list[str]:
    """Return non-loopback IPv4 addresses sorted with LAN interfaces first."""
    ips: list[str] = []
    output = _capture(["hostname", "-I"])
    for token in output.split():
        if ":" in token or token.startswith("127."):
            continue
        if token not in ips:
            ips.append(token)
    if not ips:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect(("192.0.2.1", 80))
                ip = sock.getsockname()[0]
                if ip and not ip.startswith("127."):
                    ips.append(ip)
        except OSError:
            pass
    # Prefer typical LAN subnets before docker/usb-gadget bridges.
    def _rank(ip: str) -> tuple[int, str]:
        if ip.startswith(("172.17.", "172.18.", "192.168.55.")):
            return (1, ip)
        return (0, ip)

    return sorted(ips, key=_rank)


class JetsonCollector:
    """Lightweight read-only telemetry collector for Jetson (JetPack 5/6/7.2+)."""

    def __init__(
        self,
        proc_root: Path = Path("/proc"),
        sys_root: Path = Path("/sys"),
        disk_path: str = "/",
        stress_status_path: Path = STRESS_STATUS_PATH,
    ):
        self.proc_root = proc_root
        self.sys_root = sys_root
        self.disk_path = disk_path
        self.stress_status_path = stress_status_path
        self._prev_cpu: dict[str, tuple[int, int]] = _parse_proc_stat(_read_text(self.proc_root / "stat"))
        self._prev_net: dict[str, tuple[int, int]] = _parse_proc_net_dev(_read_text(self.proc_root / "net" / "dev"))
        self._prev_net_ts: float = time.monotonic()
        self._prev_oc: dict[str, int] = self._read_oc_raw()
        self._power_mode_cache: str = ""
        self._power_mode_ts: float = 0.0
        self._static_info_cache: dict[str, Any] | None = None

    def static_info(self, refresh: bool = False) -> dict[str, Any]:
        if self._static_info_cache is not None and not refresh:
            return dict(self._static_info_cache)
        model = _read_text(self.proc_root / "device-tree" / "model").replace("\x00", "") or platform.machine()
        serial = _read_text(self.proc_root / "device-tree" / "serial-number").replace("\x00", "") or "N/A"
        release = _read_text(Path("/etc/nv_tegra_release"))
        l4t_match = re.search(r"#\s*(R\d+).*?REVISION:\s*([^,]+)", release, re.I | re.S)
        l4t_release = f"{l4t_match.group(1).strip()} {l4t_match.group(2).strip()}" if l4t_match else ""
        jetpack = _capture(["dpkg-query", "-W", "-f=${Version}", "nvidia-jetpack"])
        l4t = _capture(["dpkg-query", "-W", "-f=${Version}", "nvidia-l4t-core"]) or l4t_release
        tensorrt = ""
        for pkg in ("tensorrt", "libnvinfer11", "libnvinfer10", "libnvinfer8"):
            if ver := _capture(["dpkg-query", "-W", "-f=${Version}", pkg]):
                tensorrt = ver
                break
        nvcc = self._find_nvcc()
        nvcc_out = _capture([nvcc, "--version"]) if nvcc else ""
        cuda_match = re.search(r"release\s+([0-9.]+)", nvcc_out, re.I)
        cuda = cuda_match.group(1) if cuda_match else ""
        info = {
            "hostname": socket.gethostname(),
            "model": model,
            "serial": serial,
            "kernel": platform.release(),
            "arch": platform.machine(),
            "cpu_count": os.cpu_count() or 0,
            "jetpack": jetpack or "未检测到",
            "l4t": l4t or "未检测到",
            "cuda": cuda or "未检测到",
            "tensorrt": tensorrt or "未检测到",
            "power_mode": self._read_power_mode(force=True),
            "ips": list_lan_ipv4_addresses(),
            "dtb": current_dtb_summary(),
        }
        self._static_info_cache = info
        return dict(info)

    def sample(self) -> dict[str, Any]:
        now = time.time()
        mono = time.monotonic()
        cpu = self._read_cpu()
        gpu = self._read_gpu()
        emc = self._read_emc()
        memory = self._read_memory()
        disk = self._read_disk()
        temperatures = self._read_temperatures()
        power = self._read_power()
        fan = self._read_fan()
        oc = self._read_oc()
        network = self._read_network(mono)
        uptime_s, loadavg = self._read_uptime_and_load()
        power_mode = self._read_power_mode()
        return {
            "timestamp": round(now, 3),
            "iso_time": datetime.fromtimestamp(now, tz=timezone.utc).astimezone().strftime("%H:%M:%S"),
            "uptime_s": uptime_s,
            "loadavg": loadavg,
            "power_mode": power_mode,
            "cpu": cpu,
            "gpu": gpu,
            "emc": emc,
            "memory": memory,
            "disk": disk,
            "temperatures": temperatures,
            "power": power,
            "fan": fan,
            "oc": oc,
            "network": network,
            "stress": read_stress_status(self.stress_status_path),
        }

    @staticmethod
    def _find_nvcc() -> str | None:
        if found := shutil.which("nvcc"):
            return found
        for candidate in (
            Path("/usr/local/cuda/bin/nvcc"),
            Path("/usr/local/cuda-13/bin/nvcc"),
            Path("/usr/local/cuda-13.2/bin/nvcc"),
            Path("/usr/bin/nvcc"),
        ):
            if candidate.is_file():
                return str(candidate)
        try:
            for candidate in sorted(Path("/usr/local").glob("cuda-*/bin/nvcc"), reverse=True):
                if candidate.is_file():
                    return str(candidate)
        except OSError:
            pass
        return None

    def _read_power_mode(self, force: bool = False) -> str:
        now = time.monotonic()
        if not force and self._power_mode_cache and (now - self._power_mode_ts) < 5.0:
            return self._power_mode_cache
        output = _capture(["nvpmodel", "-q"])
        for line in output.splitlines():
            if "NV Power Mode:" in line:
                self._power_mode_cache = line.split("NV Power Mode:", 1)[1].strip()
                self._power_mode_ts = now
                return self._power_mode_cache
        self._power_mode_ts = now
        return self._power_mode_cache or "N/A"

    def _read_uptime_and_load(self) -> tuple[float, list[float]]:
        uptime_text = _read_text(self.proc_root / "uptime")
        uptime_s = 0.0
        if uptime_text:
            try:
                uptime_s = round(float(uptime_text.split()[0]), 1)
            except ValueError:
                pass
        load_text = _read_text(self.proc_root / "loadavg")
        loadavg: list[float] = []
        if load_text:
            parts = load_text.split()[:3]
            try:
                loadavg = [round(float(x), 2) for x in parts]
            except ValueError:
                loadavg = []
        return uptime_s, loadavg

    def _read_cpu(self) -> dict[str, Any]:
        current = _parse_proc_stat(_read_text(self.proc_root / "stat"))
        prev = self._prev_cpu
        self._prev_cpu = current

        def _pct(key: str) -> float:
            if key not in current or key not in prev:
                return 0.0
            dt = current[key][0] - prev[key][0]
            di = current[key][1] - prev[key][1]
            if dt <= 0:
                return 0.0
            return round(max(0.0, min(100.0, (dt - di) * 100.0 / dt)), 1)

        total_pct = _pct("cpu")
        core_keys = sorted(
            (key for key in current if key != "cpu"),
            key=lambda key: int(key[3:]),
        )
        cores: list[dict[str, Any]] = []
        cpu_base = self.sys_root / "devices" / "system" / "cpu"
        for key in core_keys:
            idx = int(key[3:])
            cpu_dir = cpu_base / key
            online_val = _read_int(cpu_dir / "online")
            online = True if online_val is None else bool(online_val)
            cur_khz = _read_int(cpu_dir / "cpufreq" / "scaling_cur_freq")
            max_khz = _read_int(cpu_dir / "cpufreq" / "scaling_max_freq")
            cores.append({
                "id": idx,
                "online": online,
                "util_pct": _pct(key) if online else 0.0,
                "freq_mhz": round(cur_khz / 1000.0, 1) if cur_khz is not None else None,
                "max_freq_mhz": round(max_khz / 1000.0, 1) if max_khz is not None else None,
            })
        return {"total_pct": total_pct, "cores": cores}

    def _read_gpu(self) -> dict[str, Any]:
        load_pct: float | None = None
        load_candidates = [
            self.sys_root / "devices" / "platform" / "17000000.gpu" / "load",
            self.sys_root / "devices" / "gpu.0" / "load",
            *sorted((self.sys_root / "devices" / "platform").glob("*.gpu/load")),
        ]
        for path in load_candidates:
            raw = _read_int(path)
            if raw is not None:
                load_pct = round(max(0.0, min(100.0, raw / 10.0)), 1)
                break

        freq_mhz: float | None = None
        max_freq_mhz: float | None = None
        devfreq_root = self.sys_root / "class" / "devfreq"
        gpu_dirs = [
            devfreq_root / "17000000.gpu",
            *sorted(devfreq_root.glob("*.gpu")),
            *sorted(devfreq_root.glob("*gv11b*")),
            *sorted(devfreq_root.glob("*ga10b*")),
        ]
        for directory in gpu_dirs:
            cur_hz = _read_int(directory / "cur_freq")
            if cur_hz is not None:
                max_hz = _read_int(directory / "max_freq")
                freq_mhz = round(cur_hz / 1_000_000.0, 1)
                max_freq_mhz = round(max_hz / 1_000_000.0, 1) if max_hz is not None else None
                break

        return {
            "load_pct": load_pct,
            "freq_mhz": freq_mhz,
            "max_freq_mhz": max_freq_mhz,
        }

    def _read_emc(self) -> dict[str, Any]:
        devfreq_root = self.sys_root / "class" / "devfreq"
        candidates = [
            devfreq_root / "bwmgr",
            *sorted(devfreq_root.glob("*emc*")),
        ]
        for directory in candidates:
            cur_hz = _read_int(directory / "cur_freq")
            if cur_hz is not None:
                max_hz = _read_int(directory / "max_freq")
                return {
                    "freq_mhz": round(cur_hz / 1_000_000.0, 1),
                    "max_freq_mhz": round(max_hz / 1_000_000.0, 1) if max_hz is not None else None,
                }
        return {"freq_mhz": None, "max_freq_mhz": None}

    def _read_memory(self) -> dict[str, Any]:
        info = _parse_proc_meminfo(_read_text(self.proc_root / "meminfo"))
        total_kb = info.get("MemTotal", 0)
        avail_kb = info.get("MemAvailable", info.get("MemFree", 0))
        used_kb = max(0, total_kb - avail_kb)
        swap_total_kb = info.get("SwapTotal", 0)
        swap_free_kb = info.get("SwapFree", 0)
        swap_used_kb = max(0, swap_total_kb - swap_free_kb)
        return {
            "used_mb": round(used_kb / 1024.0, 1),
            "total_mb": round(total_kb / 1024.0, 1),
            "used_pct": round(used_kb * 100.0 / total_kb, 1) if total_kb else 0.0,
            "swap_used_mb": round(swap_used_kb / 1024.0, 1),
            "swap_total_mb": round(swap_total_kb / 1024.0, 1),
        }

    def _read_disk(self) -> dict[str, Any]:
        try:
            usage = shutil.disk_usage(self.disk_path)
        except OSError:
            return {"used_gb": 0.0, "total_gb": 0.0, "used_pct": 0.0}
        gib = 1024.0 ** 3
        return {
            "used_gb": round(usage.used / gib, 1),
            "total_gb": round(usage.total / gib, 1),
            "used_pct": round(usage.used * 100.0 / usage.total, 1) if usage.total else 0.0,
        }

    def _read_temperatures(self) -> dict[str, float]:
        readings: dict[str, float] = {}
        thermal_root = self.sys_root / "class" / "thermal"
        for zone in sorted(thermal_root.glob("thermal_zone*")):
            zone_type = _read_text(zone / "type")
            raw = _read_float(zone / "temp")
            if not zone_type or raw is None:
                continue
            temp_c = round(raw / 1000.0 if abs(raw) > 200 else raw, 1)
            short = zone_type.lower().removesuffix("-thermal")
            key = short
            suffix = 2
            while key in readings:
                key = f"{short}_{suffix}"
                suffix += 1
            readings[key] = temp_c
        return readings

    def _read_power(self) -> dict[str, Any]:
        rails: dict[str, dict[str, float]] = {}
        hwmon_root = self.sys_root / "class" / "hwmon"
        for hwmon in sorted(hwmon_root.glob("hwmon*")):
            name = _read_text(hwmon / "name").lower()
            if "ina3221" not in name:
                continue
            for label_path in sorted(hwmon.glob("in*_label")):
                match = re.fullmatch(r"in(\d+)_label", label_path.name)
                if not match:
                    continue
                idx = match.group(1)
                label = _read_text(label_path)
                mv = _read_float(hwmon / f"in{idx}_input")
                ma = _read_float(hwmon / f"curr{idx}_input")
                if not label or mv is None or ma is None:
                    continue
                power_mw = round(mv * ma / 1000.0, 1)
                rails[label] = {
                    "power_mw": power_mw,
                    "power_w": round(power_mw / 1000.0, 2),
                    "voltage_v": round(mv / 1000.0, 2),
                    "current_ma": round(ma, 1),
                }
        total_w: float | None = None
        if "VDD_IN" in rails:
            total_w = rails["VDD_IN"]["power_w"]
        elif rails:
            total_w = round(sum(item["power_w"] for item in rails.values()), 2)
        return {"total_w": total_w, "rails": rails}

    def _read_fan(self) -> dict[str, Any]:
        pwm: int | None = None
        pwm_enable: int | None = None
        rpm: int | None = None
        hwmon_root = self.sys_root / "class" / "hwmon"
        for hwmon in sorted(hwmon_root.glob("hwmon*")):
            name = _read_text(hwmon / "name").lower()
            if name in {"pwmfan", "pwm_fan", "tegra_pwmfan"} and pwm is None:
                pwm = _read_int(hwmon / "pwm1")
                pwm_enable = _read_int(hwmon / "pwm1_enable")
            if name in {"pwm_tach", "tachometer"} and rpm is None:
                rpm = _read_int(hwmon / "rpm")
                if rpm is None:
                    rpm = _read_int(hwmon / "fan1_input")
            elif rpm is None and (hwmon / "fan1_input").is_file():
                rpm = _read_int(hwmon / "fan1_input")
        pwm_pct = round(max(0.0, min(100.0, pwm * 100.0 / 255.0)), 1) if pwm is not None else None
        return {
            "pwm": pwm,
            "pwm_pct": pwm_pct,
            "pwm_enable": pwm_enable,
            "rpm": rpm,
        }

    def _read_oc_raw(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        hwmon_root = self.sys_root / "class" / "hwmon"
        for hwmon in sorted(hwmon_root.glob("hwmon*")):
            if _read_text(hwmon / "name").lower() != "soctherm_oc":
                continue
            for path in sorted(hwmon.glob("oc*_event_cnt")):
                name = path.name.removesuffix("_event_cnt")
                value = _read_int(path)
                if value is not None:
                    counts[name] = value
        return counts

    def _read_oc(self) -> dict[str, dict[str, int]]:
        current = self._read_oc_raw()
        prev = self._prev_oc
        self._prev_oc = current
        result: dict[str, dict[str, int]] = {}
        for name, total in current.items():
            delta = max(0, total - prev.get(name, total))
            result[name] = {"total": total, "delta": delta}
        return result

    def _read_network(self, mono_now: float) -> list[dict[str, Any]]:
        current = _parse_proc_net_dev(_read_text(self.proc_root / "net" / "dev"))
        dt = max(0.05, mono_now - self._prev_net_ts)
        prev = self._prev_net
        self._prev_net = current
        self._prev_net_ts = mono_now

        interfaces: list[dict[str, Any]] = []
        net_root = self.sys_root / "class" / "net"
        for iface, (rx_bytes, tx_bytes) in sorted(current.items()):
            state = _read_text(net_root / iface / "operstate") or "unknown"
            if state != "up" and iface.startswith(("docker", "br-", "veth", "l4tbr", "usb", "can")):
                continue
            prev_rx, prev_tx = prev.get(iface, (rx_bytes, tx_bytes))
            rx_mbps = round(max(0, rx_bytes - prev_rx) * 8.0 / dt / 1_000_000.0, 2)
            tx_mbps = round(max(0, tx_bytes - prev_tx) * 8.0 / dt / 1_000_000.0, 2)
            speed_mbps = _read_int(net_root / iface / "speed")
            if speed_mbps is not None and speed_mbps < 0:
                speed_mbps = None
            interfaces.append({
                "name": iface,
                "state": state,
                "speed_mbps": speed_mbps,
                "rx_mbps": rx_mbps,
                "tx_mbps": tx_mbps,
            })
        return interfaces


def format_history_csv(samples: list[dict[str, Any]]) -> str:
    """Serialize collected telemetry samples into a flat CSV report."""
    fields = [
        "iso_time",
        "timestamp",
        "cpu_total_pct",
        "gpu_load_pct",
        "gpu_freq_mhz",
        "emc_freq_mhz",
        "ram_used_mb",
        "ram_total_mb",
        "temp_tj_c",
        "temp_cpu_c",
        "temp_gpu_c",
        "power_total_w",
        "power_vdd_cpu_gpu_cv_w",
        "power_vdd_soc_w",
        "fan_pwm_pct",
        "fan_rpm",
        "oc2_delta",
        "oc3_delta",
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields)
    writer.writeheader()
    for item in samples:
        temps = item.get("temperatures", {})
        power = item.get("power", {})
        rails = power.get("rails", {})
        fan = item.get("fan", {})
        oc = item.get("oc", {})
        writer.writerow({
            "iso_time": item.get("iso_time", ""),
            "timestamp": item.get("timestamp", ""),
            "cpu_total_pct": item.get("cpu", {}).get("total_pct", ""),
            "gpu_load_pct": item.get("gpu", {}).get("load_pct", ""),
            "gpu_freq_mhz": item.get("gpu", {}).get("freq_mhz", ""),
            "emc_freq_mhz": item.get("emc", {}).get("freq_mhz", ""),
            "ram_used_mb": item.get("memory", {}).get("used_mb", ""),
            "ram_total_mb": item.get("memory", {}).get("total_mb", ""),
            "temp_tj_c": temps.get("tj", ""),
            "temp_cpu_c": temps.get("cpu", ""),
            "temp_gpu_c": temps.get("gpu", ""),
            "power_total_w": power.get("total_w", ""),
            "power_vdd_cpu_gpu_cv_w": rails.get("VDD_CPU_GPU_CV", {}).get("power_w", ""),
            "power_vdd_soc_w": rails.get("VDD_SOC", {}).get("power_w", ""),
            "fan_pwm_pct": fan.get("pwm_pct", ""),
            "fan_rpm": fan.get("rpm", ""),
            "oc2_delta": oc.get("oc2", {}).get("delta", ""),
            "oc3_delta": oc.get("oc3", {}).get("delta", ""),
        })
    return buf.getvalue()


@dataclass
class TelemetryHub:
    """Single background sampler shared across all HTTP/SSE clients."""

    collector: JetsonCollector
    interval_s: float = 1.0
    history_size: int = 300
    _history: deque[dict[str, Any]] = field(init=False, repr=False)
    _cond: threading.Condition = field(default_factory=threading.Condition, init=False, repr=False)
    _stop_event: threading.Event = field(default_factory=threading.Event, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _seq: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        self.interval_s = max(0.25, float(self.interval_s))
        self.history_size = max(10, int(self.history_size))
        self._history = deque(maxlen=self.history_size)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        # Prime an immediate sample so the first client gets data right away.
        self._record_sample()
        self._thread = threading.Thread(target=self._loop, name="web-jtop-sampler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout=3.0)
            self._thread = None

    def latest(self) -> dict[str, Any]:
        return self.latest_with_seq()[1]

    def latest_with_seq(self) -> tuple[int, dict[str, Any]]:
        with self._cond:
            if self._history:
                return self._seq, self._history[-1]
        sample = self._record_sample()
        with self._cond:
            return self._seq, sample

    def history(self, limit: int | None = None) -> list[dict[str, Any]]:
        with self._cond:
            items = list(self._history)
        if limit is not None and limit > 0:
            return items[-limit:]
        return items

    def wait_next(self, last_seq: int, timeout: float = 15.0) -> tuple[int, dict[str, Any] | None]:
        with self._cond:
            if self._seq == last_seq and not self._stop_event.is_set():
                self._cond.wait(timeout=timeout)
            if self._stop_event.is_set():
                return self._seq, None
            if self._seq != last_seq and self._history:
                return self._seq, self._history[-1]
            return self._seq, None

    def _record_sample(self) -> dict[str, Any]:
        sample = self.collector.sample()
        with self._cond:
            self._history.append(sample)
            self._seq += 1
            self._cond.notify_all()
        return sample

    def _loop(self) -> None:
        while not self._stop_event.wait(self.interval_s):
            self._record_sample()
