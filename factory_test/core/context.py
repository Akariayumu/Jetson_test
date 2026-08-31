from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .result import TestResult


@dataclass(slots=True)
class TestContext:
    serial_number: str
    board_name: str
    board_revision: str
    config: dict[str, Any]
    output_dir: Path
    start_time: datetime
    results: list[TestResult] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)

    @property
    def raw_dir(self) -> Path:
        path = self.output_dir / "raw"
        path.mkdir(parents=True, exist_ok=True)
        return path

