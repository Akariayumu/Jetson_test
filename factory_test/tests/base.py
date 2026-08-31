from __future__ import annotations

from typing import Any

from factory_test.core.command import CommandRunner
from factory_test.core.context import TestContext
from factory_test.core.result import TestResult


class BaseTest:
    name = "base"
    depends_on: tuple[str, ...] = ()

    def __init__(self, config: dict[str, Any], commands: CommandRunner):
        self.config = config
        self.commands = commands
        self.live_output = bool(config.get("live_display", False))

    def prepare(self, ctx: TestContext) -> None:
        pass

    def run(self, ctx: TestContext) -> TestResult:
        raise NotImplementedError

    def cleanup(self, ctx: TestContext) -> None:
        pass
