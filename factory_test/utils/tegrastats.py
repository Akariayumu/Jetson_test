from __future__ import annotations

import re
import csv
import subprocess
import sys
import threading
import math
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
        metrics[f"temperature.{name}.p90_c"] = round(_percentile(values, 90), 3)
    power_names = {name for sample in samples for name in sample.get("power_mw", {})}
    for name in sorted(power_names):
        values = [sample["power_mw"][name] for sample in samples if name in sample.get("power_mw", {})]
        metrics[f"power.{name}.max_mw"] = max(values)
        metrics[f"power.{name}.avg_mw"] = round(mean(values), 3)
    return metrics


def save_samples_csv(samples: list[dict[str, Any]], path: Path, interval_ms: int) -> None:
    """Write flattened tegrastats samples for plotting a temperature curve."""
    temperatures = sorted({name for sample in samples for name in sample.get("temperatures", {})})
    powers = sorted({name for sample in samples for name in sample.get("power_mw", {})})
    fields = ["elapsed_s", "cpu_utilization", "gpu_utilization", "ram_used_mb"]
    fields += [f"temperature_{name}_c" for name in temperatures]
    fields += [f"power_{name}_mw" for name in powers]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for index, sample in enumerate(samples):
            row: dict[str, Any] = {
                "elapsed_s": round(index * interval_ms / 1000, 3),
                "cpu_utilization": sample.get("cpu_utilization", ""),
                "gpu_utilization": sample.get("gpu_utilization", ""),
                "ram_used_mb": sample.get("ram_used_mb", ""),
            }
            row.update({f"temperature_{name}_c": sample.get("temperatures", {}).get(name, "") for name in temperatures})
            row.update({f"power_{name}_mw": sample.get("power_mw", {}).get(name, "") for name in powers})
            writer.writerow(row)


def format_live_sample(sample: dict[str, Any], elapsed_s: float) -> str:
    cpu = sample.get("cpu_utilization", "-")
    gpu = sample.get("gpu_utilization", "-")
    temperatures = " ".join(
        f"{name}={value:.1f}C" for name, value in sorted(sample.get("temperatures", {}).items())
    ) or "-"
    input_power = sample.get("power_mw", {}).get("vdd_in")
    power = f"{input_power}mW" if input_power is not None else "-"
    return f"[{elapsed_s:6.1f}s] CPU={cpu}% GPU={gpu}% TEMP[{temperatures}] VDD_IN={power}"


def format_temperature_chart(
    samples: list[dict[str, Any]], limits: dict[str, float], width: int = 48
) -> str:
    """Build a dependency-free terminal chart with max/P90/limit labels."""
    blocks = "▁▂▃▄▅▆▇█"
    lines = ["温度曲线 (°C)"]
    for name in ("gpu", "cpu"):
        values = [
            float(sample["temperatures"][name])
            for sample in samples
            if name in sample.get("temperatures", {})
        ]
        if not values:
            continue
        points = _downsample(values, width)
        low, high = min(values), max(values)
        span = high - low
        chart = "".join(
            blocks[round((value - low) / span * (len(blocks) - 1))] if span else blocks[0]
            for value in points
        )
        limit = limits.get(name)
        limit_text = f"  阈值={limit:.1f}" if limit is not None else ""
        lines.append(
            f"  {name.upper():<3} {chart}  MAX={high:.1f}  P90={_percentile(values, 90):.1f}{limit_text}"
        )
    return "\n".join(lines) if len(lines) > 1 else ""


def _percentile(values: list[float], percentile: float) -> float:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(percentile / 100 * len(ordered)) - 1))
    return ordered[index]


def _downsample(values: list[float], width: int) -> list[float]:
    if width <= 0 or len(values) <= width:
        return values
    return [values[round(index * (len(values) - 1) / (width - 1))] for index in range(width)]


def _series_metrics(metrics: dict[str, float | int], prefix: str, values: list[float]) -> None:
    if values:
        metrics[f"{prefix}.min"] = round(min(values), 3)
        metrics[f"{prefix}.max"] = round(max(values), 3)
        metrics[f"{prefix}.avg"] = round(mean(values), 3)


@dataclass
class TegrastatsMonitor:
    output_path: Path
    interval_ms: int = 1000
    live_display: bool = False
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
                if self.live_display:
                    elapsed = (len(self.samples) - 1) * self.interval_ms / 1000
                    text = format_live_sample(parsed, elapsed)
                    if sys.stdout.isatty():
                        sys.stdout.write("\r\033[2K" + text)
                        sys.stdout.flush()
                    else:
                        print(text, flush=True)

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
        if self.live_display and self.samples and sys.stdout.isatty():
            sys.stdout.write("\n")
            sys.stdout.flush()
        self._process = None
        self._thread = None
        self._stream = None
