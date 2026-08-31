from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"
    SKIP = "SKIP"
    ERROR = "ERROR"


@dataclass(slots=True)
class TestResult:
    name: str
    status: Status
    duration: float = 0.0
    metrics: dict[str, Any] = field(default_factory=dict)
    message: str = ""
    errors: list[str] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)
    failure_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["status"] = self.status.value
        data["duration"] = round(self.duration, 3)
        return data

