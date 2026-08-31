from factory_test.utils.tegrastats import (
    format_live_sample,
    format_temperature_chart,
    parse_tegrastats_line,
    save_samples_csv,
    summarize_samples,
)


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
    assert metrics["temperature.gpu.p90_c"] == 55.5


def test_temperature_curve_csv(tmp_path):
    samples = [parse_tegrastats_line(LINE), parse_tegrastats_line(LINE.replace("gpu@51.5C", "gpu@55.5C"))]
    path = tmp_path / "curve.csv"

    save_samples_csv(samples, path, 1000)

    content = path.read_text(encoding="utf-8")
    assert "elapsed_s" in content
    assert "temperature_gpu_c" in content
    assert "0.0" in content
    assert "1.0" in content


def test_live_sample_contains_utilization_temperatures_and_power():
    text = format_live_sample(parse_tegrastats_line(LINE), 12.0)

    assert "12.0s" in text
    assert "CPU=35%" in text
    assert "GPU=97%" in text
    assert "gpu=51.5C" in text
    assert "VDD_IN=15752mW" in text


def test_temperature_chart_shows_max_p90_and_limit():
    samples = [
        parse_tegrastats_line(LINE.replace("gpu@51.5C", f"gpu@{value}C"))
        for value in (50, 52, 54, 60)
    ]
    chart = format_temperature_chart(samples, {"gpu": 85, "cpu": 90}, width=3)
    assert "GPU" in chart
    assert "MAX=60.0" in chart
    assert "P90=60.0" in chart
    assert "阈值=85.0" in chart
