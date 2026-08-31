from __future__ import annotations

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class MemoryTest(BaseTest):
    name = "memory"

    def run(self, ctx: TestContext) -> TestResult:
        duration = int(self.config.get("duration", 30))
        workers = int(self.config.get("workers", 2))
        amount = str(self.config.get("bytes", "60%"))
        result = self.commands.run([
            "stress-ng", "--vm", str(workers), "--vm-bytes", amount,
            "--verify", "--timeout", f"{duration}s", "--metrics-brief",
        ], timeout=duration + 20)
        raw = ctx.raw_dir / "stress_memory.txt"
        raw.write_text(result.stdout + result.stderr, encoding="utf-8")
        metrics = {"memory.duration_s": result.duration, "memory.workers": workers, "memory.requested": amount}
        if result.returncode == 127:
            return TestResult(self.name, Status.ERROR, metrics=metrics, message="stress-ng is not installed", attachments=[str(raw)], failure_code="MEM-001")
        if result.returncode != 0:
            return TestResult(self.name, Status.FAIL, metrics=metrics, message=f"memory verification exited {result.returncode}", errors=[result.stderr.strip()], attachments=[str(raw)], failure_code="MEM-001")
        return TestResult(self.name, Status.PASS, metrics=metrics, message=f"memory verification completed for {duration}s", attachments=[str(raw)])

