from factory_test.core.environment import EnvironmentPreparer


class DummyCommands:
    pass


def test_required_commands_are_selected_from_workload():
    config = {
        "tests": {
            "ethernet": {"interfaces": [{"name": "eth0"}]},
            "nvme": {"devices": [{"fio": {"enabled": True}}]},
        }
    }
    preparer = EnvironmentPreparer(config, DummyCommands())
    assert preparer.required_commands(["ethernet"]) == {"ethtool"}
    assert preparer.required_commands(["nvme"]) == {"nvme", "fio"}


def test_iperf_is_required_when_server_is_configured():
    config = {"tests": {"ethernet": {"interfaces": [{"name": "eth0", "server": "192.0.2.1"}]}}}
    assert EnvironmentPreparer(config, DummyCommands()).required_commands(["ethernet"]) == {"ethtool", "iperf3"}


def test_missing_package_without_root_reports_error(monkeypatch):
    monkeypatch.setattr("factory_test.core.environment.shutil.which", lambda command: None if command == "lspci" else f"/usr/bin/{command}")
    monkeypatch.setattr("factory_test.core.environment.os.geteuid", lambda: 1000)
    preparer = EnvironmentPreparer({"auto_install": True, "tests": {"pcie": {}}}, DummyCommands())
    result = preparer.prepare(["pcie"])
    assert result.ok is False
    assert "root privileges" in result.errors[0]


def test_complete_environment_needs_no_actions(monkeypatch):
    monkeypatch.setattr("factory_test.core.environment.shutil.which", lambda command: f"/usr/bin/{command}")
    preparer = EnvironmentPreparer({"tests": {"system": {}}}, DummyCommands())
    result = preparer.prepare(["system"])
    assert result.ok is True
    assert result.actions == []


def test_nvcc_in_standard_jetpack_location_is_detected(monkeypatch):
    monkeypatch.setattr("factory_test.core.environment.shutil.which", lambda command: None)
    real_is_file = __import__("pathlib").Path.is_file
    monkeypatch.setattr(
        "factory_test.core.environment.Path.is_file",
        lambda path: str(path) == "/usr/local/cuda/bin/nvcc" or real_is_file(path),
    )

    assert EnvironmentPreparer._command_available("nvcc") is True
    assert EnvironmentPreparer._command_available("lspci") is False


def test_installed_gpu_burn_does_not_require_build_toolchain(tmp_path):
    executable = tmp_path / "gpu_burn"
    executable.write_text("", encoding="utf-8")
    executable.chmod(0o755)
    (tmp_path / "compare.ptx").write_text("", encoding="utf-8")
    config = {"tests": {"gpu_stress": {"executable": str(executable)}}}
    required = EnvironmentPreparer(config, DummyCommands()).required_commands(["gpu_stress"])
    assert "nvcc" not in required
    assert "git" not in required
    assert "tegrastats" in required


def test_installed_current_gpu_burn_fatbin_does_not_require_build_toolchain(tmp_path):
    executable = tmp_path / "gpu_burn"
    executable.write_text("", encoding="utf-8")
    executable.chmod(0o755)
    (tmp_path / "compare.fatbin").write_text("", encoding="utf-8")
    config = {"tests": {"gpu_stress": {"executable": str(executable)}}}

    required = EnvironmentPreparer(config, DummyCommands()).required_commands(["gpu_stress"])

    assert "nvcc" not in required
    assert "git" not in required


def test_legacy_gpu_burn_makefile_is_patched_for_orin(tmp_path):
    makefile = tmp_path / "Makefile"
    makefile.write_text("nvcc -arch=compute_50 -ptx compare.cu -o compare.ptx\n", encoding="utf-8")

    patched = EnvironmentPreparer._configure_gpu_burn_compute(makefile, "87")

    assert patched is True
    assert "-arch=compute_87" in makefile.read_text(encoding="utf-8")
    assert "compute_50" not in makefile.read_text(encoding="utf-8")


def test_current_gpu_burn_makefile_uses_compute_parameter_without_patch(tmp_path):
    makefile = tmp_path / "Makefile"
    original = "COMPUTE ?= 75\nnvcc -arch=compute_${COMPUTE}\n"
    makefile.write_text(original, encoding="utf-8")

    patched = EnvironmentPreparer._configure_gpu_burn_compute(makefile, "87")

    assert patched is False
    assert makefile.read_text(encoding="utf-8") == original


def test_dual_stress_requires_stress_ng():
    config = {"tests": {"gpu_stress": {"cpu_stress": True}}}
    required = EnvironmentPreparer(config, DummyCommands()).required_commands(["gpu_stress"])

    assert "stress-ng" in required
    assert "tegrastats" in required


def test_cuda13_nvcc_location_is_detected_and_added_to_build_env(monkeypatch):
    monkeypatch.setattr("factory_test.core.environment.shutil.which", lambda command: None)
    monkeypatch.setattr(
        "factory_test.core.environment.Path.is_file",
        lambda path: str(path) == "/usr/local/cuda-13.2/bin/nvcc",
    )
    monkeypatch.setenv("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
    monkeypatch.delenv("CUDAPATH", raising=False)

    assert EnvironmentPreparer._command_available("nvcc") is True
    env = EnvironmentPreparer._cuda_build_env()
    assert env["PATH"].startswith("/usr/local/cuda-13.2/bin:")
    assert env["CUDAPATH"] == "/usr/local/cuda-13.2"


def test_gpu_gemm_backend_skips_git_make_and_adapts_dla_by_hardware(monkeypatch, tmp_path):
    config = {
        "tests": {
            "gpu_stress": {
                "backend": "gpu_gemm",
                "executable": str(tmp_path / "missing_gemm"),
                "cpu_stress": True,
                "dla_stress": "auto",
            }
        }
    }
    monkeypatch.setattr("factory_test.core.environment.detect_dla_cores", lambda: 2)
    req_nx = EnvironmentPreparer(config, DummyCommands()).required_commands(["gpu_stress"])
    assert "git" not in req_nx
    assert "make" not in req_nx
    assert "nvcc" in req_nx
    assert "trtexec" in req_nx
    assert "stress-ng" in req_nx

    monkeypatch.setattr("factory_test.core.environment.detect_dla_cores", lambda: 0)
    req_nano = EnvironmentPreparer(config, DummyCommands()).required_commands(["gpu_stress"])
    assert "trtexec" not in req_nano
    assert "nvcc" in req_nano
