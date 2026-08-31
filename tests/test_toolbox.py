from pathlib import Path

from factory_test.toolbox import Toolbox, jetpack_major_from, parse_args


def test_toolbox_action_parsing():
    args = parse_args(["--action", "network-test", "--dry-run"])
    assert args.action == "network-test"
    assert args.dry_run is True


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
    assert "--saveEngine=" in output
    assert "--iterations=1" in output


def test_noninteractive_without_action_is_rejected(monkeypatch):
    monkeypatch.setattr("factory_test.toolbox.sys.stdin.isatty", lambda: False)
    assert Toolbox(parse_args([])).run() == 2
