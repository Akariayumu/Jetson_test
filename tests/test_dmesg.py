from factory_test.tests.dmesg import _classify, _new_content


def test_new_dmesg_content_uses_snapshot_delta():
    assert _new_content("line1\n", "line1\nline2\n") == "line2\n"


def test_rules_prioritize_ignore():
    rules = [
        {"pattern": "timeout", "level": "warning"},
        {"pattern": "harmless", "level": "ignore"},
    ]
    found = _classify("real timeout\nharmless timeout", rules)
    assert found == [{"level": "warning", "line": "real timeout"}]

