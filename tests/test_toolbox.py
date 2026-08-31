from pathlib import Path

from factory_test.toolbox import Toolbox, _format_info_panel, _format_preflight, jetpack_major_from, parse_args


def test_toolbox_action_parsing():
    args = parse_args(["--action", "info", "--dry-run", "--duration-minutes", "5"])
    assert args.action == "info"
    assert args.dry_run is True
    assert args.duration_minutes == 5


def test_system_info_panel_formats_sections_and_cjk_width():
    panel = _format_info_panel("JETSON 信息", [("设备", [("型号", "Jetson Orin Nano")])], width=42)
    widths = []
    for line in panel.splitlines():
        import unicodedata
        widths.append(sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in line))
    assert "◆ 设备" in panel
    assert "Jetson Orin Nano" in panel
    assert len(set(widths)) == 1


def test_preflight_panel_shows_status_and_summary():
    panel = _format_preflight([
        ("CUDA/NVCC", "PASS", "/usr/local/cuda/bin/nvcc"),
        ("网络连接", "WARN", "当前不可访问 GitHub"),
    ])
    assert "✓" in panel
    assert "!" in panel
    assert "1 项通过，1 项提醒" in panel


def test_basic_stress_duration_defaults_to_ten_minutes(monkeypatch):
    app = Toolbox(parse_args(["--action", "basic-test", "--yes", "--dry-run"]))
    commands = []
    monkeypatch.setattr(app, "_run", lambda command, **kwargs: commands.append(command) or 0)

    assert app.basic_test() == 0
    assert commands[0][-2:] == ["--gpu-duration", "600"]


def test_basic_stress_duration_can_be_overridden(monkeypatch):
    app = Toolbox(parse_args([
        "--action", "basic-test", "--yes", "--dry-run", "--duration-minutes", "3",
    ]))
    commands = []
    monkeypatch.setattr(app, "_run", lambda command, **kwargs: commands.append(command) or 0)

    assert app.basic_test() == 0
    assert commands[0][-2:] == ["--gpu-duration", "180"]


def test_python_yolo_is_safe_placeholder_on_jetpack_6(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("factory_test.toolbox.detect_jetpack_major", lambda: 6)
    app = Toolbox(parse_args(["--action", "yolo-python", "--workspace", str(tmp_path)]))

    assert app.setup_yolo_python() == 0
    assert not list(tmp_path.iterdir())
    assert "暂不自动配置" in capsys.readouterr().out


def test_jetpack_version_detection():
    assert jetpack_major_from("7.0+b42", "") == 7
    assert jetpack_major_from("", "# R38 (release), REVISION: 2.0") == 7
    assert jetpack_major_from("", "# R36 (release), REVISION: 4.4") == 6
    assert jetpack_major_from("", "unknown") is None


def test_jetpack_7_python_yolo_uses_uv_and_selected_index(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("factory_test.toolbox.detect_jetpack_major", lambda: 7)
    app = Toolbox(parse_args([
        "--action", "yolo-python", "--workspace", str(tmp_path),
        "--python-index", "tuna", "--dry-run", "--yes",
    ]))

    assert app.setup_yolo_python() == 0
    output = capsys.readouterr().out
    assert "uv pip install" in output
    assert "https://pypi.tuna.tsinghua.edu.cn/simple" in output
    assert "torch torchvision ultralytics" in output


def test_valid_existing_jetpack_7_environment_skips_install(tmp_path, monkeypatch):
    monkeypatch.setattr("factory_test.toolbox.detect_jetpack_major", lambda: 7)
    python = tmp_path / "yolo-python" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    app = Toolbox(parse_args(["--action", "yolo-python", "--workspace", str(tmp_path), "--yes"]))
    commands = []
    monkeypatch.setattr(app, "_run", lambda command, **kwargs: commands.append(command) or 0)
    monkeypatch.setattr(app, "_run_yolov8_demo", lambda target, interpreter: 0)

    assert app.setup_yolo_python() == 0
    assert len(commands) == 1
    assert commands[0][0] == str(python)
    assert "import torch, ultralytics" in commands[0][2]


def test_cpp_environment_dry_run_does_not_create_workspace(tmp_path, capsys):
    target = tmp_path / "workspace"
    app = Toolbox(parse_args(["--action", "yolo-cpp", "--workspace", str(target), "--dry-run"]))

    assert app.setup_yolo_cpp() == 0
    assert not target.exists()
    output = capsys.readouterr().out
    assert "yolov8n.onnx" in output
    assert "-DCMAKE_CUDA_ARCHITECTURES=87" in output
    assert "-DCMAKE_CUDA_COMPILER:FILEPATH=" in output
    assert "cmake --fresh" in output
    assert "--saveEngine=" in output
    assert "--iterations=1" in output
    assert "bus_yolov8n_cpp.jpg" in output


def test_cpp_dependency_check_includes_build_tools(monkeypatch):
    real_which = __import__("shutil").which
    monkeypatch.setattr(
        "factory_test.toolbox.shutil.which",
        lambda name: None if name in {"cmake", "ninja", "c++", "trtexec"} else real_which(name),
    )
    monkeypatch.setattr(Toolbox, "_find_trtexec", staticmethod(lambda: None))
    monkeypatch.setattr(Toolbox, "_find_nvcc", staticmethod(lambda: None))
    missing = Toolbox._cpp_missing_dependencies()
    assert "cmake" in missing
    assert "ninja" in missing
    assert "c++" in missing
    assert "trtexec" in missing
    assert "CUDA compiler (nvcc)" in missing


def test_cuda_arch_can_be_overridden(tmp_path, capsys):
    app = Toolbox(parse_args([
        "--action", "yolo-cpp", "--workspace", str(tmp_path),
        "--cuda-arch", "87;89", "--dry-run",
    ]))
    assert app.setup_yolo_cpp() == 0
    assert "-DCMAKE_CUDA_ARCHITECTURES=87;89" in capsys.readouterr().out


def test_noninteractive_without_action_is_rejected(monkeypatch):
    monkeypatch.setattr("factory_test.toolbox.sys.stdin.isatty", lambda: False)
    assert Toolbox(parse_args([])).run() == 2
