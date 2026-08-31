from __future__ import annotations

import platform
from pathlib import Path

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class SystemInfoTest(BaseTest):
    name = "system"

    def run(self, ctx: TestContext) -> TestResult:
        model = _read_text(Path("/proc/device-tree/model")).rstrip("\x00") or "unknown"
        release = _read_text(Path("/etc/nv_tegra_release")).splitlines()
        metrics = {
            "system.kernel": platform.release(),
            "system.machine": platform.machine(),
            "system.model": model,
            "system.l4t": release[0] if release else "unknown",
            "system.memory_mb": _memory_mb(),
        }
        expected_model = self.config.get("expected_model_contains")
        if expected_model and expected_model.lower() not in model.lower():
            return TestResult(self.name, Status.FAIL, metrics=metrics, message=f"model does not contain {expected_model!r}", failure_code="SYS-001")
        return TestResult(self.name, Status.PASS, metrics=metrics, message=model)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _memory_mb() -> int:
    for line in _read_text(Path("/proc/meminfo")).splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) // 1024
    return 0

