from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from factory_test.core.command import CommandRunner


def run_file_fio(
    commands: CommandRunner,
    path: Path,
    config: dict[str, Any],
) -> tuple[dict[str, float], str, str]:
    """Run a file-backed fio job and return metrics, error, and raw JSON.

    The target must already exist unless allow_create is explicitly enabled.
    This guard prevents an accidental test against a raw block device.
    """
    if str(path).startswith("/dev/"):
        return {}, "raw block devices are not allowed", ""
    allow_create = bool(config.get("allow_create", False))
    if not path.exists() and not allow_create:
        return {}, f"test file does not exist: {path}", ""
    path.parent.mkdir(parents=True, exist_ok=True) if allow_create else None
    rw = str(config.get("rw", "read"))
    if rw not in {"read", "randread", "write", "randwrite", "readwrite", "randrw"}:
        return {}, f"unsupported fio rw mode: {rw}", ""
    if "write" in rw or rw == "randrw":
        if not bool(config.get("allow_write", False)):
            return {}, "write workload requires allow_write: true", ""
    cmd = [
        "fio", "--name=factory-test", f"--filename={path}",
        f"--size={config.get('size', '256M')}", f"--rw={rw}",
        f"--bs={config.get('block_size', '1M')}",
        f"--runtime={int(config.get('duration', 10))}", "--time_based=1",
        "--direct=1", "--output-format=json",
    ]
    result = commands.run(cmd, timeout=int(config.get("duration", 10)) + 20)
    raw = result.stdout or result.stderr
    if result.returncode != 0:
        return {}, result.stderr.strip() or f"fio exited {result.returncode}", raw
    try:
        job = json.loads(result.stdout)["jobs"][0]
        metrics = {
            "read_mbps": float(job["read"]["bw_bytes"]) / 1024 / 1024,
            "write_mbps": float(job["write"]["bw_bytes"]) / 1024 / 1024,
        }
        return metrics, "", raw
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        return {}, f"invalid fio JSON: {exc}", raw

