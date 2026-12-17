from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from factory_test.web_jtop.collector import JetsonCollector, format_history_csv
from factory_test.web_jtop.control import (
    JetsonController,
    list_power_modes,
    read_stress_status,
    write_stress_status,
)
from factory_test.web_jtop.server import DEFAULT_PORT, WebJtopServer, parse_args
from factory_test.web_jtop.service import install_service, render_service_unit, uninstall_service
from factory_test.web_jtop.terminal import TtydManager


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _build_fake_jetson_tree(root: Path) -> tuple[Path, Path]:
    proc = root / "proc"
    sysfs = root / "sys"
    _write(proc / "device-tree" / "model", "NVIDIA Jetson Orin NX Super\x00")
    _write(proc / "device-tree" / "serial-number", "1424824327104\x00")
    _write(proc / "uptime", "3665.4 7200.0\n")
    _write(proc / "loadavg", "1.25 0.90 0.75 2/250 1234\n")
    _write(
        proc / "stat",
        "cpu  100 0 100 800 0 0 0 0 0 0\n"
        "cpu0 50 0 50 400 0 0 0 0 0 0\n"
        "cpu1 50 0 50 400 0 0 0 0 0 0\n",
    )
    _write(
        proc / "meminfo",
        "MemTotal:       16000000 kB\n"
        "MemAvailable:   12000000 kB\n"
        "SwapTotal:       8000000 kB\n"
        "SwapFree:        7500000 kB\n",
    )
    _write(
        proc / "net" / "dev",
        "Inter-|   Receive | Transmit\n"
        " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
        "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
        "  eth0: 1000000 100 0 0 0 0 0 0 500000 50 0 0 0 0 0 0\n",
    )

    for idx, freq in ((0, 1984000), (1, 1497600)):
        _write(sysfs / "devices" / "system" / "cpu" / f"cpu{idx}" / "online", "1\n")
        _write(sysfs / "devices" / "system" / "cpu" / f"cpu{idx}" / "cpufreq" / "scaling_cur_freq", f"{freq}\n")
        _write(sysfs / "devices" / "system" / "cpu" / f"cpu{idx}" / "cpufreq" / "scaling_max_freq", "1984000\n")

    _write(sysfs / "devices" / "platform" / "17000000.gpu" / "load", "755\n")
    _write(sysfs / "class" / "devfreq" / "17000000.gpu" / "cur_freq", "1173000000\n")
    _write(sysfs / "class" / "devfreq" / "17000000.gpu" / "max_freq", "1173000000\n")
    _write(sysfs / "class" / "devfreq" / "bwmgr" / "cur_freq", "3199000000\n")
    _write(sysfs / "class" / "devfreq" / "bwmgr" / "max_freq", "3199000000\n")

    _write(sysfs / "class" / "thermal" / "thermal_zone0" / "type", "cpu-thermal\n")
    _write(sysfs / "class" / "thermal" / "thermal_zone0" / "temp", "52500\n")
    _write(sysfs / "class" / "thermal" / "thermal_zone1" / "type", "gpu-thermal\n")
    _write(sysfs / "class" / "thermal" / "thermal_zone1" / "temp", "49200\n")
    _write(sysfs / "class" / "thermal" / "thermal_zone8" / "type", "tj-thermal\n")
    _write(sysfs / "class" / "thermal" / "thermal_zone8" / "temp", "54100\n")

    _write(sysfs / "class" / "hwmon" / "hwmon0" / "name", "pwmfan\n")
    _write(sysfs / "class" / "hwmon" / "hwmon0" / "pwm1", "128\n")
    _write(sysfs / "class" / "hwmon" / "hwmon0" / "pwm1_enable", "1\n")
    _write(sysfs / "class" / "hwmon" / "hwmon2" / "name", "pwm_tach\n")
    _write(sysfs / "class" / "hwmon" / "hwmon2" / "rpm", "3200\n")

    _write(sysfs / "class" / "hwmon" / "hwmon3" / "name", "ina3221\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "in1_label", "VDD_IN\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "in1_input", "19000\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "curr1_input", "1000\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "in2_label", "VDD_CPU_GPU_CV\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "in2_input", "19000\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "curr2_input", "600\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "in7_label", "sum of shunt voltages\n")
    _write(sysfs / "class" / "hwmon" / "hwmon3" / "in7_input", "3800\n")

    _write(sysfs / "class" / "hwmon" / "hwmon4" / "name", "soctherm_oc\n")
    _write(sysfs / "class" / "hwmon" / "hwmon4" / "oc2_event_cnt", "10\n")
    _write(sysfs / "class" / "hwmon" / "hwmon4" / "oc3_event_cnt", "100\n")

    _write(sysfs / "class" / "net" / "eth0" / "operstate", "up\n")
    _write(sysfs / "class" / "net" / "eth0" / "speed", "1000\n")
    return proc, sysfs


def test_default_web_jtop_port_is_1234():
    args = parse_args([])
    assert DEFAULT_PORT == 1234
    assert args.host == "0.0.0.0"
    assert args.port == 1234
    assert args.interval == 1.0


def test_collector_reads_sysfs_and_deltas(tmp_path):
    proc, sysfs = _build_fake_jetson_tree(tmp_path)
    collector = JetsonCollector(proc_root=proc, sys_root=sysfs, disk_path=str(tmp_path))

    # Advance CPU, OC, and net counters for the next sample.
    _write(
        proc / "stat",
        "cpu  200 0 200 900 0 0 0 0 0 0\n"
        "cpu0 130 0 70 400 0 0 0 0 0 0\n"
        "cpu1 70 0 130 500 0 0 0 0 0 0\n",
    )
    _write(sysfs / "class" / "hwmon" / "hwmon4" / "oc3_event_cnt", "115\n")
    _write(
        proc / "net" / "dev",
        "Inter-|   Receive | Transmit\n"
        " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
        "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
        "  eth0: 2000000 200 0 0 0 0 0 0 1000000 100 0 0 0 0 0 0\n",
    )

    sample = collector.sample()
    assert sample["cpu"]["total_pct"] == 66.7
    assert len(sample["cpu"]["cores"]) == 2
    assert sample["cpu"]["cores"][0]["util_pct"] == 100.0
    assert sample["cpu"]["cores"][0]["freq_mhz"] == 1984.0
    assert sample["gpu"]["load_pct"] == 75.5
    assert sample["gpu"]["freq_mhz"] == 1173.0
    assert sample["emc"]["freq_mhz"] == 3199.0
    assert sample["memory"]["used_pct"] == 25.0
    assert sample["temperatures"]["tj"] == 54.1
    assert sample["temperatures"]["cpu"] == 52.5
    assert sample["temperatures"]["gpu"] == 49.2
    assert sample["power"]["total_w"] == 19.0
    assert "VDD_IN" in sample["power"]["rails"]
    assert "sum of shunt voltages" not in sample["power"]["rails"]
    assert sample["fan"]["pwm"] == 128
    assert sample["fan"]["rpm"] == 3200
    assert sample["oc"]["oc3"] == {"total": 115, "delta": 15}
    assert sample["network"][0]["name"] == "eth0"
    assert sample["network"][0]["rx_mbps"] > 0

    csv_text = format_history_csv([sample])
    assert "power_total_w" in csv_text
    assert "19.0" in csv_text
    assert "3200" in csv_text


def test_web_jtop_http_and_sse_endpoints(tmp_path):
    proc, sysfs = _build_fake_jetson_tree(tmp_path)
    collector = JetsonCollector(proc_root=proc, sys_root=sysfs, disk_path=str(tmp_path))
    server = WebJtopServer(host="127.0.0.1", port=0, interval_s=0.25, history_size=20, collector=collector)
    server.start_background()
    base = f"http://127.0.0.1:{server.bound_port}"
    try:
        with urllib.request.urlopen(f"{base}/", timeout=3) as resp:
            html = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "Jetson Web Jtop" in html

        with urllib.request.urlopen(f"{base}/healthz", timeout=3) as resp:
            assert json.loads(resp.read().decode("utf-8")) == {"ok": True}

        with urllib.request.urlopen(f"{base}/api/info", timeout=3) as resp:
            info = json.loads(resp.read().decode("utf-8"))
            assert info["model"] == "NVIDIA Jetson Orin NX Super"

        with urllib.request.urlopen(f"{base}/api/metrics", timeout=3) as resp:
            metrics = json.loads(resp.read().decode("utf-8"))
            assert metrics["gpu"]["load_pct"] == 75.5
            assert metrics["power"]["total_w"] == 19.0

        with urllib.request.urlopen(f"{base}/api/history?limit=5", timeout=3) as resp:
            hist = json.loads(resp.read().decode("utf-8"))
            assert len(hist["samples"]) >= 1

        with urllib.request.urlopen(f"{base}/api/export.csv", timeout=3) as resp:
            assert "text/csv" in resp.headers.get("Content-Type", "")
            csv_body = resp.read().decode("utf-8")
            assert "cpu_total_pct" in csv_body

        with urllib.request.urlopen(f"{base}/api/stream", timeout=3) as resp:
            assert "text/event-stream" in resp.headers.get("Content-Type", "")
            line = resp.readline().decode("utf-8")
            assert line.startswith("data: ")
            payload = json.loads(line.removeprefix("data: "))
            assert payload["gpu"]["load_pct"] == 75.5
    finally:
        server.stop()


def test_power_modes_and_controller_operations(tmp_path, monkeypatch):
    conf = tmp_path / "nvpmodel.conf"
    conf.write_text(
        "< POWER_MODEL ID=0 NAME=MAXN_SUPER >\n"
        "< POWER_MODEL ID=2 NAME=15W >\n"
        "< POWER_MODEL ID=4 NAME=40W >\n",
        encoding="utf-8",
    )
    modes = list_power_modes(conf)
    assert modes == [
        {"id": 0, "name": "MAXN_SUPER"},
        {"id": 2, "name": "15W"},
        {"id": 4, "name": "40W"},
    ]

    sysfs = tmp_path / "sys"
    pwm_path = sysfs / "devices" / "platform" / "pwm-fan" / "hwmon" / "hwmon0" / "pwm1"
    pwm_en = pwm_path.with_name("pwm1_enable")
    cdev_type = sysfs / "class" / "thermal" / "cooling_device2" / "type"
    cdev_state = sysfs / "class" / "thermal" / "cooling_device2" / "cur_state"
    _write(pwm_path, "128\n")
    _write(pwm_en, "2\n")
    _write(cdev_type, "pwm-fan\n")
    _write(cdev_state, "1\n")

    calls: list[list[str]] = []

    def fake_run(cmd, timeout=20.0):
        calls.append(cmd)
        if cmd[:2] == ["jetson_clocks", "--store"]:
            Path(cmd[2]).write_text("saved\n", encoding="utf-8")
            return 0, "", ""
        if cmd[:2] == ["jetson_clocks", "--restore"]:
            return 0, "", "head: cannot open '/root/.jetsonclocks_gpu_rm.txt'"
        return 0, "", ""

    monkeypatch.setattr("factory_test.web_jtop.control.os.geteuid", lambda: 0)
    ctrl = JetsonController(
        enabled=True,
        sys_root=sysfs,
        nvpmodel_conf=conf,
        clocks_state_path=tmp_path / "clocks.conf",
        runner=fake_run,
    )

    assert ctrl.set_power_mode(4).ok is True
    assert ["nvpmodel", "-m", "4"] in calls
    assert ctrl.set_power_mode(99).ok is False

    assert ctrl.set_fan_mode("silent").ok is True
    assert pwm_path.read_text(encoding="utf-8").strip() == "0"
    assert pwm_en.read_text(encoding="utf-8").strip() == "1"
    assert cdev_state.read_text(encoding="utf-8").strip() == "0"

    assert ctrl.set_fan_mode("manual", pwm=180).ok is True
    assert pwm_path.read_text(encoding="utf-8").strip() == "180"

    assert ctrl.set_fan_mode("auto").ok is True
    assert ["systemctl", "start", "nvfancontrol"] in calls

    assert ctrl.set_clocks_locked(True).ok is True
    assert (tmp_path / "clocks.conf").is_file()
    assert ctrl.set_clocks_locked(False).ok is True
    assert not (tmp_path / "clocks.conf").is_file()


def test_control_http_api_token_and_stress_status(tmp_path, monkeypatch):
    proc, sysfs = _build_fake_jetson_tree(tmp_path)
    conf = tmp_path / "nvpmodel.conf"
    conf.write_text("< POWER_MODEL ID=0 NAME=MAXN_SUPER >\n", encoding="utf-8")
    stress_file = tmp_path / "stress.json"
    write_stress_status({
        "active": True,
        "mode": "dual_stress",
        "cpu_stress": True,
        "pid": os.getpid(),
        "started_at": time.time() - 30,
        "duration_s": 600,
        "max_gpu_temp_c": 85,
        "max_cpu_temp_c": 90,
    }, path=stress_file)
    st = read_stress_status(stress_file)
    assert st["active"] is True
    assert st["progress_pct"] >= 4.0

    monkeypatch.setattr("factory_test.web_jtop.control.os.geteuid", lambda: 0)
    ctrl = JetsonController(
        enabled=True,
        sys_root=sysfs,
        nvpmodel_conf=conf,
        clocks_state_path=tmp_path / "clocks.conf",
        runner=lambda cmd, timeout=20.0: (0, "", ""),
    )
    collector = JetsonCollector(proc_root=proc, sys_root=sysfs, disk_path=str(tmp_path), stress_status_path=stress_file)
    server = WebJtopServer(
        host="127.0.0.1",
        port=0,
        interval_s=0.25,
        collector=collector,
        allow_control=True,
        controller=ctrl,
        token="secret123",
    )
    server.start_background()
    base = f"http://127.0.0.1:{server.bound_port}"
    try:
        # Stress status appears in live metrics.
        with urllib.request.urlopen(f"{base}/api/metrics", timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["stress"]["active"] is True
            assert data["stress"]["cpu_stress"] is True

        # Reject control POST without token.
        req = urllib.request.Request(
            f"{base}/api/control/power-mode",
            data=json.dumps({"mode": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=3)
            assert False, "expected HTTP 401"
        except urllib.error.HTTPError as exc:
            assert exc.code == 401

        # Accept control POST with valid token.
        req_ok = urllib.request.Request(
            f"{base}/api/control/power-mode",
            data=json.dumps({"mode": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Jtop-Token": "secret123"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=3) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            assert res["ok"] is True
    finally:
        server.stop()


def test_terminal_http_proxy_and_systemd_unit(tmp_path):
    # Spin up a tiny loopback HTTP server emulating ttyd on /terminal/.
    class FakeTtydHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            body = f"FAKE_TTYD:{self.path}".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    fake_ttyd = HTTPServer(("127.0.0.1", 0), FakeTtydHandler)
    ttyd_port = fake_ttyd.server_address[1]
    t = threading.Thread(target=fake_ttyd.serve_forever, daemon=True)
    t.start()

    class StubTerminal(TtydManager):
        def start(self) -> bool:
            self.port = ttyd_port
            self.auth_mode = "system-login"
            return True

        def is_running(self) -> bool:
            return self.port is not None

        def stop(self) -> None:
            self.port = None

    proc, sysfs = _build_fake_jetson_tree(tmp_path)
    collector = JetsonCollector(proc_root=proc, sys_root=sysfs, disk_path=str(tmp_path))
    term = StubTerminal(enabled=True, ttyd_binary="/usr/bin/ttyd")
    server = WebJtopServer(host="127.0.0.1", port=0, interval_s=0.5, collector=collector, terminal=term)
    server.start_background()
    base = f"http://127.0.0.1:{server.bound_port}"
    try:
        with urllib.request.urlopen(f"{base}/terminal/", timeout=3) as resp:
            assert resp.status == 200
            assert resp.read().decode("utf-8") == "FAKE_TTYD:/terminal/"
    finally:
        server.stop()
        fake_ttyd.shutdown()
        fake_ttyd.server_close()

    # Verify systemd unit rendering and local file install/uninstall.
    unit = render_service_unit(
        project_root=tmp_path,
        python_executable="/usr/bin/python3",
        port=1234,
        allow_control=True,
        with_terminal=True,
    )
    assert "--port 1234" in unit
    assert "--allow-control" in unit
    assert "--with-terminal" in unit
    svc_file = tmp_path / "jetson-web-jtop.service"
    ok, _ = install_service(project_root=tmp_path, service_path=svc_file, port=1234)
    assert ok is True and svc_file.is_file()
    ok_rm, _ = uninstall_service(service_path=svc_file)
    assert ok_rm is True and not svc_file.is_file()
