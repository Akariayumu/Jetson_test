from factory_test.core.ui import progress_bar


def test_progress_bar_reports_percentage_and_width():
    bar = progress_bar(2, 4, width=10)
    assert bar == "[#####-----]  50.0%"


def test_empty_progress_bar_is_complete():
    assert "100.0%" in progress_bar(0, 0)
