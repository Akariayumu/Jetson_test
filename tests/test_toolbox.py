from pathlib import Path

from factory_test.toolbox import (
    BASE_PACKAGES,
    Toolbox,
    _detect_tensorrt_version,
    _format_info_panel,
    _format_preflight,
    jetpack_major_from,
    parse_args,
)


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
        "--unlock-peak-current", "--no-dla",
    ]))
    commands = []
    monkeypatch.setattr(app, "_run", lambda command, **kwargs: commands.append(command) or 0)

    assert app.basic_test() == 0
    assert "--gpu-duration" in commands[0]
    assert "180" in commands[0]
    assert "--unlock-peak-current" in commands[0]
    assert "--no-dla" in commands[0]


def test_python_yolo_is_safe_placeholder_on_jetpack_6(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("factory_test.toolbox.detect_jetpack_major", lambda: 6)
    app = Toolbox(parse_args(["--action", "yolo-python", "--workspace", str(tmp_path)]))

    assert app.setup_yolo_python() == 0
    assert not list(tmp_path.iterdir())
    assert "暂不自动配置" in capsys.readouterr().out


def test_jetpack_version_detection():
    assert jetpack_major_from("7.0+b42", "") == 7
    assert jetpack_major_from("7.2.2-b56", "") == 7
    assert jetpack_major_from("", "# R39 (release), REVISION: 2.1") == 7
    assert jetpack_major_from("", "# R38 (release), REVISION: 2.0") == 7
    assert jetpack_major_from("", "# R36 (release), REVISION: 4.4") == 6
    assert jetpack_major_from("", "unknown") is None


def test_detect_tensorrt_version_supports_libnvinfer11(monkeypatch):
    versions = {"libnvinfer11": "11.4.1.31-1+cuda13.4"}
    monkeypatch.setattr("factory_test.toolbox._package_version", lambda name: versions.get(name, ""))
    assert _detect_tensorrt_version() == "11.4.1.31-1+cuda13.4"


def test_trtexec_fp16_flag_detection(monkeypatch):
    monkeypatch.setattr("factory_test.toolbox._capture", lambda cmd: "  --fp16   Enable fp16 precision")
    assert Toolbox._trtexec_supports_fp16("/usr/bin/trtexec") is True

    monkeypatch.setattr(
        "factory_test.toolbox._capture",
        lambda cmd: "  --stronglyTyped   [Deprecated] Strongly typed network is now enabled by default.",
    )
    assert Toolbox._trtexec_supports_fp16("/usr/bin/trtexec") is False


def test_verify_tensorrt_engine_omits_fp16_on_tensorrt_11(tmp_path, monkeypatch):
    app = Toolbox(parse_args(["--action", "yolo-cpp", "--workspace", str(tmp_path), "--yes"]))
    target = tmp_path / "yolo-cpp"
    models = target / "models"
    models.mkdir(parents=True)
    (models / "yolov8n.onnx").write_bytes(b"fake-onnx")
    commands = []
    monkeypatch.setattr(app, "_copy_prebuilt_tensorrt", lambda dest: False)
    monkeypatch.setattr(app, "_trtexec_supports_fp16", staticmethod(lambda trtexec: False))
    monkeypatch.setattr(app, "_run", lambda command, **kwargs: commands.append(command) or 0)
    monkeypatch.setattr(app, "_run_cpp_inference", lambda target_dir, engine_path: 0)

    assert app._verify_tensorrt_engine(target, "/usr/bin/trtexec") == 0
    build_cmd = commands[0]
    assert build_cmd[0] == "/usr/bin/trtexec"
    assert "--fp16" not in build_cmd
    assert any(arg.startswith("--saveEngine=") for arg in build_cmd)


def test_verify_tensorrt_engine_keeps_fp16_on_tensorrt_10(tmp_path, monkeypatch):
    app = Toolbox(parse_args(["--action", "yolo-cpp", "--workspace", str(tmp_path), "--yes"]))
    target = tmp_path / "yolo-cpp"
    models = target / "models"
    models.mkdir(parents=True)
    (models / "yolov8n.onnx").write_bytes(b"fake-onnx")
    commands = []
    monkeypatch.setattr(app, "_copy_prebuilt_tensorrt", lambda dest: False)
    monkeypatch.setattr(app, "_trtexec_supports_fp16", staticmethod(lambda trtexec: True))
    monkeypatch.setattr(app, "_run", lambda command, **kwargs: commands.append(command) or 0)
    monkeypatch.setattr(app, "_run_cpp_inference", lambda target_dir, engine_path: 0)

    assert app._verify_tensorrt_engine(target, "/usr/bin/trtexec") == 0
    assert "--fp16" in commands[0]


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


def test_web_jtop_action_defaults_to_port_1234(capsys):
    assert "ttyd" not in BASE_PACKAGES
    args = parse_args(["--action", "web-jtop", "--dry-run", "--yes"])
    assert args.web_host == "0.0.0.0"
    assert args.web_port == 1234
    assert Toolbox(args).run() == 0
    out = capsys.readouterr().out
    assert "--port 1234" in out

    args_ctrl = parse_args([
        "--action", "web-jtop", "--web-control", "--web-terminal", "--install-web-service", "--dry-run", "--yes",
    ])
    assert Toolbox(args_ctrl).run() == 0
    out_ctrl = capsys.readouterr().out
    assert "--allow-control" in out_ctrl
    assert "--with-terminal" in out_ctrl
    assert "--install-service" in out_ctrl


def test_jtop_action_auto_install_and_upgrade_dry_run(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("factory_test.toolbox._resolve_jtop_target_user", lambda: ("jetson", tmp_path, ""))
    monkeypatch.setattr(
        "factory_test.toolbox._detect_jtop_status",
        lambda home: {
            "installed": False, "bin_path": "", "version": "",
            "venv_dir": home / ".local/share/jtop", "venv_exists": False,
            "service": "未安装", "web_jtop_service": "active",
        },
    )
    args = parse_args(["--action", "jtop", "--dry-run", "--yes"])
    assert Toolbox(args).run() == 0
    out = capsys.readouterr().out
    assert "install_jtop_torun_without_sudo.sh" in out
    assert "usermod -aG jtop jetson" in out

    # When already installed, auto mode switches to official upgrade script.
    monkeypatch.setattr(
        "factory_test.toolbox._detect_jtop_status",
        lambda home: {
            "installed": True, "bin_path": "/usr/local/bin/jtop", "version": "jtop 4.4.0",
            "venv_dir": home / ".local/share/jtop", "venv_exists": True,
            "service": "active", "web_jtop_service": "active",
        },
    )
    assert Toolbox(parse_args(["--action", "jtop", "--dry-run", "--yes"])).run() == 0
    out_up = capsys.readouterr().out
    assert "upgrade-jtop.sh" in out_up


def test_jtop_uninstall_and_root_guard(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("factory_test.toolbox._resolve_jtop_target_user", lambda: ("jetson", tmp_path, ""))
    monkeypatch.setattr(
        "factory_test.toolbox._detect_jtop_status",
        lambda home: {
            "installed": True, "bin_path": "/usr/local/bin/jtop", "version": "jtop 4.4.0",
            "venv_dir": home / ".local/share/jtop", "venv_exists": True,
            "service": "active", "web_jtop_service": "active",
        },
    )
    assert Toolbox(parse_args(["--action", "jtop", "--jtop-mode", "uninstall", "--dry-run", "--yes"])).run() == 0
    out = capsys.readouterr().out
    assert "systemctl disable --now jtop.service" in out
    assert "/usr/local/bin/jtop" in out
    assert "jetson-web-jtop.service 未受影响" in out

    # Pure root without SUDO_USER is cleanly rejected.
    monkeypatch.undo()
    monkeypatch.setattr("factory_test.toolbox.os.geteuid", lambda: 0)
    monkeypatch.delenv("SUDO_USER", raising=False)
    assert Toolbox(parse_args(["--action", "jtop", "--dry-run", "--yes"])).run() == 2
    assert "禁止以纯 root 身份执行" in capsys.readouterr().err
