from factory_test.core.command import CommandResult
from factory_test.tests.gpu_stress import (
    GpuStressTest,
    PeakCurrentGuard,
    _burn_completed,
    _burn_errors,
    _burn_metrics,
    _find_pwm_fan_nodes,
    _gemm_completed,
    _gemm_metrics,
    _is_known_igpu_restore_noise,
    _jetson_clocks_has_error,
    _stress_metrics,
)
from factory_test.utils.dla_model import build_dla_stress_onnx_bytes, detect_dla_cores


def test_gpu_burn_zero_errors_are_not_failures():
    output = "10.0% proc'd: 10 errors: 0\nGPU 0: OK\nNo errors detected"
    assert _burn_errors(output) == []


def test_gpu_burn_error_is_detected():
    assert _burn_errors("GPU 0: 2 errors\nCUDA failed") == ["GPU 0: 2 errors", "CUDA failed"]


def test_gpu_burn_throughput_metrics():
    output = "10% proc'd: 10 (1234 Gflop/s) errors: 0\n100% proc'd: 20 (1500 Gflop/s) errors: 0\nGPU 0: OK\n"
    metrics = _burn_metrics(output)
    assert metrics["gpu.throughput_gflops.max"] == 1500
    assert metrics["gpu.throughput_gflops.avg"] == 1367
    assert metrics["gpu.burn_ok_devices"] == 1


def test_gpu_burn_completion_is_detected_without_final_ok_line():
    assert _burn_completed("\r99.7% proc'd: 10 errors: 0\r100.0% proc'd: 20 errors: 0\nKilling processes")
    assert not _burn_completed("99.7% proc'd: 10 errors: 0")


def test_jetson_clocks_silent_errors_are_detected():
    assert _jetson_clocks_has_error("echo: write error: Invalid argument")
    assert _jetson_clocks_has_error("Invalid persistence mode: 2\nTerminating early")
    assert not _jetson_clocks_has_error("Storing system configuration")


def test_cleanup_samples_do_not_need_to_affect_stress_window():
    samples = [
        {"gpu_utilization": 0, "cpu_utilization": 98},
        {"gpu_utilization": 99, "cpu_utilization": 98},
        {"gpu_utilization": 99, "cpu_utilization": 5},
        {"gpu_utilization": 0, "cpu_utilization": 5},
    ]
    metrics = _stress_metrics(samples, duration=2, interval_ms=1000)
    assert metrics["gpu.samples.total"] == 4
    assert metrics["gpu.samples.evaluated"] == 2
    assert metrics["gpu.load_start_sample"] == 1
    assert metrics["gpu.utilization.avg"] == 99
    assert metrics["cpu.utilization.avg"] == 98


def test_known_jetpack_72_igpu_restore_noise_is_classified():
    jp72_noise = (
        "head: cannot open '/root/.jetsonclocks_gpu_rm.txt' for reading: No such file or directory\n"
        "grep: /root/.jetsonclocks_gpu_rm.txt: No such file or directory\n"
        "/usr/bin/jetson_clocks: line 253: /power/control: No such file or directory\n"
        "grep: /root/.jetsonclocks_gpu_rm.txt: No such file or directory\n"
        "Invalid persistence mode: 2\n"
        "Terminating early\n"
    )
    assert _is_known_igpu_restore_noise(jp72_noise) is True
    assert _is_known_igpu_restore_noise(jp72_noise + "Error: Failed to restore /sys/cpu0\n") is False
    assert _is_known_igpu_restore_noise("Invalid persistence mode: 2\nTerminating early\n") is False


def test_restore_power_mode_suppresses_jp72_igpu_noise_and_restores_fan(tmp_path):
    pwm_dir = tmp_path / "devices" / "platform" / "pwm-fan" / "hwmon" / "hwmon0"
    pwm_dir.mkdir(parents=True)
    pwm1 = pwm_dir / "pwm1"
    pwm1_enable = pwm_dir / "pwm1_enable"
    pwm1.write_text("0\n", encoding="utf-8")
    pwm1_enable.write_text("1\n", encoding="utf-8")
    assert _find_pwm_fan_nodes(tmp_path) == [pwm1]

    class FakeCommands:
        def __init__(self):
            self.calls = []

        def run(self, cmd, **kwargs):
            self.calls.append(cmd)
            if cmd[:2] == ["systemctl", "is-active"]:
                return CommandResult(3, "inactive\n", "", 0.01)
            if cmd[:2] == ["jetson_clocks", "--restore"]:
                return CommandResult(
                    0,
                    "",
                    "head: cannot open '/root/.jetsonclocks_gpu_rm.txt' for reading: No such file or directory\n"
                    "/usr/bin/jetson_clocks: line 253: /power/control: No such file or directory\n"
                    "Invalid persistence mode: 2\nTerminating early\n",
                    0.05,
                )
            return CommandResult(0, "", "", 0.01)

    commands = FakeCommands()
    test = GpuStressTest({"configure_power": True, "restore_clocks": True}, commands)
    test._saved_fan_state = test._snapshot_fan_state(sys_root=tmp_path)
    # Simulate jetson_clocks --fan leaving pwm1 at max speed.
    pwm1.write_text("255\n", encoding="utf-8")
    pwm1_enable.write_text("2\n", encoding="utf-8")
    restore_file = tmp_path / "jetson_clocks_before.conf"
    restore_file.write_text("", encoding="utf-8")

    warning = test._restore_power_mode(restore_file)
    assert warning == ""
    assert pwm1.read_text(encoding="utf-8").strip() == "0"
    assert pwm1_enable.read_text(encoding="utf-8").strip() == "1"


def test_restore_power_mode_restarts_active_nvfancontrol(tmp_path):
    class FakeCommands:
        def __init__(self):
            self.calls = []
            self._is_active_calls = 0

        def run(self, cmd, **kwargs):
            self.calls.append(cmd)
            if cmd[:2] == ["systemctl", "is-active"]:
                self._is_active_calls += 1
                # Active before stress, inactive right after stress before restore.
                if self._is_active_calls == 1:
                    return CommandResult(0, "active\n", "", 0.01)
                return CommandResult(3, "inactive\n", "", 0.01)
            return CommandResult(0, "", "", 0.01)

    commands = FakeCommands()
    test = GpuStressTest({"configure_power": True, "restore_clocks": True}, commands)
    test._saved_fan_state = test._snapshot_fan_state(sys_root=tmp_path)
    restore_file = tmp_path / "jetson_clocks_before.conf"
    restore_file.write_text("", encoding="utf-8")

    assert test._restore_power_mode(restore_file) == ""
    assert ["systemctl", "start", "nvfancontrol"] in commands.calls


def test_web_jtop_auto_linkage_does_not_open_port_when_not_running(monkeypatch):
    monkeypatch.setattr("factory_test.tests.gpu_stress.is_port_listening", lambda port: False)
    test = GpuStressTest({"web_jtop": "auto", "web_jtop_port": 1234}, None)
    assert test._start_web_jtop_linkage() is None


def test_detect_dla_cores_distinguishes_orin_nx_and_orin_nano(tmp_path):
    dev = tmp_path / "dev"
    dev.mkdir()
    (dev / "nvhost-ctrl-nvdla0").write_text("", encoding="utf-8")
    (dev / "nvhost-ctrl-nvdla1").write_text("", encoding="utf-8")
    model = tmp_path / "model"

    model.write_text("NVIDIA Jetson Orin NX Engineering Reference Developer Kit Super\x00", encoding="utf-8")
    assert detect_dla_cores(dev_root=dev, model_path=model) == 2

    model.write_text("NVIDIA Jetson Orin Nano Engineering Reference Developer Kit\x00", encoding="utf-8")
    assert detect_dla_cores(dev_root=dev, model_path=model) == 0


def test_dla_fp16_onnx_generator_produces_valid_model_bytes():
    data = build_dla_stress_onnx_bytes(batch=4, channels=32, height=32, width=32, layers=2)
    assert len(data) > 1000
    assert b"jetson-factory-test" in data
    assert b"Conv_0" in data
    assert b"Relu_1" in data


def test_gemm_metrics_and_completion_parsing():
    output = (
        "PROGRESS elapsed_s=5.0 iters=400 tflops=9.80 errors=0\n"
        "PROGRESS elapsed_s=10.0 iters=800 tflops=10.20 errors=0\n"
        "GEMM_SUMMARY N=4096 iters=960 elapsed_s=12.000 tflops=10.00 errors=0\n"
        "GPU 0: OK\n"
    )
    assert _gemm_completed(output) is True
    assert _burn_errors(output) == []
    metrics = _gemm_metrics(output)
    assert metrics["gpu.burn_ok_devices"] == 1
    assert metrics["gpu.throughput_tflops.avg"] == 10.0
    assert metrics["gpu.throughput_tflops.max"] == 10.2
    assert metrics["gpu.throughput_gflops.avg"] == 10000.0

    bad = "GEMM_SUMMARY N=4096 iters=10 elapsed_s=1.000 tflops=1.00 errors=3\nGPU 0: FAULT\n"
    assert _gemm_completed(bad) is False
    assert len(_burn_errors(bad)) == 2


def test_peak_current_guard_unlocks_restores_and_enforces_ceiling(tmp_path):
    hwmon = tmp_path / "class" / "hwmon" / "hwmon3"
    hwmon.mkdir(parents=True)
    (hwmon / "name").write_text("ina3221\n", encoding="utf-8")
    (hwmon / "curr1_max").write_text("2096\n", encoding="utf-8")
    (hwmon / "curr1_crit").write_text("2096\n", encoding="utf-8")

    # Reject dangerous values exceeding safety ceiling without touching sysfs.
    unsafe = PeakCurrentGuard(target_max_ma=2120, target_crit_ma=3500, sys_root=tmp_path)
    ok_unsafe, msg_unsafe = unsafe.apply()
    assert ok_unsafe is False
    assert "safety ceiling" in msg_unsafe
    assert (hwmon / "curr1_crit").read_text(encoding="utf-8").strip() == "2096"

    guard = PeakCurrentGuard(target_max_ma=2120, target_crit_ma=2520, sys_root=tmp_path)
    ok, _ = guard.apply()
    assert ok is True
    assert (hwmon / "curr1_max").read_text(encoding="utf-8").strip() == "2120"
    assert (hwmon / "curr1_crit").read_text(encoding="utf-8").strip() == "2520"

    warning = guard.restore()
    assert warning == ""
    assert (hwmon / "curr1_max").read_text(encoding="utf-8").strip() == "2096"
    assert (hwmon / "curr1_crit").read_text(encoding="utf-8").strip() == "2096"
    assert guard.restored_max_ma == 2096
    assert guard.restored_crit_ma == 2096
