from factory_test.utils.tegrastats import parse_tegrastats_line, summarize_samples


LINE = (
    "RAM 3228/7546MB (lfb 3x4MB) "
    "CPU [45%@1036,35%@1036,off,25%@883] GR3D_FREQ 97% "
    "cpu@49.437C soc@48.906C gpu@51.5C "
    "VDD_IN 15752mW/14000mW/17000mW VDD_CPU_GPU_CV 8107mW/7000mW/9000mW"
)


def test_parse_tegrastats_line():
    sample = parse_tegrastats_line(LINE)
    assert sample["ram_used_mb"] == 3228
    assert sample["gpu_utilization"] == 97
    assert sample["cpu_utilization"] == 35
    assert sample["temperatures"]["gpu"] == 51.5
    assert sample["power_mw"]["vdd_in"] == 15752


def test_summarize_samples():
    first = parse_tegrastats_line(LINE)
    second = parse_tegrastats_line(LINE.replace("GR3D_FREQ 97%", "GR3D_FREQ 99%").replace("gpu@51.5C", "gpu@55.5C"))
    metrics = summarize_samples([first, second])
    assert metrics["gpu.samples"] == 2
    assert metrics["gpu.utilization.avg"] == 98
    assert metrics["temperature.gpu.max_c"] == 55.5

