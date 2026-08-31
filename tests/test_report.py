from datetime import datetime, timezone

from factory_test.core.context import TestContext as FactoryContext
from factory_test.core.result import Status, TestResult as FactoryResult
from factory_test.reports.json_report import build_report


def test_fail_result_controls_final_status(tmp_path):
    ctx = FactoryContext("SN1", "C1902", "A2", {}, tmp_path, datetime.now(timezone.utc))
    ctx.results.append(FactoryResult("pcie", Status.FAIL))
    assert build_report(ctx)["result"] == "FAIL"
