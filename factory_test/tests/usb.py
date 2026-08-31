from __future__ import annotations

import re
from pathlib import Path

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest
from .fio import run_file_fio


class UsbTest(BaseTest):
    name = "usb"

    def run(self, ctx: TestContext) -> TestResult:
        devices_result = self.commands.run(["lsusb"], timeout=10)
        tree_result = self.commands.run(["lsusb", "-t"], timeout=10)
        raw = ctx.raw_dir / "lsusb.txt"
        raw.write_text(devices_result.stdout + "\n--- topology ---\n" + tree_result.stdout + devices_result.stderr + tree_result.stderr, encoding="utf-8")
        if devices_result.returncode == 127:
            return TestResult(self.name, Status.ERROR, message="usbutils is not installed", attachments=[str(raw)], failure_code="USB-001")
        if devices_result.returncode != 0 or tree_result.returncode != 0:
            return TestResult(self.name, Status.ERROR, message="lsusb failed", attachments=[str(raw)], failure_code="USB-001")
        metrics: dict[str, object] = {}
        errors: list[str] = []
        attachments = [str(raw)]
        ports = self.config.get("ports", [])
        speeds = [int(value) for value in re.findall(r"(\d+)M", tree_result.stdout)]
        metrics["usb.device_count"] = len(re.findall(r"(?m)^Bus ", devices_result.stdout))
        metrics["usb.max_speed_mbps"] = max(speeds, default=0)
        for port in ports:
            label = str(port.get("name", "usb"))
            identity = str(port.get("match", ""))
            if identity and identity.lower() not in devices_result.stdout.lower():
                errors.append(f"{label}: expected device {identity!r} not found")
                continue
            expected_speed = int(port.get("expected_speed_mbps", 0))
            if expected_speed and max(speeds, default=0) < expected_speed:
                errors.append(f"{label}: no USB link at {expected_speed} Mbps")
            fio_config = port.get("fio")
            if isinstance(fio_config, dict) and fio_config.get("enabled", False):
                fio_metrics, fio_error, fio_raw = run_file_fio(self.commands, Path(str(fio_config.get("file", ""))), fio_config)
                fio_path = ctx.raw_dir / f"fio_usb_{_safe(label)}.json"
                fio_path.write_text(fio_raw, encoding="utf-8")
                attachments.append(str(fio_path))
                for key, value in fio_metrics.items():
                    metrics[f"usb.{label}.{key}"] = value
                if fio_error:
                    errors.append(f"{label}: {fio_error}")
                minimum = float(fio_config.get("min_read_mbps", 0))
                if minimum and fio_metrics.get("read_mbps", 0) < minimum:
                    errors.append(f"{label}: read_mbps={fio_metrics.get('read_mbps', 0):.1f}, required={minimum:.1f}")
        return TestResult(self.name, Status.FAIL if errors else Status.PASS, metrics=metrics, message="; ".join(errors) if errors else "USB checks passed", errors=errors, attachments=attachments, failure_code="USB-002" if errors else None)


def _safe(value: str) -> str:
    return "".join(char if char.isalnum() or char in "_.-" else "_" for char in value)

