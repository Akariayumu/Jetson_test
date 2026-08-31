from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    pass


def load_config(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as stream:
            data = yaml.safe_load(stream)
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"config {path} must contain a YAML mapping")
    if not isinstance(data.get("tests", {}), dict):
        raise ConfigError("config key 'tests' must be a mapping")
    return data


def resolve_config(explicit: str | None, board: str | None, config_dir: Path) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    if board:
        candidate = config_dir / f"{board}.yaml"
        if candidate.is_file():
            return candidate
    return config_dir / "default.yaml"

