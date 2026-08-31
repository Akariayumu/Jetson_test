from __future__ import annotations

import re
from typing import Any

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class DmesgTest(BaseTest):
    name = "dmesg"

    def run(self, ctx: TestContext) -> TestResult:
        result = self.commands.run(["dmesg", "--color=never"], timeout=10)
        if result.returncode != 0:
            return TestResult(self.name, Status.ERROR, message="cannot read kernel log", errors=[result.stderr.strip()], failure_code="KERNEL-001")
        path = ctx.output_dir / "dmesg.log"
        path.write_text(result.stdout, encoding="utf-8")
        previous = ctx.state.get("dmesg_snapshot")
        ctx.state["dmesg_snapshot"] = result.stdout
        text = _new_content(previous, result.stdout)
        matches = _classify(text, self.config.get("rules", []))
        metrics = {"dmesg.new_lines": len(text.splitlines()), "dmesg.matches": len(matches)}
        fatal = [item for item in matches if item["level"] == "fatal"]
        warning = [item for item in matches if item["level"] == "warning"]
        if fatal:
            return TestResult(self.name, Status.FAIL, metrics=metrics, message=f"{len(fatal)} fatal kernel message(s)", errors=[x["line"] for x in fatal], attachments=[str(path)], failure_code="KERNEL-001")
        if warning:
            return TestResult(self.name, Status.WARN, metrics=metrics, message=f"{len(warning)} warning kernel message(s)", errors=[x["line"] for x in warning], attachments=[str(path)])
        return TestResult(self.name, Status.PASS, metrics=metrics, message="no matching kernel errors", attachments=[str(path)])


def _new_content(before: str | None, after: str) -> str:
    if before is None:
        return after
    return after[len(before):] if after.startswith(before) else after


def _classify(text: str, rules: list[dict[str, Any]]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for line in text.splitlines():
        ignored = any(rule.get("level") == "ignore" and re.search(str(rule.get("pattern", "(?!)")), line, re.I) for rule in rules)
        if ignored:
            continue
        for rule in rules:
            level = rule.get("level")
            if level in {"fatal", "warning"} and re.search(str(rule.get("pattern", "(?!)")), line, re.I):
                found.append({"level": level, "line": line})
                break
    return found

