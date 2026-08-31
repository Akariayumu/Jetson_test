from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .command import CommandRunner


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
        if "nvcc" in missing:
            apt_packages.append(str(self.config.get("cuda_package", "nvidia-jetpack")))
        unhandled = [command for command in missing if command not in COMMAND_PACKAGES and command not in {"nvcc", "tegrastats", "nvpmodel", "jetson_clocks"}]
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
            self._ensure_gpu_burn(result)
        result.ok = not result.errors
        return result

    @staticmethod
    def _command_available(command: str) -> bool:
        if shutil.which(command) is not None:
            return True
        # JetPack installs the CUDA toolkit here, but non-login/root shells do
        # not always include this directory in PATH.
        return command == "nvcc" and Path("/usr/local/cuda/bin/nvcc").is_file()

    def required_commands(self, selected_tests: list[str]) -> set[str]:
        required: set[str] = set()
        tests_config = self.config.get("tests", {})
        for name in selected_tests:
            commands = set(TEST_COMMANDS.get(name, set()))
            module = tests_config.get(name, {})
            if name == "gpu_stress":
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
