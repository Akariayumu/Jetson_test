from factory_test.tests.gpu_stress import (
    _burn_completed,
    _burn_errors,
    _burn_metrics,
    _jetson_clocks_has_error,
    _stress_metrics,
)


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
