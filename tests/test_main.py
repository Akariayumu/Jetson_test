from factory_test.main import _offer_sudo_rerun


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
