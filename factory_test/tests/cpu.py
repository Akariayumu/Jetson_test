from __future__ import annotations

import re

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class CpuTest(BaseTest):
    name = "cpu"

    def run(self, ctx: TestContext) -> TestResult:
        duration = int(self.config.get("duration", 30))
        workers = int(self.config.get("workers", 0))
        cmd = ["stress-ng", "--cpu", str(workers), "--timeout", f"{duration}s", "--metrics-brief"]
        result = self.commands.run(cmd, timeout=duration + 15)
        raw = ctx.raw_dir / "stress_cpu.txt"
        raw.write_text(result.stdout + result.stderr, encoding="utf-8")
        if result.returncode == 127:
            return TestResult(self.name, Status.ERROR, message="stress-ng is not installed", attachments=[str(raw)], failure_code="CPU-001")
        if result.returncode != 0:
            return TestResult(self.name, Status.FAIL, message=f"stress-ng exited {result.returncode}", errors=[result.stderr.strip()], attachments=[str(raw)], failure_code="CPU-001")
        text = result.stdout + result.stderr
        match = re.search(r"cpu\s+\d+\s+([0-9.]+)", text)
        metrics = {"cpu.duration_s": result.duration}
        if match:
            metrics["cpu.bogo_ops"] = float(match.group(1))
        return TestResult(self.name, Status.PASS, metrics=metrics, message=f"CPU stress completed for {duration}s", attachments=[str(raw)])

