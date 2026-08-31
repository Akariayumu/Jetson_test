from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
from pathlib import Path
from statistics import mean

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from factory_test.utils.tegrastats import (
    TegrastatsMonitor,
    format_temperature_chart,
    save_samples_csv,
    summarize_samples,
)
from .base import BaseTest


class GpuStressTest(BaseTest):
    name = "gpu_stress"

    def run(self, ctx: TestContext) -> TestResult:
        duration = int(self.config.get("duration", 600))
        if duration <= 0:
            return TestResult(self.name, Status.ERROR, message="duration must be positive", failure_code="GPU-001")
        executable = self._resolve_executable()
        if not executable:
            return TestResult(self.name, Status.ERROR, message="gpu_burn executable not found; build wilicc/gpu-burn first", failure_code="GPU-001")
        restore_path = ctx.output_dir / "jetson_clocks_before.conf"
        setup_error = self._configure_power_mode(restore_path)
        if setup_error:
            return TestResult(self.name, Status.ERROR, message=setup_error, failure_code="GPU-001")
        stats_path = ctx.output_dir / "tegrastats_gpu_stress.log"
        curve_path = ctx.output_dir / "temperature_curve.csv"
        burn_path = ctx.raw_dir / "gpu_burn.txt"
        cpu_path = ctx.raw_dir / "stress_cpu.txt"
        interval_ms = int(self.config.get("sample_interval_ms", 1000))
        monitor = TegrastatsMonitor(
            stats_path,
            interval_ms,
            live_display=bool(self.config.get("live_display", False)),
        )
        cpu_process: subprocess.Popen[str] | None = None
        cpu_stream = None
        burn = None
        strict_duration = bool(self.config.get("strict_duration", True))
        startup_grace = int(self.config.get("startup_grace", 10))
        try:
            monitor.start()
            if self.config.get("cpu_stress", False):
                cpu_stream = cpu_path.open("w", encoding="utf-8")
                cpu_process = subprocess.Popen(
                    [
                        "stress-ng", "--cpu", str(int(self.config.get("cpu_workers", 0))),
                        "--timeout", f"{duration}s", "--metrics-brief",
                    ],
                    stdout=cpu_stream,
                    stderr=subprocess.STDOUT,
                    text=True,
                    start_new_session=True,
                )
        except FileNotFoundError:
            monitor.stop()
            self._restore_power_mode(restore_path)
            return TestResult(self.name, Status.ERROR, message="tegrastats is not installed", failure_code="GPU-001")
        try:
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
        finally:
            if cpu_process is not None:
                try:
                    cpu_process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(cpu_process.pid, signal.SIGTERM)
                    try:
                        cpu_process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(cpu_process.pid, signal.SIGKILL)
                        cpu_process.wait(timeout=5)
            if cpu_stream is not None:
                cpu_stream.close()
            monitor.stop()
            restore_warning = self._restore_power_mode(restore_path)
        assert burn is not None
        output = burn.stdout + burn.stderr
        burn_path.write_text(output, encoding="utf-8")
        save_samples_csv(monitor.samples, curve_path, interval_ms)
        metrics = _stress_metrics(
            monitor.samples,
            duration,
            interval_ms,
            float(self.config.get("load_start_gpu_utilization", 50)),
        )
        metrics.update(_burn_metrics(output))
        native_completed = _burn_completed(output)
        metrics["gpu.duration_requested_s"] = duration
        metrics["gpu.duration_actual_s"] = round(burn.duration, 3)
        errors = _burn_errors(output)
        deadline_completed = strict_duration and burn.timed_out and not errors and bool(
            metrics.get("gpu.throughput_gflops.avg")
        )
        completed = native_completed or deadline_completed
        metrics["gpu.burn_completed"] = completed
        metrics["gpu.terminated_at_deadline"] = deadline_completed
        metrics["gpu.burn_error_count"] = len(errors)
        failures: list[str] = []
        warnings: list[str] = []
        if deadline_completed:
            pass
        elif burn.timed_out and completed and not errors:
            warnings.append(
                f"gpu_burn completed computation but cleanup timed out after {burn.duration:.1f}s"
            )
        elif burn.returncode != 0:
            failures.append(f"gpu_burn exited {burn.returncode}")
        if errors:
            failures.append(f"gpu_burn reported {len(errors)} error line(s)")
        if restore_warning:
            warnings.append(restore_warning)
        if cpu_process is not None and cpu_process.returncode != 0:
            failures.append(f"stress-ng exited {cpu_process.returncode}")
        if not monitor.samples:
            failures.append("tegrastats produced no samples")
        expected_samples = duration * 1000 / int(self.config.get("sample_interval_ms", 1000))
        minimum_samples = expected_samples * float(self.config.get("min_sample_ratio", 0.8))
        if monitor.samples and len(monitor.samples) < minimum_samples:
            failures.append(f"tegrastats samples {len(monitor.samples)} below expected minimum {minimum_samples:.0f}")
        minimum_gpu = float(self.config.get("min_gpu_utilization_avg", 80))
        average_gpu = float(metrics.get("gpu.utilization.avg", 0))
        if average_gpu < minimum_gpu:
            failures.append(f"average GPU utilization {average_gpu:.1f}% below {minimum_gpu:.1f}%")
        if self.config.get("cpu_stress", False):
            minimum_cpu = float(self.config.get("min_cpu_utilization_avg", 80))
            average_cpu = float(metrics.get("cpu.utilization.avg", 0))
            if average_cpu < minimum_cpu:
                failures.append(f"average CPU utilization {average_cpu:.1f}% below {minimum_cpu:.1f}%")
        max_gpu_temp = float(self.config.get("max_gpu_temperature_c", 85))
        observed_temp = float(metrics.get("temperature.gpu.max_c", 0))
        if observed_temp > max_gpu_temp:
            failures.append(f"GPU temperature {observed_temp:.1f}C exceeds {max_gpu_temp:.1f}C")
        max_cpu_temp = float(self.config.get("max_cpu_temperature_c", 90))
        observed_cpu_temp = float(metrics.get("temperature.cpu.max_c", 0))
        if observed_cpu_temp > max_cpu_temp:
            failures.append(f"CPU temperature {observed_cpu_temp:.1f}C exceeds {max_cpu_temp:.1f}C")
        max_power = self.config.get("max_input_power_mw")
        observed_power = float(metrics.get("power.vdd_in.max_mw", 0))
        if max_power is not None and observed_power > float(max_power):
            failures.append(f"input power {observed_power:.0f}mW exceeds {float(max_power):.0f}mW")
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
        status = Status.FAIL if failures else (Status.WARN if warnings else Status.PASS)
        messages = failures + warnings
        return TestResult(
            self.name,
            status,
            metrics=metrics,
            message="; ".join(messages) if messages else f"GPU burn completed for {duration}s",
            errors=errors + failures + warnings,
            attachments=attachments,
            failure_code="GPU-002" if failures else None,
        )

    def _resolve_executable(self) -> Path | None:
        configured = self.config.get("executable")
        if configured:
            path = Path(str(configured)).expanduser()
            return path.resolve() if path.is_file() and path.stat().st_mode & 0o111 else None
        found = shutil.which("gpu_burn")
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
            stored = self.commands.run(["jetson_clocks", "--store", str(restore_path)], timeout=30)
            if stored.returncode != 0:
                return f"failed to save jetson clocks: {stored.stderr.strip()}"
        clocks = self.commands.run(["jetson_clocks", "--fan"], timeout=30)
        clocks_output = clocks.stdout + clocks.stderr
        if clocks.returncode != 0 or _jetson_clocks_has_error(clocks_output):
            # Some Jetson releases do not support the --fan sysfs operation even
            # though clock locking itself works. Retry without fan control.
            fallback = self.commands.run(["jetson_clocks"], timeout=30)
            fallback_output = fallback.stdout + fallback.stderr
            if fallback.returncode != 0 or _jetson_clocks_has_error(fallback_output):
                detail = fallback_output.strip() or clocks_output.strip() or f"exit {fallback.returncode}"
                return f"failed to enable jetson_clocks: {detail}"
        return ""

    def _restore_power_mode(self, restore_path: Path) -> str:
        if not self.config.get("configure_power", False) or not self.config.get("restore_clocks", True):
            return ""
        if restore_path.is_file():
            result = self.commands.run(["jetson_clocks", "--restore", str(restore_path)], timeout=30)
            output = result.stdout + result.stderr
            if result.returncode != 0 or _jetson_clocks_has_error(output):
                detail = next((line.strip() for line in output.splitlines() if re.search(
                    r"Terminating early|Invalid persistence|No such file", line, re.I
                )), f"exit {result.returncode}")
                return f"jetson_clocks restore warning: {detail}"
        return ""


def _burn_errors(output: str) -> list[str]:
    return [
        line.strip() for line in output.splitlines()
        if re.search(r"\b(errors?|fault|failed)\b", line, re.I)
        and not re.search(r"(?:\berrors?\s*:\s*0\b|\b0\s+errors?\b|\bno\s+errors?\b)", line, re.I)
    ]


def _burn_completed(output: str) -> bool:
    return bool(re.search(r"(?:^|\r|\n)\s*100(?:\.0+)?%\s+proc'd:.*errors:\s*0\b", output, re.I))


def _stress_metrics(
    samples: list[dict], duration: int, interval_ms: int, load_start_gpu_utilization: float = 50
) -> dict[str, float | int]:
    """Summarize safety data over the full run and load over the requested run."""
    metrics = summarize_samples(samples)
    # gpu_burn may spend tens of seconds releasing CUDA resources after the
    # requested stress interval. Keep all samples for thermal/power maxima,
    # but do not dilute utilization averages with that idle cleanup tail.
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
    return metrics


def _jetson_clocks_has_error(output: str) -> bool:
    return bool(re.search(
        r"write error|Terminating early|Invalid persistence|No such file|cannot open",
        output,
        re.I,
    ))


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
