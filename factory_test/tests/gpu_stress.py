from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from statistics import mean
from typing import Any

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from factory_test.utils.dla_model import detect_dla_cores
from factory_test.utils.tegrastats import (
    TegrastatsMonitor,
    format_temperature_chart,
    save_samples_csv,
    summarize_samples,
)
from factory_test.web_jtop.collector import list_lan_ipv4_addresses
from factory_test.web_jtop.control import write_stress_status
from factory_test.web_jtop.server import DEFAULT_PORT as WEB_JTOP_DEFAULT_PORT, WebJtopServer, is_port_listening
from .base import BaseTest


MAX_ALLOWED_CURR_MAX_MA = 2400
MAX_ALLOWED_CURR_CRIT_MA = 2800
_TRT_QPS_RE = re.compile(r"Throughput:\s+([0-9.]+)\s+qps", re.I)


def _kill_process_group(proc: subprocess.Popen | None, wait_timeout: float = 4.0) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            pass
        try:
            proc.wait(timeout=wait_timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                pass
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                pass


def _find_hwmon_by_name(name: str, sys_root: Path = Path("/sys")) -> Path | None:
    for hwmon in sorted((sys_root / "class" / "hwmon").glob("hwmon*")):
        try:
            if (hwmon / "name").read_text(encoding="utf-8").strip().lower() == name.lower():
                return hwmon
        except OSError:
            continue
    return None


def _read_oc_counters(sys_root: Path = Path("/sys")) -> dict[str, int]:
    hwmon = _find_hwmon_by_name("soctherm_oc", sys_root)
    if hwmon is None:
        return {}
    counts: dict[str, int] = {}
    for path in sorted(hwmon.glob("oc*_event_cnt")):
        try:
            counts[path.name.removesuffix("_event_cnt")] = int(path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
    return counts


def _read_tj_temp_c(monitor: TegrastatsMonitor, sys_root: Path = Path("/sys")) -> float | None:
    if monitor.samples:
        temps = monitor.samples[-1].get("temperatures", {})
        for key in ("tj", "cpu", "gpu"):
            if key in temps:
                return float(temps[key])
    for zone in sorted((sys_root / "class" / "thermal").glob("thermal_zone*")):
        try:
            ztype = (zone / "type").read_text(encoding="utf-8").strip().lower()
            if ztype == "tj-thermal":
                raw = float((zone / "temp").read_text(encoding="utf-8").strip())
                return raw / 1000.0 if abs(raw) > 200 else raw
        except (OSError, ValueError):
            continue
    return None


class PeakCurrentGuard:
    """Safely unlocks INA3221 peak current limits with guaranteed restoration."""

    def __init__(
        self,
        *,
        target_max_ma: int = 2120,
        target_crit_ma: int = 2520,
        sys_root: Path = Path("/sys"),
    ):
        self.target_max_ma = int(target_max_ma)
        self.target_crit_ma = int(target_crit_ma)
        self.sys_root = sys_root
        self._hwmon: Path | None = None
        self.orig_max_ma: int | None = None
        self.orig_crit_ma: int | None = None
        self.applied_max_ma: int | None = None
        self.applied_crit_ma: int | None = None
        self.restored_max_ma: int | None = None
        self.restored_crit_ma: int | None = None
        self._active = False
        self._lock = threading.Lock()

    def apply(self) -> tuple[bool, str]:
        with self._lock:
            if self.target_max_ma <= 0 or self.target_crit_ma <= 0:
                return False, "peak current targets must be positive"
            if self.target_max_ma > MAX_ALLOWED_CURR_MAX_MA or self.target_crit_ma > MAX_ALLOWED_CURR_CRIT_MA:
                return (
                    False,
                    f"requested peak current ({self.target_max_ma}/{self.target_crit_ma} mA) exceeds safety ceiling "
                    f"({MAX_ALLOWED_CURR_MAX_MA}/{MAX_ALLOWED_CURR_CRIT_MA} mA)",
                )
            if self.target_crit_ma < self.target_max_ma:
                return False, "peak_curr_crit_ma must be >= peak_curr_max_ma"
            hwmon = _find_hwmon_by_name("ina3221", self.sys_root)
            if hwmon is None or not (hwmon / "curr1_max").is_file() or not (hwmon / "curr1_crit").is_file():
                return False, "ina3221 curr1_max/curr1_crit sysfs nodes not found on this board"
            try:
                self.orig_max_ma = int((hwmon / "curr1_max").read_text(encoding="utf-8").strip())
                self.orig_crit_ma = int((hwmon / "curr1_crit").read_text(encoding="utf-8").strip())
                (hwmon / "curr1_max").write_text(f"{self.target_max_ma}\n", encoding="utf-8")
                (hwmon / "curr1_crit").write_text(f"{self.target_crit_ma}\n", encoding="utf-8")
                self.applied_max_ma = int((hwmon / "curr1_max").read_text(encoding="utf-8").strip())
                self.applied_crit_ma = int((hwmon / "curr1_crit").read_text(encoding="utf-8").strip())
            except (OSError, ValueError) as exc:
                self._hwmon = hwmon
                self._active = True
                self.restore()
                return False, f"failed to update ina3221 current limits: {exc}"
            self._hwmon = hwmon
            self._active = True
            return (
                True,
                f"已解锁峰值电流: curr1_max {self.orig_max_ma}->{self.applied_max_ma} mA, "
                f"curr1_crit {self.orig_crit_ma}->{self.applied_crit_ma} mA",
            )

    def restore(self) -> str:
        with self._lock:
            if not self._active or self._hwmon is None:
                return ""
            self._active = False
            warning = ""
            try:
                if self.orig_max_ma is not None:
                    (self._hwmon / "curr1_max").write_text(f"{self.orig_max_ma}\n", encoding="utf-8")
                    self.restored_max_ma = int((self._hwmon / "curr1_max").read_text(encoding="utf-8").strip())
                if self.orig_crit_ma is not None:
                    (self._hwmon / "curr1_crit").write_text(f"{self.orig_crit_ma}\n", encoding="utf-8")
                    self.restored_crit_ma = int((self._hwmon / "curr1_crit").read_text(encoding="utf-8").strip())
            except (OSError, ValueError) as exc:
                warning = f"failed to restore ina3221 current limits: {exc}"
            return warning


class _DlaStressWorker:
    """Runs continuous trtexec bursts on one NVDLA core and records throughput FPS."""

    def __init__(
        self,
        core: int,
        trtexec: Path,
        engine: Path,
        batch_size: int = 8,
        burst_seconds: int = 20,
        pin_cpu: str | None = "0",
    ):
        self.core = core
        self.trtexec = trtexec
        self.engine = engine
        self.batch_size = max(1, int(batch_size))
        self.burst_seconds = max(3, int(burst_seconds))
        self.pin_cpu = pin_cpu
        self._stop = threading.Event()
        self._proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.fps_samples: list[float] = []
        self.errors: list[str] = []
        self.raw_logs: list[str] = []

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"dla{self.core}-stress", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        base_cmd = [
            str(self.trtexec),
            f"--loadEngine={self.engine}",
            f"--useDLACore={self.core}",
            "--allowGPUFallback",
            "--noDataTransfers",
            f"--duration={self.burst_seconds}",
            "--warmUp=100",
        ]
        cmd = (["taskset", "-c", self.pin_cpu, *base_cmd] if self.pin_cpu and shutil.which("taskset") else base_cmd)
        while not self._stop.is_set():
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    start_new_session=True,
                )
                self._proc = proc
                out, _ = proc.communicate()
                self._proc = None
                if out:
                    with self._lock:
                        self.raw_logs.append(out)
                    matches = _TRT_QPS_RE.findall(out)
                    if matches:
                        fps = round(float(matches[-1]) * self.batch_size, 2)
                        with self._lock:
                            self.fps_samples.append(fps)
                if self._stop.is_set():
                    break
                if proc.returncode != 0:
                    with self._lock:
                        self.errors.append(f"DLA{self.core} trtexec exited {proc.returncode}")
                    time.sleep(1.0)
            except OSError as exc:
                if not self._stop.is_set():
                    with self._lock:
                        self.errors.append(f"DLA{self.core} failed to launch: {exc}")
                break

    def stop(self) -> None:
        self._stop.set()
        _kill_process_group(self._proc, wait_timeout=3.0)
        self._proc = None
        if self._thread is not None:
            self._thread.join(timeout=4.0)
            self._thread = None


class GpuStressTest(BaseTest):
    name = "gpu_stress"

    def run(self, ctx: TestContext) -> TestResult:
        duration = int(self.config.get("duration", 600))
        if duration <= 0:
            return TestResult(self.name, Status.ERROR, message="duration must be positive", failure_code="GPU-001")
        backend = str(self.config.get("backend", "gpu_burn")).strip().lower()
        executable = self._resolve_executable(backend)
        if not executable:
            hint = "build built-in gpu_gemm_burn" if backend == "gpu_gemm" else "build wilicc/gpu-burn"
            return TestResult(self.name, Status.ERROR, message=f"{backend} executable not found; {hint} first", failure_code="GPU-001")

        dla_engines = self._resolve_dla_engines() if backend == "gpu_gemm" else []
        dla_active = len(dla_engines) > 0
        cpu_stress = bool(self.config.get("cpu_stress", False))
        unlock_peak = bool(self.config.get("unlock_peak_current", False))
        cooldown_s = max(0, int(self.config.get("cooldown_seconds", 15 if backend == "gpu_gemm" else 0)))
        max_gpu_temp = float(self.config.get("max_gpu_temperature_c", 85))
        max_cpu_temp = float(self.config.get("max_cpu_temperature_c", 90))
        emergency_tj = float(self.config.get("emergency_stop_temp_c", 88.0 if unlock_peak else 92.0))
        if unlock_peak:
            emergency_tj = min(emergency_tj, 88.0)

        workload_label = self._workload_label(cpu_stress=cpu_stress, dla_count=len(dla_engines))
        print(
            f"[烤机配置] 负载模式: {workload_label} | 后端: {backend} | 时长: {duration}s"
            + (f" + 降温观察 {cooldown_s}s" if cooldown_s else "")
            + (f" | 峰值电流解锁: 开启 (TJ急停={emergency_tj:.0f}°C)" if unlock_peak else f" | TJ急停={emergency_tj:.0f}°C")
        )

        restore_path = ctx.output_dir / "jetson_clocks_before.conf"
        setup_error = self._configure_power_mode(restore_path)
        if setup_error:
            return TestResult(self.name, Status.ERROR, message=setup_error, failure_code="GPU-001")

        peak_guard: PeakCurrentGuard | None = None
        if unlock_peak:
            peak_guard = PeakCurrentGuard(
                target_max_ma=int(self.config.get("peak_curr_max_ma", 2120)),
                target_crit_ma=int(self.config.get("peak_curr_crit_ma", 2520)),
            )
            ok_peak, msg_peak = peak_guard.apply()
            if not ok_peak:
                self._restore_power_mode(restore_path)
                return TestResult(self.name, Status.ERROR, message=msg_peak, failure_code="GPU-001")
            print(f"[峰值电流] {msg_peak}")

        stats_path = ctx.output_dir / "tegrastats_gpu_stress.log"
        curve_path = ctx.output_dir / "temperature_curve.csv"
        burn_path = ctx.raw_dir / ("gpu_gemm_burn.txt" if backend == "gpu_gemm" else "gpu_burn.txt")
        cpu_path = ctx.raw_dir / "stress_cpu.txt"
        dla_path = ctx.raw_dir / "dla_stress.txt"
        interval_ms = int(self.config.get("sample_interval_ms", 1000))
        monitor = TegrastatsMonitor(
            stats_path,
            interval_ms,
            live_display=bool(self.config.get("live_display", False)),
        )

        cpu_process: subprocess.Popen[str] | None = None
        cpu_stream = None
        dla_workers: list[_DlaStressWorker] = []
        ephemeral_jtop: WebJtopServer | None = None
        strict_duration = bool(self.config.get("strict_duration", True))
        startup_grace = int(self.config.get("startup_grace", 10))
        oc_before = _read_oc_counters()
        emergency_reason = ""
        cooldown_start_tj: float | None = None
        cooldown_end_tj: float | None = None
        burn_output = ""
        burn_returncode = 0
        burn_timed_out = False
        burn_duration = 0.0

        # Ensure peak current limits are restored even on SIGINT/SIGTERM.
        prev_sigint = signal.getsignal(signal.SIGINT)
        prev_sigterm = signal.getsignal(signal.SIGTERM)

        def _emergency_signal(signum, frame):  # noqa: ARG001
            if peak_guard is not None:
                peak_guard.restore()
            raise KeyboardInterrupt

        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, _emergency_signal)
            signal.signal(signal.SIGTERM, _emergency_signal)

        stress_meta = {
            "active": True,
            "stage": "stress",
            "mode": "dual_dla_stress" if dla_active else ("dual_stress" if cpu_stress else "gpu_stress"),
            "workload": workload_label,
            "cpu_stress": cpu_stress,
            "dla_cores": len(dla_engines),
            "unlock_peak_current": unlock_peak,
            "pid": os.getpid(),
            "started_at": time.time(),
            "duration_s": duration,
            "max_gpu_temp_c": max_gpu_temp,
            "max_cpu_temp_c": max_cpu_temp,
        }
        write_stress_status(stress_meta)
        ephemeral_jtop = self._start_web_jtop_linkage()

        try:
            monitor.start()
            if cpu_stress:
                cpu_stream = cpu_path.open("w", encoding="utf-8")
                cpu_cmd = self._build_cpu_stress_command(backend, duration)
                cpu_process = subprocess.Popen(
                    cpu_cmd,
                    stdout=cpu_stream,
                    stderr=subprocess.STDOUT,
                    text=True,
                    start_new_session=True,
                )
            if dla_active:
                trtexec = self._find_trtexec()
                assert trtexec is not None
                batch_size = int(self.config.get("dla_batch_size", 8))
                burst_s = min(duration, int(self.config.get("dla_burst_seconds", 20)))
                for core, engine_path in dla_engines:
                    worker = _DlaStressWorker(
                        core=core,
                        trtexec=trtexec,
                        engine=engine_path,
                        batch_size=batch_size,
                        burst_seconds=burst_s,
                        pin_cpu="0" if (os.cpu_count() or 1) >= 2 else None,
                    )
                    worker.start()
                    dla_workers.append(worker)
        except FileNotFoundError:
            monitor.stop()
            for worker in dla_workers:
                worker.stop()
            _kill_process_group(cpu_process)
            if cpu_stream is not None:
                cpu_stream.close()
            write_stress_status({"active": False, "ended_at": time.time()})
            if ephemeral_jtop is not None:
                ephemeral_jtop.stop()
            if peak_guard is not None:
                peak_guard.restore()
            if threading.current_thread() is threading.main_thread():
                signal.signal(signal.SIGINT, prev_sigint)
                signal.signal(signal.SIGTERM, prev_sigterm)
            self._restore_power_mode(restore_path)
            return TestResult(self.name, Status.ERROR, message="tegrastats is not installed", failure_code="GPU-001")

        peak_restore_warning = ""
        restore_warning = ""
        try:
            if backend == "gpu_gemm":
                burn_returncode, burn_output, burn_duration, burn_timed_out, emergency_reason = self._run_gpu_gemm_watched(
                    executable=executable,
                    duration=duration,
                    startup_grace=startup_grace,
                    monitor=monitor,
                    emergency_tj=emergency_tj,
                )
            else:
                burn = self.commands.run(
                    [str(executable), str(duration)],
                    timeout=(
                        duration + startup_grace
                        if strict_duration
                        else duration + int(self.config.get("timeout_grace", 120))
                    ),
                    cwd=executable.parent,
                    terminate_process_group=strict_duration,
                )
                burn_returncode = burn.returncode
                burn_output = burn.stdout + burn.stderr
                burn_duration = burn.duration
                burn_timed_out = burn.timed_out
        finally:
            # Stop all load generators immediately.
            for worker in dla_workers:
                worker.stop()
            _kill_process_group(cpu_process, wait_timeout=5.0)
            if cpu_stream is not None:
                cpu_stream.close()
            if peak_guard is not None:
                peak_restore_warning = peak_guard.restore()

            # Optional cooldown observation while fan & tegrastats are still active.
            if cooldown_s > 0 and not emergency_reason:
                cooldown_start_tj = _read_tj_temp_c(monitor)
                write_stress_status({**stress_meta, "stage": "cooldown", "cooldown_s": cooldown_s})
                print(f"\n[降温观察] 负载已停止，保持散热观察 {cooldown_s}s 温度回落...")
                for _ in range(cooldown_s):
                    time.sleep(1.0)
                cooldown_end_tj = _read_tj_temp_c(monitor)

            monitor.stop()
            write_stress_status({"active": False, "ended_at": time.time()})
            if ephemeral_jtop is not None:
                ephemeral_jtop.stop()
            restore_warning = self._restore_power_mode(restore_path)
            if threading.current_thread() is threading.main_thread():
                signal.signal(signal.SIGINT, prev_sigint)
                signal.signal(signal.SIGTERM, prev_sigterm)

        oc_after = _read_oc_counters()
        burn_path.write_text(burn_output, encoding="utf-8")
        if dla_workers:
            dla_log = "\n".join(
                f"=== DLA{w.core} ===\n" + "\n".join(w.raw_logs)
                for w in dla_workers
            )
            dla_path.write_text(dla_log, encoding="utf-8")
        save_samples_csv(monitor.samples, curve_path, interval_ms)

        metrics = _stress_metrics(
            monitor.samples,
            duration,
            interval_ms,
            float(self.config.get("load_start_gpu_utilization", 50)),
        )
        if backend == "gpu_gemm":
            metrics.update(_gemm_metrics(burn_output))
            native_completed = _gemm_completed(burn_output)
        else:
            metrics.update(_burn_metrics(burn_output))
            native_completed = _burn_completed(burn_output)

        metrics["stress.backend"] = backend
        metrics["stress.workload"] = workload_label
        metrics["stress.dla_cores"] = len(dla_engines)
        metrics["gpu.duration_requested_s"] = duration
        metrics["gpu.duration_actual_s"] = round(burn_duration, 3)

        # Record hardware OC event deltas.
        for oc_key, after_val in oc_after.items():
            metrics[f"power.{oc_key}_events"] = max(0, after_val - oc_before.get(oc_key, after_val))

        # Record peak current unlock metadata.
        metrics["power.peak_current_unlocked"] = unlock_peak
        if peak_guard is not None:
            metrics["power.curr1_orig_max_ma"] = peak_guard.orig_max_ma or 0
            metrics["power.curr1_orig_crit_ma"] = peak_guard.orig_crit_ma or 0
            metrics["power.curr1_applied_max_ma"] = peak_guard.applied_max_ma or 0
            metrics["power.curr1_applied_crit_ma"] = peak_guard.applied_crit_ma or 0
            metrics["power.curr1_restored_max_ma"] = peak_guard.restored_max_ma or 0
            metrics["power.curr1_restored_crit_ma"] = peak_guard.restored_crit_ma or 0

        # Record cooldown recovery.
        if cooldown_start_tj is not None and cooldown_end_tj is not None:
            metrics["cooldown.seconds"] = cooldown_s
            metrics["cooldown.tj_start_c"] = round(cooldown_start_tj, 2)
            metrics["cooldown.tj_end_c"] = round(cooldown_end_tj, 2)
            metrics["cooldown.tj_drop_c"] = round(cooldown_start_tj - cooldown_end_tj, 2)

        # Record DLA throughput.
        dla_errors: list[str] = []
        if dla_workers:
            total_dla_avg = 0.0
            for worker in dla_workers:
                dla_errors.extend(worker.errors)
                if worker.fps_samples:
                    avg_fps = round(mean(worker.fps_samples), 2)
                    metrics[f"dla.core{worker.core}.fps.avg"] = avg_fps
                    metrics[f"dla.core{worker.core}.fps.min"] = round(min(worker.fps_samples), 2)
                    metrics[f"dla.core{worker.core}.fps.max"] = round(max(worker.fps_samples), 2)
                    total_dla_avg += avg_fps
                else:
                    metrics[f"dla.core{worker.core}.fps.avg"] = 0.0
            metrics["dla.total_fps.avg"] = round(total_dla_avg, 2)

        errors = _burn_errors(burn_output) + dla_errors
        deadline_completed = strict_duration and burn_timed_out and not errors and bool(
            metrics.get("gpu.throughput_gflops.avg") or metrics.get("gpu.throughput_tflops.avg")
        )
        completed = native_completed or deadline_completed
        metrics["gpu.burn_completed"] = completed
        metrics["gpu.terminated_at_deadline"] = deadline_completed
        metrics["gpu.burn_error_count"] = len(errors)

        failures: list[str] = []
        warnings: list[str] = []
        if emergency_reason:
            failures.append(emergency_reason)
        if deadline_completed:
            pass
        elif burn_timed_out and completed and not errors:
            warnings.append(f"{backend} completed computation but cleanup timed out after {burn_duration:.1f}s")
        elif burn_returncode != 0 and not emergency_reason:
            failures.append(f"{backend} exited {burn_returncode}")
        if errors:
            failures.append(f"stress engine reported {len(errors)} error(s)")
        if peak_restore_warning:
            failures.append(peak_restore_warning)
        if restore_warning:
            warnings.append(restore_warning)
        if cpu_process is not None and cpu_process.returncode not in {0, -signal.SIGTERM, 143}:
            # When terminated cleanly at end of stress window, SIGTERM is expected.
            if backend != "gpu_gemm" or cpu_process.returncode not in {None, 0, -signal.SIGTERM, 143}:
                failures.append(f"stress-ng exited {cpu_process.returncode}")
        if not monitor.samples:
            failures.append("tegrastats produced no samples")
        expected_samples = duration * 1000 / int(self.config.get("sample_interval_ms", 1000))
        minimum_samples = expected_samples * float(self.config.get("min_sample_ratio", 0.8))
        if monitor.samples and len(monitor.samples) < minimum_samples and not emergency_reason:
            failures.append(f"tegrastats samples {len(monitor.samples)} below expected minimum {minimum_samples:.0f}")
        minimum_gpu = float(self.config.get("min_gpu_utilization_avg", 80))
        average_gpu = float(metrics.get("gpu.utilization.avg", 0))
        if average_gpu < minimum_gpu:
            failures.append(f"average GPU utilization {average_gpu:.1f}% below {minimum_gpu:.1f}%")
        if cpu_stress:
            default_cpu_min = 75 if backend == "gpu_gemm" else 80
            minimum_cpu = float(self.config.get("min_cpu_utilization_avg", default_cpu_min))
            average_cpu = float(metrics.get("cpu.utilization.avg", 0))
            if average_cpu < minimum_cpu:
                failures.append(f"average CPU utilization {average_cpu:.1f}% below {minimum_cpu:.1f}%")
        if dla_workers and not emergency_reason:
            for worker in dla_workers:
                if metrics.get(f"dla.core{worker.core}.fps.avg", 0.0) <= 0.0:
                    failures.append(f"DLA{worker.core} produced no throughput samples")
        observed_temp = float(metrics.get("temperature.gpu.max_c", 0))
        if observed_temp > max_gpu_temp:
            failures.append(f"GPU temperature {observed_temp:.1f}C exceeds {max_gpu_temp:.1f}C")
        observed_cpu_temp = float(metrics.get("temperature.cpu.max_c", 0))
        if observed_cpu_temp > max_cpu_temp:
            failures.append(f"CPU temperature {observed_cpu_temp:.1f}C exceeds {max_cpu_temp:.1f}C")
        max_power = self.config.get("max_input_power_mw")
        observed_power = float(metrics.get("power.vdd_in.max_mw", 0))
        if max_power is not None and observed_power > float(max_power):
            failures.append(f"input power {observed_power:.0f}mW exceeds {float(max_power):.0f}mW")

        self._print_summary(metrics, peak_guard)
        if monitor.samples and self.config.get("show_temperature_chart", True):
            chart = format_temperature_chart(
                monitor.samples,
                {"gpu": max_gpu_temp, "cpu": max_cpu_temp},
                width=int(self.config.get("temperature_chart_width", 48)),
            )
            if chart:
                print("\n" + chart)

        attachments = [str(burn_path), str(stats_path), str(curve_path)]
        if cpu_process is not None:
            attachments.append(str(cpu_path))
        if dla_workers:
            attachments.append(str(dla_path))
        status = Status.FAIL if failures else (Status.WARN if warnings else Status.PASS)
        messages = failures + warnings
        failure_code = "GPU-003" if emergency_reason else ("GPU-002" if failures else None)
        return TestResult(
            self.name,
            status,
            metrics=metrics,
            message="; ".join(messages) if messages else f"{workload_label} completed for {duration}s",
            errors=errors + failures + warnings,
            attachments=attachments,
            failure_code=failure_code,
        )

    def _run_gpu_gemm_watched(
        self,
        *,
        executable: Path,
        duration: int,
        startup_grace: int,
        monitor: TegrastatsMonitor,
        emergency_tj: float,
    ) -> tuple[int, str, float, bool, str]:
        matrix_n = int(self.config.get("gemm_matrix_n", 4096))
        base_cmd = [str(executable), str(duration), str(matrix_n)]
        pin_cpu0 = (os.cpu_count() or 1) >= 2 and shutil.which("taskset") is not None
        cmd = ["taskset", "-c", "0", *base_cmd] if pin_cpu0 else base_cmd

        started = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=executable.parent,
            start_new_session=True,
        )
        chunks: list[str] = []

        def _drain() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                chunks.append(line)

        reader = threading.Thread(target=_drain, daemon=True)
        reader.start()

        hot_streak = 0
        emergency_reason = ""
        timed_out = False
        deadline = started + duration + max(10, startup_grace)
        try:
            while proc.poll() is None:
                now = time.monotonic()
                tj = _read_tj_temp_c(monitor)
                if tj is not None and tj >= emergency_tj:
                    hot_streak += 1
                    if hot_streak >= 2:
                        emergency_reason = f"emergency thermal stop: TJ {tj:.1f}C >= {emergency_tj:.1f}C for 2s"
                        print(f"\n[安全急停] {emergency_reason}")
                        _kill_process_group(proc, wait_timeout=3.0)
                        break
                else:
                    hot_streak = 0
                if now >= deadline:
                    timed_out = True
                    _kill_process_group(proc, wait_timeout=3.0)
                    break
                time.sleep(1.0)
        finally:
            if proc.poll() is None:
                _kill_process_group(proc, wait_timeout=3.0)
            reader.join(timeout=3.0)

        elapsed = time.monotonic() - started
        return proc.returncode or 0, "".join(chunks), elapsed, timed_out, emergency_reason

    def _build_cpu_stress_command(self, backend: str, duration: int) -> list[str]:
        if backend == "gpu_gemm":
            total_cpus = os.cpu_count() or 1
            configured = int(self.config.get("cpu_workers", 0))
            method = str(self.config.get("cpu_method", "matrixprod"))
            reserve_cpu0 = bool(self.config.get("reserve_cpu0", True)) and total_cpus >= 2
            workers = configured if configured > 0 else (total_cpus - 1 if reserve_cpu0 else total_cpus)
            cmd = [
                "stress-ng", "--cpu", str(workers),
                "--cpu-method", method,
                "--timeout", f"{duration + 10}s",
                "--metrics-brief",
            ]
            if reserve_cpu0 and shutil.which("taskset"):
                return ["taskset", "-c", f"1-{total_cpus - 1}", *cmd]
            return cmd
        return [
            "stress-ng", "--cpu", str(int(self.config.get("cpu_workers", 0))),
            "--timeout", f"{duration}s", "--metrics-brief",
        ]

    @staticmethod
    def _workload_label(*, cpu_stress: bool, dla_count: int) -> str:
        parts = []
        if cpu_stress:
            parts.append("CPU")
        parts.append("GPU")
        if dla_count > 0:
            parts.append(f"{dla_count}×DLA")
        return " + ".join(parts)

    def _resolve_dla_engines(self) -> list[tuple[int, Path]]:
        dla_mode = str(self.config.get("dla_stress", "auto")).strip().lower()
        if dla_mode in {"false", "0", "off", "disabled"}:
            return []
        dla_cores = detect_dla_cores()
        if dla_cores <= 0:
            return []
        if self._find_trtexec() is None:
            return []
        engine_dir = Path(str(self.config.get("dla_engine_dir", "/opt/jetson-factory-stress/engines"))).expanduser()
        engines: list[tuple[int, Path]] = []
        for core in range(dla_cores):
            matches = sorted(
                engine_dir.glob(f"dla{core}_*_fp16.engine"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if matches:
                engines.append((core, matches[0]))
        return engines

    @staticmethod
    def _find_trtexec() -> Path | None:
        if found := shutil.which("trtexec"):
            return Path(found)
        for candidate in (
            Path("/usr/src/tensorrt/bin/trtexec"),
            Path("/usr/local/tensorrt/bin/trtexec"),
            Path("/opt/nvidia/tensorrt/bin/trtexec"),
        ):
            if candidate.is_file():
                return candidate
        return None

    @staticmethod
    def _print_summary(metrics: dict[str, Any], peak_guard: PeakCurrentGuard | None) -> None:
        print("\n=== 烤机关键指标汇总 ===")
        print(f"  负载组合   : {metrics.get('stress.workload', '-')}")
        if "gpu.throughput_tflops.avg" in metrics:
            print(
                f"  GPU GEMM   : {metrics['gpu.throughput_tflops.avg']:.2f} TFLOPS "
                f"(峰值 {metrics.get('gpu.throughput_tflops.max', 0):.2f} TFLOPS)"
            )
        if "dla.total_fps.avg" in metrics:
            print(f"  双 DLA 并发: {metrics['dla.total_fps.avg']:.1f} FPS")
        if "power.vdd_in.avg_mw" in metrics:
            avg_w = float(metrics["power.vdd_in.avg_mw"]) / 1000.0
            max_w = float(metrics.get("power.vdd_in.max_mw", 0)) / 1000.0
            print(f"  整机功耗   : 均值 {avg_w:.2f} W | 峰值 {max_w:.2f} W")
        if "temperature.tj.max_c" in metrics:
            print(
                f"  最高温度   : TJ {metrics['temperature.tj.max_c']:.1f}°C | "
                f"CPU {metrics.get('temperature.cpu.max_c', 0):.1f}°C | "
                f"GPU {metrics.get('temperature.gpu.max_c', 0):.1f}°C"
            )
        if "cooldown.tj_drop_c" in metrics:
            print(
                f"  降温恢复   : TJ {metrics['cooldown.tj_start_c']:.1f}°C -> "
                f"{metrics['cooldown.tj_end_c']:.1f}°C (回落 {metrics['cooldown.tj_drop_c']:.1f}°C / {metrics['cooldown.seconds']}s)"
            )
        oc2 = metrics.get("power.oc2_events")
        oc3 = metrics.get("power.oc3_events")
        if oc2 is not None or oc3 is not None:
            print(f"  过流事件   : OC2={oc2 or 0} | OC3={oc3 or 0}")
        if peak_guard is not None:
            print(
                f"  峰值电流   : 已解锁 {peak_guard.applied_max_ma}/{peak_guard.applied_crit_ma} mA -> "
                f"已恢复 {peak_guard.restored_max_ma}/{peak_guard.restored_crit_ma} mA"
            )

    def _start_web_jtop_linkage(self) -> WebJtopServer | None:
        mode = self.config.get("web_jtop", "auto")
        if mode is False or str(mode).strip().lower() in {"false", "0", "off", "disabled"}:
            return None
        port = int(self.config.get("web_jtop_port", WEB_JTOP_DEFAULT_PORT))
        ips = list_lan_ipv4_addresses()
        urls = [f"http://{ip}:{port}" for ip in ips] or [f"http://127.0.0.1:{port}"]
        if is_port_listening(port):
            print(f"[Web Jtop] 烤机状态已联动到运行中的监控面板: {' | '.join(urls)}")
            return None
        if str(mode).strip().lower() == "auto":
            return None
        server = WebJtopServer(host="0.0.0.0", port=port, interval_s=1.0)
        try:
            server.start_background()
        except OSError:
            return None
        print(f"[Web Jtop] 已自动拉起局域网实时监控面板: {' | '.join(urls)}")
        return server

    def _resolve_executable(self, backend: str = "gpu_burn") -> Path | None:
        configured = self.config.get("executable")
        if configured:
            path = Path(str(configured)).expanduser()
            return path.resolve() if path.is_file() and path.stat().st_mode & 0o111 else None
        default_name = "gpu_gemm_burn" if backend == "gpu_gemm" else "gpu_burn"
        found = shutil.which(default_name)
        return Path(found) if found else None

    def _configure_power_mode(self, restore_path: Path) -> str:
        if not self.config.get("configure_power", False):
            return ""
        if os.geteuid() != 0:
            return "root privileges required for jetson_clocks"
        if self.config.get("nvpmodel_mode") is not None:
            mode = int(self.config["nvpmodel_mode"])
            result = self.commands.run(["nvpmodel", "-m", str(mode)], timeout=20)
            if result.returncode != 0:
                return f"failed to set nvpmodel mode {mode}: {result.stderr.strip()}"
        if self.config.get("restore_clocks", True):
            self._saved_fan_state = self._snapshot_fan_state()
            stored = self.commands.run(["jetson_clocks", "--store", str(restore_path)], timeout=30)
            if stored.returncode != 0:
                return f"failed to save jetson clocks: {stored.stderr.strip()}"
        clocks = self.commands.run(["jetson_clocks", "--fan"], timeout=30)
        clocks_output = clocks.stdout + clocks.stderr
        if clocks.returncode != 0 or _jetson_clocks_has_error(clocks_output):
            fallback = self.commands.run(["jetson_clocks"], timeout=30)
            fallback_output = fallback.stdout + fallback.stderr
            if fallback.returncode != 0 or _jetson_clocks_has_error(fallback_output):
                detail = fallback_output.strip() or clocks_output.strip() or f"exit {fallback.returncode}"
                return f"failed to enable jetson_clocks: {detail}"
            self._maximize_fan_pwm()
        return ""

    def _restore_power_mode(self, restore_path: Path) -> str:
        if not self.config.get("configure_power", False) or not self.config.get("restore_clocks", True):
            return ""
        warning = ""
        if restore_path.is_file():
            result = self.commands.run(["jetson_clocks", "--restore", str(restore_path)], timeout=30)
            output = result.stdout + result.stderr
            has_error = result.returncode != 0 or _jetson_clocks_has_error(output)
            if has_error and not (result.returncode == 0 and _is_known_igpu_restore_noise(output)):
                detail = next((line.strip() for line in output.splitlines() if re.search(
                    r"Failed to restore|Terminating early|Invalid persistence|No such file|write error", line, re.I
                )), f"exit {result.returncode}")
                warning = f"jetson_clocks restore warning: {detail}"
        self._restore_fan_state()
        return warning

    def _snapshot_fan_state(self, sys_root: Path = Path("/sys")) -> dict[str, object]:
        service = self.commands.run(["systemctl", "is-active", "nvfancontrol"], timeout=10)
        nvfancontrol_active = service.returncode == 0 and service.stdout.strip() == "active"
        pwm_values: list[tuple[Path, str, Path | None, str | None]] = []
        for pwm_path in _find_pwm_fan_nodes(sys_root):
            try:
                pwm_val = pwm_path.read_text(encoding="utf-8").strip()
            except OSError:
                continue
            enable_path = pwm_path.with_name(f"{pwm_path.name}_enable")
            enable_val: str | None = None
            if enable_path.is_file():
                try:
                    enable_val = enable_path.read_text(encoding="utf-8").strip()
                except OSError:
                    enable_val = None
            pwm_values.append((pwm_path, pwm_val, enable_path if enable_val is not None else None, enable_val))
        return {
            "nvfancontrol_active": nvfancontrol_active,
            "pwm_values": pwm_values,
        }

    @staticmethod
    def _maximize_fan_pwm(sys_root: Path = Path("/sys")) -> None:
        for pwm_path in _find_pwm_fan_nodes(sys_root):
            try:
                pwm_path.write_text("255\n", encoding="utf-8")
            except OSError:
                pass

    def _restore_fan_state(self) -> None:
        state = getattr(self, "_saved_fan_state", None)
        if not state:
            return
        if state["nvfancontrol_active"]:
            check = self.commands.run(["systemctl", "is-active", "nvfancontrol"], timeout=10)
            if check.returncode != 0 or check.stdout.strip() != "active":
                self.commands.run(["systemctl", "start", "nvfancontrol"], timeout=15)
        else:
            self.commands.run(["systemctl", "stop", "nvfancontrol"], timeout=15)
            for pwm_path, pwm_val, enable_path, enable_val in state["pwm_values"]:
                if enable_path is not None and enable_val is not None:
                    try:
                        enable_path.write_text(f"{enable_val}\n", encoding="utf-8")
                    except OSError:
                        pass
                try:
                    pwm_path.write_text(f"{pwm_val}\n", encoding="utf-8")
                except OSError:
                    pass


def _burn_errors(output: str) -> list[str]:
    return [
        line.strip() for line in output.splitlines()
        if re.search(r"\b(errors?|fault|failed|CUDA_ERROR|CUBLAS_ERROR)\b", line, re.I)
        and not re.search(r"(?:\berrors?\s*[:=]\s*0\b|\b0\s+errors?\b|\bno\s+errors?\b)", line, re.I)
    ]


def _burn_completed(output: str) -> bool:
    return bool(re.search(r"(?:^|\r|\n)\s*100(?:\.0+)?%\s+proc'd:.*errors:\s*0\b", output, re.I))


def _gemm_completed(output: str) -> bool:
    return bool(re.search(r"GEMM_SUMMARY\b.*errors=0\b", output))


def _gemm_metrics(output: str) -> dict[str, float | int]:
    tflops_values = [float(v) for v in re.findall(r"\btflops=([0-9.]+)", output, re.I)]
    metrics: dict[str, float | int] = {
        "gpu.burn_ok_devices": len(re.findall(r"(?m)^\s*GPU\s+\d+:\s+OK\s*$", output, re.I)),
    }
    if tflops_values:
        avg_tf = round(mean(tflops_values), 3)
        min_tf = round(min(tflops_values), 3)
        max_tf = round(max(tflops_values), 3)
        metrics.update({
            "gpu.throughput_tflops.min": min_tf,
            "gpu.throughput_tflops.max": max_tf,
            "gpu.throughput_tflops.avg": avg_tf,
            "gpu.throughput_gflops.min": round(min_tf * 1000.0, 1),
            "gpu.throughput_gflops.max": round(max_tf * 1000.0, 1),
            "gpu.throughput_gflops.avg": round(avg_tf * 1000.0, 1),
        })
    return metrics


def _stress_metrics(
    samples: list[dict], duration: int, interval_ms: int, load_start_gpu_utilization: float = 50
) -> dict[str, float | int]:
    """Summarize safety data over the full run and load over the requested run."""
    metrics = summarize_samples(samples)
    evaluation_count = max(1, (duration * 1000 + interval_ms - 1) // interval_ms)
    cpu_evaluation_samples = samples[:evaluation_count]
    gpu_start = next((
        index for index, sample in enumerate(samples)
        if float(sample.get("gpu_utilization", 0)) >= load_start_gpu_utilization
    ), 0)
    gpu_evaluation_samples = samples[gpu_start:gpu_start + evaluation_count]
    cpu_metrics = summarize_samples(cpu_evaluation_samples)
    gpu_metrics = summarize_samples(gpu_evaluation_samples)
    metrics["gpu.samples.total"] = len(samples)
    metrics["gpu.samples.evaluated"] = len(gpu_evaluation_samples)
    metrics["gpu.load_start_sample"] = gpu_start
    metrics["cpu.samples.evaluated"] = len(cpu_evaluation_samples)
    for name in ("gpu.utilization.min", "gpu.utilization.max", "gpu.utilization.avg"):
        if name in gpu_metrics:
            metrics[name] = gpu_metrics[name]
    for name in ("cpu.utilization.min", "cpu.utilization.max", "cpu.utilization.avg"):
        if name in cpu_metrics:
            metrics[name] = cpu_metrics[name]
    # Keep power averages focused on the active stress window so cooldown
    # recovery samples do not dilute reported sustained power.
    for key, value in gpu_metrics.items():
        if key.startswith("power.") and key.endswith(".avg_mw"):
            metrics[key] = value
    return metrics


def _jetson_clocks_has_error(output: str) -> bool:
    return bool(re.search(
        r"write error|Terminating early|Invalid persistence|No such file|cannot open|Failed to restore",
        output,
        re.I,
    ))


def _is_known_igpu_restore_noise(output: str) -> bool:
    """Detect JetPack 7.2's benign iGPU restore errors from missing dGPU RM state."""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if not lines or not any(".jetsonclocks_gpu_rm.txt" in line for line in lines):
        return False
    known_noise = re.compile(
        r"\.jetsonclocks_gpu_rm\.txt|/power/control|Invalid persistence mode|Terminating early",
        re.I,
    )
    return all(known_noise.search(line) or not _jetson_clocks_has_error(line) for line in lines)


def _find_pwm_fan_nodes(sys_root: Path = Path("/sys")) -> list[Path]:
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


def _burn_metrics(output: str) -> dict[str, float | int]:
    throughput = [float(value) for value in re.findall(r"\(([0-9.]+)\s+Gflop/s\)", output, re.I)]
    metrics: dict[str, float | int] = {
        "gpu.burn_ok_devices": len(re.findall(r"(?m)^\s*GPU\s+\d+:\s+OK\s*$", output, re.I)),
    }
    if throughput:
        metrics.update({
            "gpu.throughput_gflops.min": round(min(throughput), 3),
            "gpu.throughput_gflops.max": round(max(throughput), 3),
            "gpu.throughput_gflops.avg": round(mean(throughput), 3),
        })
    return metrics
