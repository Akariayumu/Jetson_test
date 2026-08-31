from __future__ import annotations

import re

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class PcieTest(BaseTest):
    name = "pcie"

    def run(self, ctx: TestContext) -> TestResult:
        result = self.commands.run(["lspci", "-D", "-vv"], timeout=20)
        raw = ctx.raw_dir / "lspci.txt"
        raw.write_text(result.stdout + result.stderr, encoding="utf-8")
        if result.returncode == 127:
            return TestResult(self.name, Status.ERROR, message="lspci is not installed", attachments=[str(raw)], failure_code="PCIE-001")
        if result.returncode != 0:
            return TestResult(self.name, Status.ERROR, message="lspci failed", errors=[result.stderr.strip()], attachments=[str(raw)], failure_code="PCIE-001")
        devices = self.config.get("devices", [])
        if not devices:
            count = len(re.findall(r"(?m)^\S+\s", result.stdout))
            return TestResult(self.name, Status.PASS, metrics={"pcie.device_count": count}, message=f"{count} device(s) enumerated", attachments=[str(raw)])
        errors: list[str] = []
        metrics: dict[str, object] = {}
        for device in devices:
            identity = str(device.get("match", ""))
            block = _find_block(result.stdout, identity)
            label = str(device.get("name", identity))
            if not block:
                errors.append(f"{label}: device not found")
                continue
            speed, width = _link_status(block)
            metrics[f"pcie.{label}.speed_gts"] = speed
            metrics[f"pcie.{label}.width"] = width
            if speed < float(device.get("min_speed_gts", 0)) or width < int(device.get("min_width", 0)):
                errors.append(f"{label}: link {speed:g} GT/s x{width} below requirement")
        status = Status.FAIL if errors else Status.PASS
        return TestResult(self.name, status, metrics=metrics, message="; ".join(errors) if errors else "all expected devices passed", errors=errors, attachments=[str(raw)], failure_code="PCIE-002" if errors else None)


def _find_block(output: str, identity: str) -> str:
    for block in re.split(r"\n(?=\S)", output):
        if identity.lower() in block.lower():
            return block
    return ""


def _link_status(block: str) -> tuple[float, int]:
    match = re.search(r"LnkSta:.*?Speed\s+([0-9.]+)GT/s.*?Width\s+x(\d+)", block, re.S)
    return (float(match.group(1)), int(match.group(2))) if match else (0.0, 0)

