from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .command import CommandRunner
from factory_test.utils.dla_model import detect_dla_cores, write_dla_stress_onnx


COMMAND_PACKAGES = {
    "dmesg": "util-linux",
    "lspci": "pciutils",
    "lsusb": "usbutils",
    "ethtool": "ethtool",
    "iperf3": "iperf3",
    "nvme": "nvme-cli",
    "fio": "fio",
    "stress-ng": "stress-ng",
    "git": "git",
    "make": "build-essential",
}

TEST_COMMANDS = {
    "dmesg": {"dmesg"},
    "pcie": {"lspci"},
    "usb": {"lsusb"},
    "ethernet": {"ethtool", "iperf3"},
    "nvme": {"nvme"},
    "cpu": {"stress-ng"},
    "memory": {"stress-ng"},
    "gpu_stress": {"tegrastats", "nvpmodel", "jetson_clocks", "git", "make", "nvcc"},
}


@dataclass(slots=True)
class EnvironmentResult:
    ok: bool
    installed_packages: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class EnvironmentPreparer:
    def __init__(self, config: dict[str, Any], commands: CommandRunner):
        self.config = config
        self.commands = commands

    def prepare(self, selected_tests: list[str]) -> EnvironmentResult:
        required = self.required_commands(selected_tests)
        missing = sorted(command for command in required if not self._command_available(command))
        result = EnvironmentResult(ok=True)
        apt_packages = sorted({COMMAND_PACKAGES[command] for command in missing if command in COMMAND_PACKAGES})
        if "nvcc" in missing or "trtexec" in missing:
            package = str(self.config.get("cuda_package", "nvidia-jetpack"))
            if package not in apt_packages:
                apt_packages.append(package)
        unhandled = [
            command for command in missing
            if command not in COMMAND_PACKAGES
            and command not in {"nvcc", "trtexec", "tegrastats", "nvpmodel", "jetson_clocks"}
        ]
        jetson_missing = [command for command in missing if command in {"tegrastats", "nvpmodel", "jetson_clocks"}]
        if unhandled:
            result.errors.append(f"no installer mapping for: {', '.join(unhandled)}")
        if jetson_missing:
            # These are supplied by Jetson Linux/BSP, and nvidia-jetpack is the
            # supported package path when the CUDA stack is incomplete.
            package = str(self.config.get("cuda_package", "nvidia-jetpack"))
            if package not in apt_packages:
                apt_packages.append(package)
        if apt_packages:
            if os.geteuid() != 0:
                result.errors.append(f"root privileges required to install: {', '.join(apt_packages)}")
            elif not self.config.get("auto_install", True):
                result.errors.append(f"missing packages: {', '.join(apt_packages)}")
            else:
                self._apt_install(sorted(set(apt_packages)), result)
        if "gpu_stress" in selected_tests and not result.errors:
            self._ensure_gpu_stress_assets(result)
        result.ok = not result.errors
        return result

    @staticmethod
    def _find_trtexec() -> Path | None:
        if found := shutil.which("trtexec"):
            return Path(found)
        for candidate in (
            Path("/usr/src/tensorrt/bin/trtexec"),
            Path("/usr/local/tensorrt/bin/trtexec"),
            Path("/opt/nvidia/tensorrt/bin/trtexec"),
        ):
            if candidate.is_file():
                return candidate
        return None

    @staticmethod
    def _find_nvcc() -> Path | None:
        if found := shutil.which("nvcc"):
            return Path(found)
        for candidate in (
            Path("/usr/local/cuda/bin/nvcc"),
            Path("/usr/local/cuda-13/bin/nvcc"),
            Path("/usr/local/cuda-13.2/bin/nvcc"),
            Path("/usr/bin/nvcc"),
        ):
            if candidate.is_file():
                return candidate
        try:
            for candidate in sorted(Path("/usr/local").glob("cuda-*/bin/nvcc"), reverse=True):
                if candidate.is_file():
                    return candidate
        except OSError:
            pass
        return None

    @classmethod
    def _command_available(cls, command: str) -> bool:
        if shutil.which(command) is not None:
            return True
        # JetPack installs the CUDA toolkit under /usr/local/cuda*/bin, which
        # non-login and root/sudo shells do not always include in PATH.
        if command == "nvcc":
            return cls._find_nvcc() is not None
        if command == "trtexec":
            return cls._find_trtexec() is not None
        return False

    @classmethod
    def _cuda_build_env(cls) -> dict[str, str]:
        env = os.environ.copy()
        nvcc = cls._find_nvcc()
        if nvcc is not None:
            cuda_bin = str(nvcc.parent)
            path_entries = [entry for entry in env.get("PATH", "").split(os.pathsep) if entry]
            if cuda_bin not in path_entries:
                env["PATH"] = os.pathsep.join([cuda_bin, *path_entries]) if path_entries else cuda_bin
            cuda_root = nvcc.parent.parent
            if cuda_root.name.startswith("cuda"):
                env.setdefault("CUDAPATH", str(cuda_root))
        return env

    def required_commands(self, selected_tests: list[str]) -> set[str]:
        required: set[str] = set()
        tests_config = self.config.get("tests", {})
        for name in selected_tests:
            commands = set(TEST_COMMANDS.get(name, set()))
            module = tests_config.get(name, {})
            if name == "gpu_stress":
                backend = str(module.get("backend", "gpu_burn")).strip().lower()
                if backend == "gpu_gemm":
                    commands.difference_update({"git", "make"})
                    executable = Path(str(module.get("executable", "/opt/jetson-factory-stress/gpu_gemm_burn"))).expanduser()
                    if executable.is_file() and os.access(executable, os.X_OK):
                        commands.discard("nvcc")
                    dla_mode = str(module.get("dla_stress", "auto")).strip().lower()
                    if dla_mode not in {"false", "0", "off", "disabled"} and detect_dla_cores() > 0:
                        commands.add("trtexec")
                else:
                    executable = Path(str(module.get("executable", "/opt/jetson-gpu-burn/gpu_burn"))).expanduser()
                    if executable.is_file() and os.access(executable, os.X_OK) and self._gpu_burn_kernel(executable.parent):
                        commands.difference_update({"git", "make", "nvcc"})
                if module.get("cpu_stress", False):
                    commands.add("stress-ng")
            if name == "ethernet" and not any(item.get("server") for item in module.get("interfaces", [])):
                commands.discard("iperf3")
            if name in {"usb", "nvme"}:
                entries = module.get("ports", []) if name == "usb" else module.get("devices", [])
                if any(item.get("fio", {}).get("enabled", False) for item in entries):
                    commands.add("fio")
            required.update(commands)
        return required

    def _apt_install(self, packages: list[str], result: EnvironmentResult) -> None:
        print("\n[环境准备 1/2] 更新软件源（将实时显示下载速度）")
        update = self._install_command(["apt-get", "update"], timeout=int(self.config.get("apt_update_timeout", 300)))
        if update.returncode != 0:
            detail = update.stderr.strip() or update.stdout.strip()
            result.errors.append(f"apt-get update failed: {detail}")
            return
        print(f"\n[环境准备 2/2] 安装 {len(packages)} 个软件包：{', '.join(packages)}")
        install = self._install_command(
            ["apt-get", "install", "-y", "--show-progress", "--no-install-recommends", *packages],
            timeout=int(self.config.get("apt_install_timeout", 3600)),
        )
        if install.returncode != 0:
            detail = install.stderr.strip() or install.stdout.strip()
            result.errors.append(f"apt-get install failed: {detail}")
            return
        result.installed_packages.extend(packages)
        result.actions.append(f"installed packages: {', '.join(packages)}")

    def _install_command(self, cmd: list[str], timeout: int):
        if sys.stdout.isatty() and hasattr(self.commands, "run_live"):
            return self.commands.run_live(cmd, timeout=timeout)
        return self.commands.run(cmd, timeout=timeout)

    def _ensure_gpu_stress_assets(self, result: EnvironmentResult) -> None:
        gpu_config = self.config.get("tests", {}).get("gpu_stress", {})
        backend = str(gpu_config.get("backend", "gpu_burn")).strip().lower()
        if backend == "gpu_gemm":
            self._ensure_gpu_gemm_burn(result, gpu_config)
            if not result.errors:
                self._ensure_dla_engines(result, gpu_config)
            return
        self._ensure_gpu_burn(result)

    def _ensure_gpu_gemm_burn(self, result: EnvironmentResult, gpu_config: dict[str, Any]) -> None:
        executable = Path(str(gpu_config.get("executable", "/opt/jetson-factory-stress/gpu_gemm_burn"))).expanduser()
        project_root = Path(__file__).resolve().parent.parent.parent
        source = Path(str(gpu_config.get(
            "gemm_source",
            project_root / "examples" / "gpu_gemm_burn" / "gpu_gemm_burn.cu",
        ))).expanduser()
        if executable.is_file() and os.access(executable, os.X_OK):
            if not source.is_file() or executable.stat().st_mtime >= source.stat().st_mtime:
                return
        if not source.is_file():
            result.errors.append(f"gpu_gemm_burn source not found: {source}")
            return
        if os.geteuid() != 0 and str(executable).startswith(("/opt/", "/usr/")):
            result.errors.append(f"root privileges required to build {executable}")
            return
        nvcc = self._find_nvcc()
        if nvcc is None:
            result.errors.append("nvcc not found; cannot build gpu_gemm_burn")
            return
        compute = str(self.config.get("gpu_burn_compute", "87")).replace(".", "")
        if not compute.isdigit():
            result.errors.append(f"invalid gpu_burn_compute: {compute!r}")
            return
        executable.parent.mkdir(parents=True, exist_ok=True)
        print(f"正在本地编译内置 Tensor Core 烤机程序 (sm_{compute}): {executable}")
        build = self.commands.run(
            [str(nvcc), "-O3", f"-arch=sm_{compute}", str(source), "-lcublas", "-o", str(executable)],
            env=self._cuda_build_env(),
            timeout=600,
        )
        if build.returncode != 0 or not executable.is_file():
            detail = build.stderr.strip() or build.stdout.strip() or f"exit {build.returncode}"
            result.errors.append(f"gpu_gemm_burn build failed: {detail}")
            return
        executable.chmod(0o755)
        result.actions.append(f"built gpu_gemm_burn (sm_{compute}) at {executable}")

    def _ensure_dla_engines(self, result: EnvironmentResult, gpu_config: dict[str, Any]) -> None:
        dla_mode = str(gpu_config.get("dla_stress", "auto")).strip().lower()
        if dla_mode in {"false", "0", "off", "disabled"}:
            return
        dla_cores = detect_dla_cores()
        if dla_cores <= 0:
            return
        trtexec = self._find_trtexec()
        if trtexec is None:
            result.errors.append("trtexec not found; cannot build DLA stress engines")
            return
        engine_dir = Path(str(gpu_config.get("dla_engine_dir", "/opt/jetson-factory-stress/engines"))).expanduser()
        if os.geteuid() != 0 and str(engine_dir).startswith(("/opt/", "/usr/")):
            result.errors.append(f"root privileges required to build DLA engines in {engine_dir}")
            return
        trt_tag = self._tensorrt_version_tag(trtexec)
        target_engines = [engine_dir / f"dla{core}_{trt_tag}_fp16.engine" for core in range(dla_cores)]
        if all(path.is_file() and path.stat().st_size > 0 for path in target_engines):
            return
        engine_dir.mkdir(parents=True, exist_ok=True)
        onnx_path = engine_dir / "dla_stress_fp16.onnx"
        write_dla_stress_onnx(
            onnx_path,
            batch=int(gpu_config.get("dla_batch_size", 8)),
        )
        help_res = self.commands.run([str(trtexec), "--help"], timeout=15)
        supports_fp16 = bool(re.search(r"(?:^|\s)--fp16(?:\s|$|=)", help_res.stdout))
        for core, engine_path in enumerate(target_engines):
            if engine_path.is_file() and engine_path.stat().st_size > 0:
                continue
            print(f"正在构建 DLA{core} 原生 FP16 烤机引擎: {engine_path}")
            cmd = [
                str(trtexec),
                f"--onnx={onnx_path}",
                f"--useDLACore={core}",
                "--allowGPUFallback",
                *(["--fp16"] if supports_fp16 else []),
                f"--saveEngine={engine_path}",
                "--skipInference",
            ]
            built = self.commands.run(cmd, timeout=600)
            if built.returncode != 0 or not engine_path.is_file():
                detail = built.stderr.strip() or built.stdout.strip() or f"exit {built.returncode}"
                result.errors.append(f"DLA{core} engine build failed: {detail}")
                return
        result.actions.append(f"built {dla_cores} NVDLA FP16 stress engine(s) in {engine_dir}")

    def _tensorrt_version_tag(self, trtexec: Path) -> str:
        for pkg in ("tensorrt", "libnvinfer11", "libnvinfer10", "libnvinfer8"):
            res = self.commands.run(["dpkg-query", "-W", "-f=${Version}", pkg], timeout=10)
            if res.returncode == 0 and res.stdout.strip():
                match = re.match(r"([0-9]+\.[0-9]+\.[0-9]+)", res.stdout.strip())
                if match:
                    return f"trt{match.group(1)}"
        return "trt"

    def _ensure_gpu_burn(self, result: EnvironmentResult) -> None:
        gpu_config = self.config.get("tests", {}).get("gpu_stress", {})
        executable = Path(str(gpu_config.get("executable", "/opt/jetson-gpu-burn/gpu_burn"))).expanduser()
        if executable.is_file() and os.access(executable, os.X_OK) and self._gpu_burn_kernel(executable.parent):
            return
        if os.geteuid() != 0:
            result.errors.append("root privileges required to install gpu_burn")
            return
        repository = str(self.config.get("gpu_burn_repository", "https://github.com/wilicc/gpu-burn.git"))
        revision = str(self.config.get("gpu_burn_revision", "master"))
        compute = str(self.config.get("gpu_burn_compute", "87")).replace(".", "")
        if not compute.isdigit():
            result.errors.append(f"invalid gpu_burn_compute: {compute!r}")
            return
        source = Path(str(self.config.get("gpu_burn_source_dir", "/opt/src/gpu-burn")))
        source.parent.mkdir(parents=True, exist_ok=True)
        if not (source / ".git").is_dir():
            clone = self.commands.run(["git", "clone", repository, str(source)], timeout=300)
            if clone.returncode != 0:
                result.errors.append(f"gpu_burn clone failed: {clone.stderr.strip()}")
                return
        fetch = self.commands.run(["git", "fetch", "--tags", "origin", revision], cwd=source, timeout=300)
        checkout = self.commands.run(["git", "checkout", "--detach", "FETCH_HEAD"], cwd=source, timeout=60)
        if fetch.returncode != 0 or checkout.returncode != 0:
            result.errors.append(f"gpu_burn revision checkout failed: {(fetch.stderr + checkout.stderr).strip()}")
            return
        try:
            patched = self._configure_gpu_burn_compute(source / "Makefile", compute)
        except OSError as exc:
            result.errors.append(f"gpu_burn Makefile update failed: {exc}")
            return
        build = self.commands.run(["make", "clean"], cwd=source, timeout=60)
        if build.returncode not in {0, 2}:
            result.errors.append(f"gpu_burn clean failed: {build.stderr.strip()}")
            return
        # New gpu-burn versions accept COMPUTE directly.  The Jetson fork used
        # by this project predates that option, so its hard-coded compute_50 is
        # updated above before invoking make.  Passing COMPUTE remains useful
        # (and harmless) when the configured repository is switched upstream.
        build = self.commands.run(
            ["make", f"-j{max(1, os.cpu_count() or 1)}", f"COMPUTE={compute}"],
            cwd=source,
            env=self._cuda_build_env(),
            timeout=1800,
        )
        kernel = self._gpu_burn_kernel(source)
        if build.returncode != 0 or not (source / "gpu_burn").is_file() or kernel is None:
            result.errors.append(f"gpu_burn build failed: {build.stderr.strip()}")
            return
        executable.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / "gpu_burn", executable)
        installed_kernel = executable.parent / kernel.name
        shutil.copy2(kernel, installed_kernel)
        executable.chmod(0o755)
        installed_kernel.chmod(0o644)
        compatibility = " (patched legacy Makefile)" if patched else ""
        result.actions.append(f"built gpu_burn for compute_{compute}{compatibility} and installed it at {executable}")

    @staticmethod
    def _gpu_burn_kernel(directory: Path) -> Path | None:
        for name in ("compare.fatbin", "compare.ptx"):
            candidate = directory / name
            if candidate.is_file():
                return candidate
        return None

    @staticmethod
    def _configure_gpu_burn_compute(makefile: Path, compute: str) -> bool:
        """Make the legacy Jetson gpu-burn fork build on modern CUDA.

        anseeto/jetson-gpu-burn hard-codes compute_50, which CUDA 12 no longer
        supports.  Current upstream releases expose a COMPUTE make variable;
        those need no source edit and are handled by the make invocation.
        """
        content = makefile.read_text(encoding="utf-8")
        if re.search(r"(?:^|\s)COMPUTE\s*\?=", content, flags=re.MULTILINE):
            return False
        updated, count = re.subn(r"(?<=-arch=compute_)\d+", compute, content)
        if count == 0:
            return False
        makefile.write_text(updated, encoding="utf-8")
        return True
