from __future__ import annotations

import logging
import time
from contextlib import nullcontext

from .context import TestContext
from .result import Status, TestResult
from .ui import TestPulse, progress_bar
from factory_test.tests.base import BaseTest


class FactoryTestRunner:
    def __init__(self, ctx: TestContext, tests: list[BaseTest]):
        self.ctx = ctx
        self.tests = tests
        self.logger = logging.getLogger("factory_test.runner")

    def run(self) -> list[TestResult]:
        status_by_name: dict[str, Status] = {}
        total = len(self.tests)
        for index, test in enumerate(self.tests, 1):
            blocked = [name for name in test.depends_on if status_by_name.get(name) not in (None, Status.PASS, Status.WARN)]
            if blocked:
                result = TestResult(test.name, Status.SKIP, message=f"dependency failed: {', '.join(blocked)}")
            else:
                pulse = nullcontext() if test.live_output else TestPulse(test.name, index, total)
                with pulse:
                    result = self._run_one(test)
            self.ctx.results.append(result)
            status_by_name[test.name] = result.status
            print(f"{progress_bar(index, total)} [{index:02d}/{total:02d}] {test.name.upper():<16} {result.status.value:<5} {result.message}")
        return self.ctx.results

    def _run_one(self, test: BaseTest) -> TestResult:
        started = time.monotonic()
        try:
            test.prepare(self.ctx)
            result = test.run(self.ctx)
            if not isinstance(result, TestResult):
                raise TypeError(f"{test.name}.run() did not return TestResult")
        except Exception as exc:
            self.logger.exception("test %s crashed", test.name)
            result = TestResult(test.name, Status.ERROR, errors=[str(exc)], message="test implementation error")
        finally:
            try:
                test.cleanup(self.ctx)
            except Exception:
                self.logger.exception("cleanup failed for %s", test.name)
        result.duration = time.monotonic() - started
        return result
