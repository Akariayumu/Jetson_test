from pathlib import Path

import pytest

from factory_test.core.config import ConfigError, load_config, resolve_config


def test_load_default_config():
    config = load_config(Path("configs/default.yaml"))
    assert config["tests"]["system"]["enabled"] is True


def test_invalid_root(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("- invalid\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path)


def test_board_config_resolution():
    assert resolve_config(None, "C1902", Path("configs")) == Path("configs/C1902.yaml")

