from __future__ import annotations

import json
import re

from factory_test.core.context import TestContext
from factory_test.core.result import Status, TestResult
from .base import BaseTest


class EthernetTest(BaseTest):
    name = "ethernet"

    def run(self, ctx: TestContext) -> TestResult:
        interfaces = self.config.get("interfaces", [])
        if not interfaces:
            return TestResult(self.name, Status.SKIP, message="no interfaces configured")
        metrics: dict[str, object] = {}
        errors: list[str] = []
        attachments: list[str] = []
        for item in interfaces:
            name = str(item["name"])
            link = self.commands.run(["ethtool", name], timeout=10)
            path = ctx.raw_dir / f"ethtool_{name}.txt"
            path.write_text(link.stdout + link.stderr, encoding="utf-8")
            attachments.append(str(path))
            if link.returncode == 127:
                return TestResult(self.name, Status.ERROR, message="ethtool is not installed", attachments=attachments, failure_code="ETH-001")
            speed_match = re.search(r"Speed:\s*(\d+)Mb/s", link.stdout)
            linked = "Link detected: yes" in link.stdout
            speed = int(speed_match.group(1)) if speed_match else 0
            metrics[f"{name}.link"] = linked
            metrics[f"{name}.speed_mbps"] = speed
            if not linked or speed < int(item.get("expected_speed", 0)):
                errors.append(f"{name}: link={linked}, speed={speed} Mbps")
                continue
            server = item.get("server")
            if server:
                for reverse, metric in ((False, "tx_mbps"), (True, "rx_mbps")):
                    value, error, raw = self._iperf(str(server), int(item.get("duration", 10)), reverse)
                    raw_path = ctx.raw_dir / f"iperf_{name}_{'rx' if reverse else 'tx'}.json"
                    raw_path.write_text(raw, encoding="utf-8")
                    attachments.append(str(raw_path))
                    metrics[f"{name}.{metric}"] = value
                    minimum = float(item.get(f"min_{metric}", 0))
                    if error or value < minimum:
                        errors.append(f"{name}: {metric}={value:.1f}, required={minimum:.1f}{' (' + error + ')' if error else ''}")
        return TestResult(self.name, Status.FAIL if errors else Status.PASS, metrics=metrics, message="; ".join(errors) if errors else "all interfaces passed", errors=errors, attachments=attachments, failure_code="ETH-002" if errors else None)

    def _iperf(self, server: str, duration: int, reverse: bool) -> tuple[float, str, str]:
        cmd = ["iperf3", "-c", server, "-t", str(duration), "-J"]
        if reverse:
            cmd.append("-R")
        result = self.commands.run(cmd, timeout=duration + 15)
        raw = result.stdout or result.stderr
        if result.returncode != 0:
            return 0.0, result.stderr.strip() or f"iperf3 exited {result.returncode}", raw
        try:
            data = json.loads(result.stdout)
            summary = data["end"]["sum_received" if reverse else "sum_sent"]
            return float(summary["bits_per_second"]) / 1_000_000, "", raw
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            return 0.0, f"invalid iperf3 JSON: {exc}", raw

