from pathlib import Path

from factory_test.main import _offer_sudo_rerun, _resolve_serial_number


def test_sudo_prompt_is_skipped_for_noninteractive_input(monkeypatch):
    monkeypatch.setattr("factory_test.main.os.geteuid", lambda: 1000)
    monkeypatch.setattr("factory_test.main.sys.stdin.isatty", lambda: False)
    assert _offer_sudo_rerun([], ["root privileges required to install: stress-ng"]) is False


def test_sudo_prompt_can_be_declined(monkeypatch):
    monkeypatch.setattr("factory_test.main.os.geteuid", lambda: 1000)
    monkeypatch.setattr("factory_test.main.sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("factory_test.main.shutil.which", lambda command: "/usr/bin/sudo")
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert _offer_sudo_rerun([], ["root privileges required to install: nvidia-jetpack"]) is False


def test_serial_number_prefers_explicit_value(tmp_path):
    device_tree = tmp_path / "serial-number"
    device_tree.write_bytes(b"AUTO-123\x00")
    assert _resolve_serial_number("MANUAL-456", [device_tree]) == "MANUAL-456"


def test_serial_number_is_read_from_device_tree(tmp_path):
    device_tree = tmp_path / "serial-number"
    device_tree.write_bytes(b"AUTO-123\x00")
    assert _resolve_serial_number(None, [device_tree]) == "AUTO-123"


def test_serial_number_falls_back_when_unavailable(tmp_path):
    assert _resolve_serial_number(None, [Path(tmp_path / "missing")]) == "UNKNOWN"
