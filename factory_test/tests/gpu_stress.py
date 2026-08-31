from __future__ import annotations

import re
import shutil
from pathlib import Path
from statistics import mean

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from factory_test.utils.tegrastats import TegrastatsMonitor, summarize_samples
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
        setup_error = self._configure_power_mode()
        if setup_error:
            return TestResult(self.name, Status.ERROR, message=setup_error, failure_code="GPU-001")
        stats_path = ctx.output_dir / "tegrastats_gpu_stress.log"
        burn_path = ctx.raw_dir / "gpu_burn.txt"
        monitor = TegrastatsMonitor(stats_path, int(self.config.get("sample_interval_ms", 1000)))
        try:
            monitor.start()
        except FileNotFoundError:
            return TestResult(self.name, Status.ERROR, message="tegrastats is not installed", failure_code="GPU-001")
        try:
            burn = self.commands.run(
                [str(executable), str(duration)],
                timeout=duration + int(self.config.get("timeout_grace", 30)),
                cwd=executable.parent,
            )
        finally:
            monitor.stop()
        output = burn.stdout + burn.stderr
        burn_path.write_text(output, encoding="utf-8")
        metrics = summarize_samples(monitor.samples)
        metrics.update(_burn_metrics(output))
        metrics["gpu.duration_requested_s"] = duration
        metrics["gpu.duration_actual_s"] = round(burn.duration, 3)
        errors = _burn_errors(output)
        metrics["gpu.burn_error_count"] = len(errors)
        failures: list[str] = []
        if burn.returncode != 0:
            failures.append(f"gpu_burn exited {burn.returncode}")
        if errors:
            failures.append(f"gpu_burn reported {len(errors)} error line(s)")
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
        max_gpu_temp = float(self.config.get("max_gpu_temperature_c", 85))
        observed_temp = float(metrics.get("temperature.gpu.max_c", 0))
        if observed_temp > max_gpu_temp:
            failures.append(f"GPU temperature {observed_temp:.1f}C exceeds {max_gpu_temp:.1f}C")
        max_power = self.config.get("max_input_power_mw")
        observed_power = float(metrics.get("power.vdd_in.max_mw", 0))
        if max_power is not None and observed_power > float(max_power):
            failures.append(f"input power {observed_power:.0f}mW exceeds {float(max_power):.0f}mW")
        attachments = [str(burn_path), str(stats_path)]
        return TestResult(
            self.name,
            Status.FAIL if failures else Status.PASS,
            metrics=metrics,
            message="; ".join(failures) if failures else f"GPU burn completed for {duration}s",
            errors=errors + failures,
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

    def _configure_power_mode(self) -> str:
        if not self.config.get("configure_power", False):
            return ""
        mode = int(self.config.get("nvpmodel_mode", 2))
        result = self.commands.run(["nvpmodel", "-m", str(mode)], timeout=20)
        if result.returncode != 0:
            return f"failed to set nvpmodel mode {mode}: {result.stderr.strip()}"
        clocks = self.commands.run(["jetson_clocks", "--fan"], timeout=30)
        if clocks.returncode != 0:
            return f"failed to enable jetson_clocks: {clocks.stderr.strip()}"
        return ""


def _burn_errors(output: str) -> list[str]:
    return [
        line.strip() for line in output.splitlines()
        if re.search(r"\b(errors?|fault|failed)\b", line, re.I)
        and not re.search(r"(?:\berrors?\s*:\s*0\b|\b0\s+errors?\b|\bno\s+errors?\b)", line, re.I)
    ]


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
