from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest
from .fio import run_file_fio


class NvmeTest(BaseTest):
    name = "nvme"
    depends_on = ("pcie",)

    def run(self, ctx: TestContext) -> TestResult:
        listing = self.commands.run(["nvme", "list", "-o", "json"], timeout=15)
        list_path = ctx.raw_dir / "nvme_list.json"
        list_path.write_text(listing.stdout or listing.stderr, encoding="utf-8")
        attachments = [str(list_path)]
        if listing.returncode == 127:
            return TestResult(self.name, Status.ERROR, message="nvme-cli is not installed", attachments=attachments, failure_code="NVME-001")
        if listing.returncode != 0:
            return TestResult(self.name, Status.ERROR, message="nvme list failed", errors=[listing.stderr.strip()], attachments=attachments, failure_code="NVME-001")
        try:
            devices = _devices(json.loads(listing.stdout))
        except (json.JSONDecodeError, TypeError) as exc:
            return TestResult(self.name, Status.ERROR, message="invalid nvme list JSON", errors=[str(exc)], attachments=attachments, failure_code="NVME-001")
        expected = self.config.get("devices", [])
        metrics: dict[str, Any] = {"nvme.device_count": len(devices)}
        errors: list[str] = []
        for spec in expected:
            device = _match_device(devices, spec)
            label = str(spec.get("name", spec.get("device", "nvme")))
            if not device:
                errors.append(f"{label}: device not found")
                continue
            path = str(device.get("DevicePath") or device.get("NameSpace") or spec.get("device"))
            metrics[f"nvme.{label}.model"] = device.get("ModelNumber", "")
            metrics[f"nvme.{label}.serial"] = device.get("SerialNumber", "")
            smart_metrics, smart_errors, smart_path = self._smart(ctx, path, label, spec)
            metrics.update(smart_metrics)
            errors.extend(smart_errors)
            attachments.append(str(smart_path))
            fio_config = spec.get("fio")
            if isinstance(fio_config, dict) and fio_config.get("enabled", False):
                fio_metrics, fio_error, raw = run_file_fio(self.commands, Path(str(fio_config.get("file", ""))), fio_config)
                fio_path = ctx.raw_dir / f"fio_nvme_{_safe(label)}.json"
                fio_path.write_text(raw, encoding="utf-8")
                attachments.append(str(fio_path))
                for key, value in fio_metrics.items():
                    metrics[f"nvme.{label}.{key}"] = value
                if fio_error:
                    errors.append(f"{label}: {fio_error}")
                for key in ("read_mbps", "write_mbps"):
                    minimum = float(fio_config.get(f"min_{key}", 0))
                    if minimum and fio_metrics.get(key, 0) < minimum:
                        errors.append(f"{label}: {key}={fio_metrics.get(key, 0):.1f}, required={minimum:.1f}")
        if not expected and not devices:
            errors.append("no NVMe devices found")
        return TestResult(self.name, Status.FAIL if errors else Status.PASS, metrics=metrics, message="; ".join(errors) if errors else f"{len(devices)} device(s) passed", errors=errors, attachments=attachments, failure_code="NVME-002" if errors else None)

    def _smart(self, ctx: TestContext, path: str, label: str, spec: dict[str, Any]):
        result = self.commands.run(["nvme", "smart-log", path, "-o", "json"], timeout=15)
        raw_path = ctx.raw_dir / f"nvme_smart_{_safe(label)}.json"
        raw_path.write_text(result.stdout or result.stderr, encoding="utf-8")
        if result.returncode != 0:
            return {}, [f"{label}: SMART read failed"], raw_path
        try:
            data = json.loads(result.stdout)
            warning = int(data.get("critical_warning", 0))
            media_errors = int(data.get("media_errors", 0))
            temperature = int(data.get("temperature", 0))
        except (json.JSONDecodeError, TypeError, ValueError):
            return {}, [f"{label}: invalid SMART JSON"], raw_path
        metrics = {
            f"nvme.{label}.critical_warning": warning,
            f"nvme.{label}.media_errors": media_errors,
            f"nvme.{label}.temperature_c": temperature,
        }
        errors = []
        if warning != 0:
            errors.append(f"{label}: critical_warning={warning}")
        if media_errors > int(spec.get("max_media_errors", 0)):
            errors.append(f"{label}: media_errors={media_errors}")
        if temperature > int(spec.get("max_temperature", 85)):
            errors.append(f"{label}: temperature={temperature}C")
        return metrics, errors, raw_path


def _devices(data: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(data.get("Devices"), list):
        return data["Devices"]
    devices: list[dict[str, Any]] = []
    for subsystem in data.get("Subsystems", []):
        for controller in subsystem.get("Controllers", []):
            for namespace in controller.get("Namespaces", []):
                devices.append({**controller, **namespace})
    return devices


def _match_device(devices: list[dict[str, Any]], spec: dict[str, Any]) -> dict[str, Any] | None:
    desired_path = str(spec.get("device", ""))
    serial = str(spec.get("serial", ""))
    model = str(spec.get("model_contains", "")).lower()
    for device in devices:
        path = str(device.get("DevicePath") or device.get("NameSpace") or "")
        if desired_path and desired_path != path:
            continue
        if serial and serial != str(device.get("SerialNumber", "")):
            continue
        if model and model not in str(device.get("ModelNumber", "")).lower():
            continue
        return device
    return None


def _safe(value: str) -> str:
    return "".join(char if char.isalnum() or char in "_.-" else "_" for char in value)

