from factory_test.tests.gpu_stress import _burn_errors, _burn_metrics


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
