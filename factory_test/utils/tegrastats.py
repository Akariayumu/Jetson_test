from __future__ import annotations

import re
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any


_RAM_RE = re.compile(r"\bRAM\s+(\d+)/(\d+)MB")
_GPU_RE = re.compile(r"\bGR3D_FREQ\s+(\d+)%")
_CPU_RE = re.compile(r"\bCPU\s+\[([^]]+)]")
_TEMP_RE = re.compile(r"\b([A-Za-z][\w-]*)@([0-9.]+)C")
_POWER_RE = re.compile(r"\b(VDD_[A-Z0-9_]+)\s+(\d+)mW(?:/(\d+)mW)?")


def parse_tegrastats_line(line: str) -> dict[str, Any]:
    sample: dict[str, Any] = {}
    if match := _RAM_RE.search(line):
        sample["ram_used_mb"] = int(match.group(1))
        sample["ram_total_mb"] = int(match.group(2))
    if match := _GPU_RE.search(line):
        sample["gpu_utilization"] = int(match.group(1))
    if match := _CPU_RE.search(line):
        loads = [int(value) for value in re.findall(r"(\d+)%", match.group(1))]
        if loads:
            sample["cpu_utilization"] = mean(loads)
    temperatures = {name.lower(): float(value) for name, value in _TEMP_RE.findall(line)}
    if temperatures:
        sample["temperatures"] = temperatures
    powers = {name.lower(): int(current) for name, current, _average in _POWER_RE.findall(line)}
    if powers:
        sample["power_mw"] = powers
    return sample


def summarize_samples(samples: list[dict[str, Any]]) -> dict[str, float | int]:
    metrics: dict[str, float | int] = {"gpu.samples": len(samples)}
    _series_metrics(metrics, "gpu.utilization", [x["gpu_utilization"] for x in samples if "gpu_utilization" in x])
    _series_metrics(metrics, "cpu.utilization", [x["cpu_utilization"] for x in samples if "cpu_utilization" in x])
    _series_metrics(metrics, "ram.used_mb", [x["ram_used_mb"] for x in samples if "ram_used_mb" in x])
    temp_names = {name for sample in samples for name in sample.get("temperatures", {})}
    for name in sorted(temp_names):
        values = [sample["temperatures"][name] for sample in samples if name in sample.get("temperatures", {})]
        metrics[f"temperature.{name}.max_c"] = round(max(values), 3)
        metrics[f"temperature.{name}.avg_c"] = round(mean(values), 3)
    power_names = {name for sample in samples for name in sample.get("power_mw", {})}
    for name in sorted(power_names):
        values = [sample["power_mw"][name] for sample in samples if name in sample.get("power_mw", {})]
        metrics[f"power.{name}.max_mw"] = max(values)
        metrics[f"power.{name}.avg_mw"] = round(mean(values), 3)
    return metrics


def _series_metrics(metrics: dict[str, float | int], prefix: str, values: list[float]) -> None:
    if values:
        metrics[f"{prefix}.min"] = round(min(values), 3)
        metrics[f"{prefix}.max"] = round(max(values), 3)
        metrics[f"{prefix}.avg"] = round(mean(values), 3)


@dataclass
class TegrastatsMonitor:
    output_path: Path
    interval_ms: int = 1000
    samples: list[dict[str, Any]] = field(default_factory=list)
    _process: subprocess.Popen[str] | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)
    _stream: Any = field(default=None, init=False, repr=False)

    def start(self) -> None:
        self._stream = self.output_path.open("w", encoding="utf-8")
        try:
            self._process = subprocess.Popen(
                ["tegrastats", "--interval", str(self.interval_ms)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception:
            self._stream.close()
            self._stream = None
            raise
        self._thread = threading.Thread(target=self._consume, name="tegrastats-reader", daemon=True)
        self._thread.start()

    def _consume(self) -> None:
        assert self._process and self._process.stdout and self._stream
        for line in self._process.stdout:
            self._stream.write(line)
            self._stream.flush()
            parsed = parse_tegrastats_line(line)
            if parsed:
                self.samples.append(parsed)

    def stop(self) -> None:
        if self._process and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
        if self._thread:
            self._thread.join(timeout=5)
        if self._stream:
            self._stream.close()
        self._process = None
        self._thread = None
        self._stream = None

