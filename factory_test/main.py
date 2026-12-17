from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from factory_test import __version__
from factory_test.core.command import CommandRunner
from factory_test.core.config import ConfigError, load_config, resolve_config
from factory_test.core.context import TestContext
from factory_test.core.environment import EnvironmentPreparer
from factory_test.core.result import Status, TestResult
from factory_test.core.runner import FactoryTestRunner
from factory_test.reports.json_report import build_report, save_json
from factory_test.tests.dmesg import DmesgTest
from factory_test.tests.ethernet import EthernetTest
from factory_test.tests.gpu_stress import GpuStressTest
from factory_test.tests.memory import MemoryTest
from factory_test.tests.nvme import NvmeTest
from factory_test.tests.pcie import PcieTest
from factory_test.tests.system_info import SystemInfoTest
from factory_test.tests.cpu import CpuTest
from factory_test.tests.thermal import ThermalTest
from factory_test.tests.usb import UsbTest


TEST_TYPES = {
    "system": SystemInfoTest,
    "dmesg": DmesgTest,
    "usb": UsbTest,
    "pcie": PcieTest,
    "nvme": NvmeTest,
    "ethernet": EthernetTest,
    "cpu": CpuTest,
    "memory": MemoryTest,
    "thermal": ThermalTest,
    "gpu_stress": GpuStressTest,
}


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Jetson carrier-board factory test")
    parser.add_argument("--sn", help="device serial number (defaults to device-tree serial)")
    parser.add_argument("--board", help="carrier board model")
    parser.add_argument("--revision", default="unknown", help="carrier board revision")
    parser.add_argument("--config", help="YAML configuration path")
    parser.add_argument("--config-dir", default="configs", help="board configuration directory")
    parser.add_argument("--output", default="./artifacts", help="report root directory")
    parser.add_argument("--only", help="comma-separated tests to run")
    parser.add_argument("--skip", help="comma-separated tests to skip")
    parser.add_argument("--gpu-duration", type=int, help="override GPU stress duration in seconds")
    parser.add_argument("--cooldown-seconds", type=int, help="override post-stress cooldown observation seconds")
    parser.add_argument("--unlock-peak-current", action="store_true", help="optionally unlock INA3221 peak current limits (auto-restored on exit)")
    parser.add_argument("--no-dla", action="store_true", help="disable DLA stress even on Orin NX/AGX")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--no-prepare-env", action="store_true", help="do not install missing runtime dependencies")
    parser.add_argument("--list-tests", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list_tests:
        print("\n".join(TEST_TYPES))
        return 0
    try:
        config_path = resolve_config(args.config, args.board, Path(args.config_dir))
        config = load_config(config_path)
        if args.gpu_duration is not None:
            if args.gpu_duration <= 0:
                raise ConfigError("--gpu-duration must be a positive number of seconds")
            config.setdefault("tests", {}).setdefault("gpu_stress", {})["duration"] = args.gpu_duration
        if args.cooldown_seconds is not None:
            if args.cooldown_seconds < 0:
                raise ConfigError("--cooldown-seconds must be >= 0")
            config.setdefault("tests", {}).setdefault("gpu_stress", {})["cooldown_seconds"] = args.cooldown_seconds
        if args.unlock_peak_current:
            gpu_cfg = config.setdefault("tests", {}).setdefault("gpu_stress", {})
            gpu_cfg["unlock_peak_current"] = True
            gpu_cfg["emergency_stop_temp_c"] = min(float(gpu_cfg.get("emergency_stop_temp_c", 88.0)), 88.0)
        if args.no_dla:
            config.setdefault("tests", {}).setdefault("gpu_stress", {})["dla_stress"] = "false"
        board = args.board or str(config.get("board", {}).get("name", "unknown"))
        serial_number = _resolve_serial_number(args.sn)
        output_dir = _create_output_dir(Path(args.output), serial_number)
        _configure_logging(output_dir / "factory.log", args.debug)
        logging.info("config=%s board=%s sn=%s", config_path, board, serial_number)
        ctx = TestContext(
            serial_number=serial_number,
            board_name=board,
            board_revision=args.revision,
            config=config,
            output_dir=output_dir,
            start_time=datetime.now(timezone.utc),
        )
        commands = CommandRunner(output_dir / "commands.log")
        selected = _select_tests(config, args.only, args.skip)
        env_config = {**config.get("environment", {}), "tests": config.get("tests", {})}
        if not args.no_prepare_env and env_config.get("enabled", True):
            print("Preparing environment...")
            environment = EnvironmentPreparer(env_config, commands).prepare(selected)
            ctx.results.append(TestResult(
                "environment",
                Status.PASS if environment.ok else Status.ERROR,
                metrics={"environment.installed_packages": environment.installed_packages},
                message="; ".join(environment.actions) if environment.ok else "environment preparation failed",
                errors=environment.errors,
                failure_code="ENV-001" if not environment.ok else None,
            ))
            if not environment.ok:
                if _offer_sudo_rerun(argv, environment.errors):
                    return 0  # os.execvp replaces this process on success
                report = build_report(ctx)
                report_path = output_dir / "result.json"
                save_json(report, report_path)
                print("factory-test: environment preparation failed", file=sys.stderr)
                for error in environment.errors:
                    print(f"  - {error}", file=sys.stderr)
                print(f"Report: {report_path}")
                return 1
        tests = [TEST_TYPES[name](config["tests"].get(name, {}), commands) for name in selected]
        if not tests:
            raise ConfigError("no tests selected")
        print(f"Jetson Factory Test {__version__}\nBoard : {board} {args.revision}\nSN    : {serial_number}\n")
        FactoryTestRunner(ctx, tests).run()
        report = build_report(ctx)
        report_path = output_dir / "result.json"
        save_json(report, report_path)
        print(f"\nFINAL RESULT: {report['result']}\nReport: {report_path}")
        return 0 if report["result"] == "PASS" else 1
    except (ConfigError, OSError, ValueError) as exc:
        print(f"factory-test: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nfactory-test: interrupted", file=sys.stderr)
        return 130


def _select_tests(config: dict, only: str | None, skip: str | None) -> list[str]:
    unknown_config = set(config.get("tests", {})) - set(TEST_TYPES)
    if unknown_config:
        logging.warning("unsupported tests ignored: %s", ", ".join(sorted(unknown_config)))
    enabled = [name for name in TEST_TYPES if config.get("tests", {}).get(name, {}).get("enabled", False)]
    only_set = _csv(only)
    skip_set = _csv(skip)
    unknown = (only_set | skip_set) - set(TEST_TYPES)
    if unknown:
        raise ConfigError(f"unknown test(s): {', '.join(sorted(unknown))}")
    if only_set:
        enabled = [name for name in TEST_TYPES if name in only_set]
    return [name for name in enabled if name not in skip_set]


def _csv(value: str | None) -> set[str]:
    return {part.strip() for part in (value or "").split(",") if part.strip()}


def _offer_sudo_rerun(argv: Sequence[str] | None, errors: list[str]) -> bool:
    needs_root = any("root privileges required" in error for error in errors)
    if os.geteuid() == 0 or not needs_root or not sys.stdin.isatty():
        return False
    if shutil.which("sudo") is None:
        print("factory-test: sudo is not installed; cannot install dependencies automatically", file=sys.stderr)
        return False
    try:
        answer = input("环境依赖尚未安装，是否立即使用 sudo 安装并继续？ [y/N] ").strip().lower()
    except EOFError:
        return False
    if answer not in {"y", "yes"}:
        return False
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        os.execvp("sudo", ["sudo", sys.executable, "-m", "factory_test.main", *arguments])
    except OSError as exc:
        print(f"factory-test: failed to start sudo: {exc}", file=sys.stderr)
        return False
    return True


def _create_output_dir(root: Path, serial: str) -> Path:
    safe_serial = re.sub(r"[^A-Za-z0-9_.-]+", "_", serial) or "UNKNOWN"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    path = root.expanduser().resolve() / f"{safe_serial}-{stamp}"
    path.mkdir(parents=True, exist_ok=False)
    return path


def _resolve_serial_number(explicit: str | None, paths: Sequence[Path] | None = None) -> str:
    if explicit and explicit.strip():
        return explicit.strip()
    candidates = paths or (
        Path("/proc/device-tree/serial-number"),
        Path("/sys/firmware/devicetree/base/serial-number"),
    )
    for path in candidates:
        try:
            value = path.read_text(encoding="utf-8", errors="replace").replace("\x00", "").strip()
        except OSError:
            continue
        if value:
            return value
    return "UNKNOWN"


def _configure_logging(path: Path, debug: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.FileHandler(path, encoding="utf-8")],
        force=True,
    )


if __name__ == "__main__":
    sys.exit(main())
