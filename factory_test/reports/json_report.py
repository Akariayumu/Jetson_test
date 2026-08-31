from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from factory_test import __version__
from factory_test.core.context import TestContext
from factory_test.core.result import Status


def build_report(ctx: TestContext) -> dict[str, object]:
    failed = any(result.status in {Status.FAIL, Status.ERROR} for result in ctx.results)
    finished = datetime.now(timezone.utc)
    return {
        "schema_version": 1,
        "serial_number": ctx.serial_number,
        "board": {"model": ctx.board_name, "revision": ctx.board_revision},
        "software": {"factory_test": __version__},
        "started_at": ctx.start_time.isoformat(),
        "finished_at": finished.isoformat(),
        "duration": round((finished - ctx.start_time).total_seconds(), 3),
        "result": "FAIL" if failed else "PASS",
        "tests": [result.to_dict() for result in ctx.results],
    }


def save_json(report: dict[str, object], path: Path) -> None:
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

