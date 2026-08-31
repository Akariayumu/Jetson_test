from __future__ import annotations

from pathlib import Path

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class ThermalTest(BaseTest):
    name = "thermal"

    def run(self, ctx: TestContext) -> TestResult:
        readings = read_thermal_zones()
        if not readings:
            return TestResult(self.name, Status.ERROR, message="no readable thermal zones", failure_code="THERM-001")
        metrics = {f"thermal.{name}.temperature_c": value for name, value in readings.items()}
        errors: list[str] = []
        default_max = float(self.config.get("default_max_c", 90))
        limits = self.config.get("limits", {})
        for name, value in readings.items():
            maximum = float(limits.get(name, default_max))
            if value > maximum:
                errors.append(f"{name}: {value:.1f}C exceeds {maximum:.1f}C")
        return TestResult(self.name, Status.FAIL if errors else Status.PASS, metrics=metrics, message="; ".join(errors) if errors else f"maximum {max(readings.values()):.1f}C", errors=errors, failure_code="THERM-001" if errors else None)


def read_thermal_zones(root: Path = Path("/sys/class/thermal")) -> dict[str, float]:
    readings: dict[str, float] = {}
    for zone in sorted(root.glob("thermal_zone*")):
        try:
            name = (zone / "type").read_text(encoding="utf-8").strip()
            raw = float((zone / "temp").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            continue
        value = raw / 1000 if abs(raw) > 200 else raw
        key = name
        suffix = 2
        while key in readings:
            key = f"{name}_{suffix}"
            suffix += 1
        readings[key] = value
    return readings

