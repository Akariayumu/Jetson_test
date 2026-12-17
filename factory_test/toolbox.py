from __future__ import annotations

import argparse
import hashlib
import json
import os
import pwd
import shutil
import subprocess
import sys
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Callable, Sequence


BASE_PACKAGES = [
    "nvidia-jetpack",
    "build-essential", "cmake", "ninja-build", "pkg-config", "git", "curl", "wget",
    "python3-dev", "python3-pip", "python3-venv", "libopenblas-dev", "libopencv-dev",
    "v4l-utils", "usbutils", "pciutils", "ethtool", "iperf3", "nvme-cli", "fio",
    "stress-ng", "lm-sensors", "htop", "jq", "iproute2", "iputils-ping", "ca-certificates",
]

MENU = (
    ("1", "查看 Jetson / JetPack / CUDA 信息", "info"),
    ("2", "切换 Ubuntu 软件源（保留 NVIDIA 源）", "mirror"),
    ("3", "安装基础开发和诊断环境", "base"),
    ("4", "创建 YOLO Python 虚拟环境（自动识别 JetPack）", "yolo-python"),
    ("5", "创建 YOLO C++ / TensorRT 环境", "yolo-cpp"),
    ("6", "运行满载烤机并记录温度曲线（NX自动含双DLA，可选解锁峰值电流）", "basic-test"),
    ("7", "局域网 Web Jtop（可选安装：监控 / 控制 / Web 终端，默认端口 1234）", "web-jtop"),
    ("8", "设备树配置（USB3.2 / UARTB / GMSL2 一键切换与回滚）", "dtb"),
    ("9", "安装/升级/卸载原版 jtop（jetson-stats 官方脚本）", "jtop"),
    ("0", "退出", "exit"),
)

JTOP_INSTALL_URLS = (
    "https://github.com/rbonghi/jetson_stats/raw/master/scripts/install_jtop_torun_without_sudo.sh",
    "https://raw.githubusercontent.com/rbonghi/jetson_stats/master/scripts/install_jtop_torun_without_sudo.sh",
)
JTOP_UPGRADE_URLS = (
    "https://github.com/rbonghi/jetson_stats/raw/master/scripts/upgrade-jtop.sh",
    "https://raw.githubusercontent.com/rbonghi/jetson_stats/master/scripts/upgrade-jtop.sh",
)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Jetson 配置、演示与产测工具箱")
    parser.add_argument("--action", choices=[item[2] for item in MENU if item[2] != "exit"])
    parser.add_argument("--workspace", default="~/jetson-workspace", help="YOLO 工作区")
    parser.add_argument("--config", default="configs/default.yaml", help="产测配置")
    parser.add_argument("--mirror", choices=["official", "ustc", "tuna"], help="Ubuntu 软件源")
    parser.add_argument("--python-index", choices=["official", "tuna", "aliyun"], default="official", help="Python 包索引")
    parser.add_argument("--dry-run", action="store_true", help="只显示将执行的命令")
    parser.add_argument("--yes", action="store_true", help="跳过普通确认（危险操作除外）")
    parser.add_argument("--duration-minutes", type=int, help="压力测试时间（分钟，默认 10）")
    parser.add_argument("--unlock-peak-current", action="store_true", help="满载烤机时可选解锁峰值电流测最大功耗（结束自动恢复）")
    parser.add_argument("--no-dla", action="store_true", help="跳过 DLA 压测（默认 Orin NX/AGX 自动开启、Orin Nano 自动跳过）")
    parser.add_argument("--cuda-arch", default="87", help="YOLO C++ CUDA 架构，Orin 默认为 87")
    parser.add_argument("--web-host", default="0.0.0.0", help="Web Jtop 监听地址（默认 0.0.0.0）")
    parser.add_argument("--web-port", type=int, default=1234, help="Web Jtop 监听端口（默认 1234）")
    parser.add_argument("--web-interval", type=float, default=1.0, help="Web Jtop 采样周期秒数（默认 1.0）")
    parser.add_argument("--web-control", action="store_true", help="Web Jtop 启用功耗/风扇/锁频控制（需 sudo）")
    parser.add_argument("--web-terminal", action="store_true", help="Web Jtop 启用内嵌 ttyd Web 终端")
    parser.add_argument("--web-terminal-auth", help="Web 终端 Basic Auth 凭据（user:pass）")
    parser.add_argument("--web-token", help="Web Jtop 控制接口可选访问令牌")
    parser.add_argument("--install-web-service", action="store_true", help="安装并启动 Web Jtop systemd 开机自启")
    parser.add_argument("--uninstall-web-service", action="store_true", help="卸载 Web Jtop systemd 开机自启")
    parser.add_argument("--dtb-profile", choices=["usb", "usb-uartb"], help="从 board_dts 自动匹配并应用载板配置（usb 或 usb-uartb）")
    parser.add_argument("--dtb-file", help="指定本地自定义 .dtb 文件路径")
    parser.add_argument("--dtb-overlay", action="append", default=[], help="叠加一个或多个 .dtbo 文件路径（可重复传入）")
    parser.add_argument("--dtb-clear-overlays", action="store_true", help="不继承现有 OVERLAYS（仅使用本次显式传入的 --dtb-overlay）")
    parser.add_argument("--dtb-repo-dir", help="离线使用本地 board_dts 目录路径")
    parser.add_argument("--dtb-refresh", action="store_true", help="忽略本地缓存，重新从 GitHub board_dts 下载最新 DTB")
    parser.add_argument("--dtb-rollback", choices=["latest", "primary"], help="回滚 extlinux.conf（latest=最近备份，primary=原厂默认）")
    parser.add_argument("--dtb-force", action="store_true", help="忽略模组 SKU compatible 不匹配校验（高风险）")
    parser.add_argument("--jtop-mode", choices=["auto", "install", "upgrade", "uninstall"], help="原版 jtop 操作模式（auto=未装则安装/已装则升级）")
    parser.add_argument("--jtop-ref", help="可选覆盖 jetson-stats 安装源（默认上游 git master）")
    parser.add_argument("--internal-switch-mirror", choices=["official", "ustc", "tuna"], help=argparse.SUPPRESS)
    return parser.parse_args(argv)


class Toolbox:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.workspace = Path(args.workspace).expanduser().resolve()
        self.project_root = Path(__file__).resolve().parent.parent

    def run(self) -> int:
        if self.args.internal_switch_mirror:
            return switch_ubuntu_mirror(self.args.internal_switch_mirror)
        if self.args.action:
            return self.dispatch(self.args.action)
        if not sys.stdin.isatty():
            print("jetson-toolbox: 非交互模式请使用 --action", file=sys.stderr)
            return 2
        self.preflight()
        while True:
            self._print_menu()
            try:
                choice = input("请选择 [0-9]: ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                return 0
            mapping = {number: action for number, _, action in MENU}
            action = mapping.get(choice)
            if action == "exit":
                return 0
            if not action:
                print("无效选项，请重新输入。")
                continue
            rc = self.dispatch(action)
            print(f"\n操作{'完成' if rc == 0 else '失败'}（退出码 {rc}）\n")

    def dispatch(self, action: str) -> int:
        handlers: dict[str, Callable[[], int]] = {
            "info": self.system_info,
            "mirror": self.configure_mirror,
            "base": self.install_base,
            "yolo-python": self.setup_yolo_python,
            "yolo-cpp": self.setup_yolo_cpp,
            "basic-test": self.basic_test,
            "web-jtop": self.run_web_jtop,
            "dtb": self.manage_dtb,
            "jtop": self.manage_jtop,
        }
        return handlers[action]()

    @staticmethod
    def _print_menu() -> None:
        print("\n========================================")
        print(" Jetson 配置、YOLO 演示与硬件测试工具箱")
        print("========================================")
        for number, label, _ in MENU:
            print(f" {number}. {label}")
        print("========================================")

    def _run(
        self,
        command: list[str],
        *,
        sudo: bool = False,
        timeout: int | None = None,
        cwd: Path | None = None,
        env: dict[str, str] | None = None,
    ) -> int:
        cmd = (["sudo"] if sudo and os.geteuid() != 0 else []) + command
        print("+", subprocess.list2cmdline(cmd))
        if self.args.dry_run:
            return 0
        try:
            return subprocess.run(cmd, check=False, timeout=timeout, cwd=cwd, env=env).returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"执行失败: {exc}", file=sys.stderr)
            return 1

    def _confirm(self, prompt: str) -> bool:
        if self.args.yes:
            return True
        try:
            return input(f"{prompt} [y/N] ").strip().lower() in {"y", "yes"}
        except EOFError:
            return False

    def preflight(self) -> None:
        """Show a read-only readiness snapshot without blocking menu actions."""
        checks: list[tuple[str, str, str]] = []
        checks.append((
            "管理权限",
            "PASS" if os.geteuid() == 0 or shutil.which("sudo") else "WARN",
            "当前为 root" if os.geteuid() == 0 else ("sudo 可用" if shutil.which("sudo") else "未找到 sudo"),
        ))
        online = _capture(["curl", "-sS", "-o", "/dev/null", "-w", "online", "--connect-timeout", "3", "https://github.com"])
        checks.append(("网络连接", "PASS" if online == "online" else "WARN", "GitHub 可访问" if online == "online" else "当前不可访问 GitHub"))
        disk = shutil.disk_usage(str(self.project_root))
        disk_ok = disk.free >= 5 * 1024**3
        checks.append(("磁盘空间", "PASS" if disk_ok else "WARN", f"可用 {_human_bytes(disk.free)}" + ("" if disk_ok else "（建议至少 5 GiB）")))
        jetpack_major = detect_jetpack_major()
        checks.append((
            "JetPack/L4T", "PASS" if jetpack_major in {6, 7} else "WARN",
            f"JetPack {jetpack_major}" if jetpack_major else "未识别受支持版本",
        ))
        nvcc = self._find_nvcc()
        checks.append(("CUDA/NVCC", "PASS" if nvcc else "WARN", nvcc or "未找到 nvcc"))
        tensorrt_ok = self._find_trtexec() is not None and Path("/usr/include/aarch64-linux-gnu/NvInfer.h").is_file()
        checks.append(("TensorRT", "PASS" if tensorrt_ok else "WARN", "运行时和开发文件可用" if tensorrt_ok else "trtexec 或 NvInfer.h 缺失"))
        power_missing = [name for name in ("nvpmodel", "jetson_clocks", "tegrastats") if shutil.which(name) is None]
        checks.append(("功耗/监控", "PASS" if not power_missing else "WARN", "工具齐全" if not power_missing else "缺少 " + ", ".join(power_missing)))
        gemm_burn = Path("/opt/jetson-factory-stress/gpu_gemm_burn")
        legacy_burn = Path("/opt/jetson-gpu-burn/gpu_burn")
        gpu_ready = gemm_burn.is_file() or legacy_burn.is_file() or (self._find_nvcc() is not None)
        stress_missing = [name for name, available in (("GPU烤机/NVCC", gpu_ready), ("stress-ng", shutil.which("stress-ng") is not None)) if not available]
        checks.append(("压力测试", "PASS" if not stress_missing else "WARN", "工具齐全" if not stress_missing else "缺少 " + ", ".join(stress_missing)))
        print("\n" + _format_preflight(checks))

    def system_info(self) -> int:
        if self.args.dry_run:
            print("预演：读取设备树、JetPack/L4T、CUDA/TensorRT、功耗模式和系统资源。")
            return 0
        model = _read_text(Path("/proc/device-tree/model")).replace("\0", "") or "未检测到"
        serial = _read_text(Path("/proc/device-tree/serial-number")).replace("\0", "") or "未提供"
        release = _read_text(Path("/etc/nv_tegra_release"))
        l4t_release = _first_match(release, r"#\s*(R\d+).*?REVISION:\s*([^,]+)", join=" ")
        jetpack = _package_version("nvidia-jetpack")
        l4t = _package_version("nvidia-l4t-core")
        tensorrt = _detect_tensorrt_version()
        nvcc = self._find_nvcc()
        nvcc_output = _capture([nvcc, "--version"]) if nvcc else ""
        cuda = _first_match(nvcc_output, r"release\s+([0-9.]+)") or "未检测到"
        nvcc_build = _first_match(nvcc_output, r"V([0-9.]+)") or "未检测到"
        uname = _capture(["uname", "-srmo"]) or "未检测到"
        power_lines = _capture(["nvpmodel", "-q"]).splitlines()
        power_mode = next((line.removeprefix("NV Power Mode:").strip() for line in power_lines if "NV Power Mode:" in line), "未检测到")
        disk = shutil.disk_usage("/")
        sections = [
            ("设备", [("型号", model), ("序列号", serial), ("内核", uname), ("CPU 核心", str(os.cpu_count() or "未知"))]),
            ("NVIDIA 软件栈", [
                ("JetPack", jetpack or "未安装"), ("L4T", l4t or l4t_release or "未检测到"),
                ("CUDA", cuda), ("NVCC", nvcc_build), ("TensorRT", tensorrt or "未安装"),
            ]),
            ("运行状态", [
                ("功耗模式", power_mode), ("内存", _memory_summary()),
                ("根分区", f"{_human_bytes(disk.used)} / {_human_bytes(disk.total)}（{disk.used / disk.total:.0%}）"),
            ]),
        ]
        print(_format_info_panel("NVIDIA JETSON 系统信息", sections))
        return 0

    def configure_mirror(self) -> int:
        mirror = self.args.mirror
        if mirror is None:
            print("1. Ubuntu 官方源\n2. 中科大 USTC\n3. 清华 TUNA")
            mirror = {"1": "official", "2": "ustc", "3": "tuna"}.get(input("请选择软件源 [1-3]: ").strip())
        if mirror is None:
            print("未选择有效软件源。", file=sys.stderr)
            return 2
        if not self._confirm("将备份并修改 Ubuntu apt 源，NVIDIA Jetson 源保持不变，继续吗？"):
            return 0
        command = [sys.executable, "-m", "factory_test.toolbox", "--internal-switch-mirror", mirror]
        rc = self._run(command, sudo=True)
        return rc or self._run(["apt-get", "update"], sudo=True, timeout=600)

    def install_base(self) -> int:
        if not self._confirm("安装 Jetson 基础开发、诊断和压测软件包？"):
            return 0
        return self._install_base_packages()

    def _install_base_packages(self) -> int:
        rc = self._run(["apt-get", "update"], sudo=True, timeout=600)
        if rc:
            return rc
        return self._run(
            ["apt-get", "install", "-y", "--no-install-recommends", *BASE_PACKAGES],
            sudo=True,
            timeout=3600,
        )

    def setup_yolo_python(self) -> int:
        jetpack = detect_jetpack_major()
        if jetpack == 6:
            print("检测到 JetPack 6：当前版本暂不自动配置 Python YOLO 环境。")
            print("未执行 pip/venv 操作，不会覆盖 NVIDIA CUDA 版 PyTorch。")
            return 0
        if jetpack != 7:
            print("无法确认当前系统为 JetPack 7，已停止安装。", file=sys.stderr)
            return 3

        index_name = self.args.python_index
        if sys.stdin.isatty() and self.args.python_index == "official" and not self.args.yes:
            print("1. PyPI 官方源（推荐，CUDA wheel 最及时）\n2. 清华 TUNA\n3. 阿里云")
            selected = input("请选择 Python 软件源 [1]: ").strip() or "1"
            index_name = {"1": "official", "2": "tuna", "3": "aliyun"}.get(selected, "")
            if not index_name:
                print("未选择有效 Python 软件源。", file=sys.stderr)
                return 2
        index = PYTHON_INDEXES[index_name]
        target = self.workspace / "yolo-python"
        venv = target / ".venv"
        if not self.args.dry_run:
            target.mkdir(parents=True, exist_ok=True)
        print(f"检测到 JetPack 7，使用 {index_name} 创建环境: {target}")
        python = str(venv / "bin" / "python")
        verification = (
            "import torch, ultralytics; "
            "assert torch.cuda.is_available(), 'PyTorch CUDA is unavailable'; "
            "x=torch.ones(1, device='cuda'); torch.cuda.synchronize(); "
            "print('existing environment OK:', torch.__version__, torch.version.cuda, "
            "torch.cuda.get_device_name(0), ultralytics.__version__)"
        )
        if Path(python).is_file() and not self.args.dry_run:
            print("检测到已有虚拟环境，正在验证 Python 包与 CUDA...")
            if self._run([python, "-c", verification], timeout=120) == 0:
                print("已有环境验证通过，跳过重复安装。")
                return self._run_yolov8_demo(target, Path(python))
            print("已有环境不完整或 CUDA 不可用，将自动修复。")
        rc = self._run(["python3", "-m", "venv", str(venv)])
        if rc:
            return rc
        uv = str(venv / "bin" / "uv")
        rc = self._run([python, "-m", "pip", "install", "--upgrade", "uv", "--index-url", index], timeout=900)
        if rc:
            return rc
        rc = self._run([
            uv, "pip", "install", "--python", python, "--default-index", index,
            "torch", "torchvision", "ultralytics",
        ], timeout=3600)
        if rc:
            return rc
        rc = self._run([python, "-c", verification], timeout=120)
        if rc:
            print("环境安装完成但 CUDA 验证失败，不能作为可用的 YOLO GPU 环境。", file=sys.stderr)
            return 4
        if self.args.dry_run:
            print("预演完成：未创建环境，也未执行 CUDA 验证。")
            return 0
        print(f"YOLO Python CUDA 环境可用。激活命令: source {venv}/bin/activate")
        return self._run_yolov8_demo(target, Path(python))

    def _run_yolov8_demo(self, target: Path, python: Path) -> int:
        source = self.project_root / "examples" / "yolo_python" / "yolov8_demo.py"
        demo = target / "yolov8_demo.py"
        if not self.args.dry_run:
            shutil.copy2(source, demo)
        print("开始 YOLOv8n 官方样例图片 GPU 推理...")
        rc = self._run([str(python), str(demo)], timeout=900, cwd=target)
        if rc:
            print("YOLOv8 实图推理验证失败。", file=sys.stderr)
            return 5
        print(f"推理验证完成，结果目录: {target / 'demo_output'}")
        return 0

    def setup_yolo_cpp(self) -> int:
        target = self.workspace / "yolo-cpp"
        missing = self._cpp_missing_dependencies()
        if missing and not self.args.dry_run:
            print("缺少 C++ 依赖: " + ", ".join(missing), file=sys.stderr)
            if not self._confirm("是否现在自动安装基础开发、OpenCV 和 JetPack/TensorRT 依赖？"):
                print("未安装依赖，已停止创建 YOLO C++ 环境。", file=sys.stderr)
                return 3
            rc = self._install_base_packages()
            if rc:
                return rc
            missing = self._cpp_missing_dependencies()
            if missing:
                print("安装后仍缺少 C++ 依赖: " + ", ".join(missing), file=sys.stderr)
                print("请检查 JetPack/TensorRT 软件源和安装状态。", file=sys.stderr)
                return 3
        trtexec = self._find_trtexec()
        if not self.args.dry_run:
            target.mkdir(parents=True, exist_ok=True)
        template = self.project_root / "examples" / "yolo_cpp"
        if not self.args.dry_run:
            shutil.copytree(template, target, dirs_exist_ok=True)
        build = target / "build"
        cuda_arch = str(self.args.cuda_arch).strip()
        if not re.fullmatch(r"\d+(?:;\d+)*", cuda_arch):
            print(f"无效 CUDA 架构: {cuda_arch!r}；示例: 87 或 87;89", file=sys.stderr)
            return 2
        nvcc = self._find_nvcc() or "nvcc"
        rc = self._run([
            "cmake", "--fresh", "-S", str(target), "-B", str(build), "-G", "Ninja",
            "-DCMAKE_BUILD_TYPE=Release", f"-DCMAKE_CUDA_ARCHITECTURES={cuda_arch}",
            f"-DCMAKE_CUDA_COMPILER:FILEPATH={nvcc}",
        ])
        if rc:
            return rc
        rc = self._run(["cmake", "--build", str(build), "-j", str(max(1, os.cpu_count() or 1))])
        if rc:
            return rc
        if self.args.dry_run:
            print(f"预演完成，未创建 C++ 工作区: {target}")
        else:
            print(f"C++ CUDA/TensorRT 工作区已准备并验证: {target}")
        return self._verify_tensorrt_engine(target, trtexec or "trtexec")

    @staticmethod
    def _find_trtexec() -> str | None:
        if found := shutil.which("trtexec"):
            return found
        for candidate in (
            Path("/usr/src/tensorrt/bin/trtexec"),
            Path("/usr/local/tensorrt/bin/trtexec"),
            Path("/opt/nvidia/tensorrt/bin/trtexec"),
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        return None

    @staticmethod
    def _find_nvcc() -> str | None:
        if found := shutil.which("nvcc"):
            return found
        for candidate in (
            Path("/usr/local/cuda/bin/nvcc"),
            Path("/usr/local/cuda-13/bin/nvcc"),
            Path("/usr/local/cuda-13.2/bin/nvcc"),
            Path("/usr/bin/nvcc"),
        ):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
        try:
            for candidate in sorted(Path("/usr/local").glob("cuda-*/bin/nvcc"), reverse=True):
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    return str(candidate)
        except OSError:
            pass
        return None

    @staticmethod
    def _trtexec_supports_fp16(trtexec: str) -> bool:
        help_text = _capture([trtexec, "--help"])
        if not help_text:
            return True
        return bool(re.search(r"(?:^|\s)--fp16(?:\s|$|=)", help_text))

    @classmethod
    def _cpp_missing_dependencies(cls) -> list[str]:
        missing = [name for name in ("cmake", "ninja", "c++") if shutil.which(name) is None]
        if cls._find_nvcc() is None:
            missing.append("CUDA compiler (nvcc)")
        required = {
            "OpenCV headers (/usr/include/opencv4)": Path("/usr/include/opencv4"),
            "TensorRT headers (NvInfer.h)": Path("/usr/include/aarch64-linux-gnu/NvInfer.h"),
        }
        missing.extend(label for label, path in required.items() if not path.exists())
        if cls._find_trtexec() is None:
            missing.append("trtexec")
        return missing

    def _verify_tensorrt_engine(self, target: Path, trtexec: str) -> int:
        models = target / "models"
        output = target / "demo_output"
        onnx = models / "yolov8n.onnx"
        engine = models / "yolov8n_fp16.engine"
        times = output / "tensorrt_times.json"
        layers = output / "tensorrt_layers.json"
        if not self.args.dry_run:
            models.mkdir(parents=True, exist_ok=True)
            output.mkdir(parents=True, exist_ok=True)

        if not engine.is_file():
            self._copy_prebuilt_tensorrt(models)

        infer = [
            trtexec, f"--loadEngine={engine}", "--warmUp=0", "--duration=0", "--iterations=1",
            f"--exportTimes={times}", f"--exportLayerInfo={layers}",
        ]
        if engine.is_file() and not self.args.dry_run:
            print(f"检测到已有 TensorRT engine，执行一次推理验证: {engine}")
            if self._run(infer, timeout=300, cwd=target) == 0:
                print(f"TensorRT engine 验证通过，耗时报告: {times}")
                return self._run_cpp_inference(target, engine)
            print("已有 engine 与当前 TensorRT/GPU 不兼容，将从 ONNX 重新构建。")

        if not onnx.is_file():
            print("当前没有 ONNX，下载 Ultralytics 官方 YOLOv8n 临时模型。")
            rc = self._run([
                "curl", "-L", "--fail", "--retry", "3", "-o", str(onnx),
                "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.onnx",
            ], timeout=900, cwd=target)
            if rc:
                return rc

        supports_fp16 = self._trtexec_supports_fp16(trtexec)
        if supports_fp16:
            print(f"将 ONNX 转换为 FP16 TensorRT engine: {engine}")
        else:
            print(f"检测到 TensorRT 11+（已移除 --fp16，默认 Strongly Typed），将 ONNX 转换为 TensorRT engine: {engine}")
        build = [
            trtexec, f"--onnx={onnx}", f"--saveEngine={engine}",
            *(["--fp16"] if supports_fp16 else []),
            "--skipInference", "--profilingVerbosity=detailed",
        ]
        rc = self._run(build, timeout=1800, cwd=target)
        if rc:
            print("TensorRT engine 构建失败。", file=sys.stderr)
            return rc
        print("加载新 engine，并以随机输入执行一次 GPU 推理：")
        rc = self._run(infer, timeout=300, cwd=target)
        if rc:
            print("TensorRT engine 推理失败。", file=sys.stderr)
            return rc
        print(f"TensorRT 推理验证通过；终端已显示延迟，JSON 报告: {times}")
        return self._run_cpp_inference(target, engine)

    def _run_cpp_inference(self, target: Path, engine: Path) -> int:
        image = target / "data" / "bus.jpg"
        annotated = target / "demo_output" / "bus_yolov8n_cpp.jpg"
        executable = target / "build" / "yolo_infer"
        if not self.args.dry_run:
            image.parent.mkdir(parents=True, exist_ok=True)
            annotated.parent.mkdir(parents=True, exist_ok=True)
        if not image.is_file():
            print("下载 Ultralytics 官方 bus.jpg，用于 C++ 端到端图片推理。")
            rc = self._run([
                "curl", "-L", "--fail", "--retry", "3", "-o", str(image),
                "https://ultralytics.com/images/bus.jpg",
            ], timeout=300, cwd=target)
            if rc:
                return rc
        print("运行 YOLOv8 C++/TensorRT：预处理、推理、NMS 和画框。")
        rc = self._run([
            str(executable), str(engine), str(image), str(annotated), "0.25", "0.45",
        ], timeout=300, cwd=target)
        if rc:
            print("YOLOv8 C++ 图片推理失败。", file=sys.stderr)
            return rc
        print(f"C++ 检测结果图片: {annotated}")
        return 0

    def _copy_prebuilt_tensorrt(self, destination: Path) -> bool:
        prebuilt = self.project_root / "models" / "tensorrt" / "orin-sm87-jp7.2-trt10.16.2"
        manifest_path = prebuilt / "manifest.json"
        if not manifest_path.is_file():
            return False
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            for name in ("yolov8n.onnx", "yolov8n_fp16.engine"):
                source = prebuilt / name
                expected = manifest["files"][name]["sha256"]
                actual = hashlib.sha256(source.read_bytes()).hexdigest()
                if actual != expected:
                    raise ValueError(f"SHA-256 mismatch for {name}")
            if not self.args.dry_run:
                destination.mkdir(parents=True, exist_ok=True)
                shutil.copy2(prebuilt / "yolov8n.onnx", destination / "yolov8n.onnx")
                shutil.copy2(prebuilt / "yolov8n_fp16.engine", destination / "yolov8n_fp16.engine")
            print("已从仓库复制预构建 engine（Orin sm_87 / JetPack 7.2 / TensorRT 10.16.2）。")
            return True
        except (OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
            print(f"仓库预构建 engine 校验失败，将本机构建: {exc}", file=sys.stderr)
            return False

    def basic_test(self) -> int:
        from factory_test.utils.dla_model import detect_dla_cores

        dla_cores = 0 if self.args.no_dla else detect_dla_cores()
        mode_desc = f"CPU + GPU + {dla_cores}×DLA 满载烤机" if dla_cores > 0 else "CPU + GPU 双烤（无 DLA / Orin Nano 模式）"
        print(f"本次检测到硬件负载模式：{mode_desc}")
        if not self._confirm("烤机将锁定 CPU/GPU/EMC 频率并把风扇开到最大，确认散热与供电正常后继续？"):
            return 0
        duration_seconds = self._stress_duration_seconds()
        if duration_seconds <= 0:
            return 2
        unlock_peak = bool(self.args.unlock_peak_current)
        if not unlock_peak and sys.stdin.isatty() and not self.args.yes:
            unlock_peak = self._confirm(
                "是否可选解锁峰值电流以测试最大功耗（如 Orin NX Super ~40W；需 ≥60W 供电，结束自动恢复出厂限流）？"
            )
        config = self.project_root / "configs" / "dual_stress.yaml"
        extra_args: list[str] = []
        if unlock_peak:
            extra_args.append("--unlock-peak-current")
        if self.args.no_dla:
            extra_args.append("--no-dla")
        return self._factory_test("gpu_stress", config=config, duration_seconds=duration_seconds, extra_args=extra_args)

    def run_web_jtop(self) -> int:
        from factory_test.web_jtop.service import service_status

        allow_control = bool(self.args.web_control)
        with_terminal = bool(self.args.web_terminal)
        install_svc = bool(self.args.install_web_service)
        uninstall_svc = bool(self.args.uninstall_web_service)
        interactive_mode = (
            sys.stdin.isatty()
            and not self.args.yes
            and not any((allow_control, with_terminal, install_svc, uninstall_svc))
        )

        if interactive_mode:
            svc = service_status()
            ttyd_state = "已安装" if shutil.which("ttyd") else "未安装"
            svc_state = (
                f"已安装（{'运行中' if svc['active'] else svc['state']}）"
                if svc["installed"]
                else "未安装"
            )
            print(f"\n[可选组件状态] ttyd: {ttyd_state} | 开机自启服务: {svc_state}")
            print("1. 安装并启用 Web Jtop 开机自启（自动装 ttyd + 端口 1234 + 监控/控制/Web 终端）")
            print("2. 仅本次前台启动（监控 + 硬件控制 + ttyd 终端，不安装自启）")
            print("3. 仅本次前台启动（仅只读监控，无需 root 与 ttyd）")
            print("4. 卸载 Web Jtop 自启服务（可选择是否同时卸载 ttyd）")
            print("0. 返回主菜单")
            choice = input("请选择操作 [1]: ").strip() or "1"
            if choice == "0":
                return 0
            if choice == "1":
                allow_control, with_terminal, install_svc = True, True, True
            elif choice == "2":
                allow_control, with_terminal = True, True
            elif choice == "3":
                allow_control, with_terminal = False, False
            elif choice == "4":
                uninstall_svc = True
            else:
                print("无效选项。", file=sys.stderr)
                return 2

        if install_svc and not allow_control and not with_terminal and not self.args.dry_run:
            # Explicit --install-web-service without extra flags defaults to monitor-only unless flags are given.
            pass

        if (with_terminal or (install_svc and with_terminal)) and shutil.which("ttyd") is None and not self.args.dry_run:
            print("检测到尚未安装可选依赖 ttyd（用于单端口内嵌 Web 终端）。")
            if self._confirm("是否通过 apt 安装 ttyd？"):
                rc = self._run(["apt-get", "update"], sudo=True, timeout=300)
                if rc == 0:
                    rc = self._run(["apt-get", "install", "-y", "ttyd"], sudo=True, timeout=600)
                if rc == 0:
                    self._run(["systemctl", "disable", "--now", "ttyd.service"], sudo=True, timeout=30)

        cmd = [
            sys.executable, "-m", "factory_test.web_jtop",
            "--host", str(self.args.web_host),
            "--port", str(self.args.web_port),
            "--interval", str(self.args.web_interval),
        ]
        if allow_control:
            cmd.append("--allow-control")
        if with_terminal:
            cmd.append("--with-terminal")
        if self.args.web_terminal_auth:
            cmd.extend(["--terminal-auth", str(self.args.web_terminal_auth)])
        if self.args.web_token:
            cmd.extend(["--token", str(self.args.web_token)])
        if install_svc:
            cmd.append("--install-service")
        elif uninstall_svc:
            cmd.append("--uninstall-service")

        needs_sudo = allow_control or install_svc or uninstall_svc
        if self.args.dry_run:
            print(f"预演：执行 {'sudo ' if needs_sudo else ''}{' '.join(cmd)}")
            return 0
        rc = self._run(cmd, sudo=needs_sudo)
        if rc == 0 and uninstall_svc and interactive_mode and shutil.which("ttyd") is not None:
            if self._confirm("是否同时卸载可选软件包 ttyd？"):
                self._run(["apt-get", "remove", "-y", "ttyd"], sudo=True, timeout=300)
        return rc

    def manage_dtb(self) -> int:
        from factory_test.dtb_manager import (
            PROFILE_LABELS,
            apply_dtb_configuration,
            check_gmsl2_kernel_modules,
            current_dtb_summary,
            detect_board_identity,
            fetch_board_dts_file,
            list_boot_backups,
            list_installed_overlays,
            resolve_catalog_dtb,
            rollback_extlinux,
        )

        identity = detect_board_identity()
        status = current_dtb_summary()
        profile = self.args.dtb_profile
        dtb_file = Path(self.args.dtb_file).expanduser() if self.args.dtb_file else None
        overlays = [Path(p).expanduser() for p in (self.args.dtb_overlay or [])]
        keep_overlays = not bool(self.args.dtb_clear_overlays)
        rollback_mode = self.args.dtb_rollback
        repo_dir = Path(self.args.dtb_repo_dir).expanduser() if self.args.dtb_repo_dir else None

        non_interactive_action = any((profile, dtb_file, overlays, rollback_mode, self.args.dtb_clear_overlays))

        if not non_interactive_action:
            self._print_dtb_status(identity, status, check_gmsl2_kernel_modules(identity.kernel_release))
            if not sys.stdin.isatty() or self.args.dry_run:
                return 0
            print("请选择设备树操作：")
            print(" 1. 一键应用载板配置：USB 3.2（从 board_dts 自动匹配，保留现有 GMSL2/Overlay）")
            print(" 2. 一键应用载板配置：USB 3.2 + UARTB（启用 /dev/ttyTHS3，保留现有 GMSL2/Overlay）")
            print(" 3. 从本地文件替换自定义基础 DTB（.dtb）")
            print(" 4. 叠加或重置设备树 Overlay（.dtbo，含 GMSL2 校验）")
            print(" 5. 一键回滚到最近一次备份")
            print(" 6. 一键切回原厂默认启动项（primary）")
            print(" 0. 返回主菜单")
            choice = input("请选择 [0-6]: ").strip()
            if choice == "0" or not choice:
                return 0
            if choice == "1":
                profile = "usb"
            elif choice == "2":
                profile = "usb-uartb"
            elif choice == "3":
                raw = input("请输入本地 .dtb 文件路径: ").strip()
                if not raw:
                    return 0
                dtb_file = Path(raw).expanduser()
            elif choice == "4":
                available = list_installed_overlays()
                if available:
                    print("当前 /boot 中已发现的 Overlay（含 GMSL2）：")
                    for idx, ov in enumerate(available, 1):
                        tag = " [GMSL2]" if ("zuojisi" in ov.name.lower() or "gmsl" in ov.name.lower()) else ""
                        print(f"  {idx}. {ov}{tag}")
                raw = input("输入要叠加的 .dtbo 路径（或输入 clear 清空现有 Overlay）: ").strip()
                if not raw:
                    return 0
                if raw.lower() == "clear":
                    keep_overlays = False
                else:
                    overlays = [Path(raw).expanduser()]
            elif choice == "5":
                rollback_mode = "latest"
            elif choice == "6":
                rollback_mode = "primary"
            else:
                print("无效选项。", file=sys.stderr)
                return 2

        # Rollback path
        if rollback_mode:
            if not self.args.dry_run and os.geteuid() != 0:
                if not self._confirm(f"确认执行设备树回滚（{rollback_mode}）？"):
                    return 0
                return self._run(
                    [sys.executable, "-m", "factory_test.toolbox", "--action", "dtb", "--dtb-rollback", rollback_mode, "--yes"],
                    sudo=True,
                )
            if self.args.dry_run:
                print(f"预演：回滚 /boot/extlinux/extlinux.conf -> {rollback_mode}")
                return 0
            ok, msg = rollback_extlinux(to_primary=(rollback_mode == "primary"))
            print(msg, file=sys.stdout if ok else sys.stderr)
            return 0 if ok else 1

        # Resolve DTB from board_dts catalog if profile requested.
        menu_desc = ""
        if profile:
            rel_path, err = resolve_catalog_dtb(profile, identity)
            if err or not rel_path:
                print(f"匹配 board_dts 失败: {err}", file=sys.stderr)
                return 2
            print(f"自动匹配 board_dts ({PROFILE_LABELS[profile]}): {rel_path}")
            if self.args.dry_run:
                print(f"预演：校验并应用 {rel_path}（保留现有 Overlay={keep_overlays}）")
                return 0
            # Re-exec with sudo before writing cache / /boot if non-root.
            if os.geteuid() != 0:
                if status.get("overlays") and keep_overlays:
                    print(f"将自动保留当前 Overlay: {', '.join(status['overlay_names'])}")
                if not self._confirm("将校验 DTB/Overlay、备份 extlinux.conf 并新增独立启动项（保留 primary 回退），继续吗？"):
                    return 0
                cmd = [sys.executable, "-m", "factory_test.toolbox", "--action", "dtb", "--dtb-profile", profile, "--yes"]
                if not keep_overlays:
                    cmd.append("--dtb-clear-overlays")
                for ov in overlays:
                    cmd.extend(["--dtb-overlay", str(ov)])
                if repo_dir:
                    cmd.extend(["--dtb-repo-dir", str(repo_dir)])
                if self.args.dtb_refresh:
                    cmd.append("--dtb-refresh")
                if self.args.dtb_force:
                    cmd.append("--dtb-force")
                return self._run(cmd, sudo=True)
            fetched, fetch_msg = fetch_board_dts_file(rel_path, repo_dir=repo_dir, refresh=bool(self.args.dtb_refresh))
            if not fetched:
                print(fetch_msg, file=sys.stderr)
                return 1
            print(fetch_msg)
            dtb_file = fetched
            menu_desc = f"Jetson_test {profile.upper()} ({fetched.name})"
        else:
            if not self.args.dry_run and os.geteuid() != 0:
                if not self._confirm("将校验 DTB/Overlay、备份 extlinux.conf 并新增独立启动项（保留 primary 回退），继续吗？"):
                    return 0
                cmd = [sys.executable, "-m", "factory_test.toolbox", "--action", "dtb", "--yes"]
                if dtb_file:
                    cmd.extend(["--dtb-file", str(dtb_file)])
                if not keep_overlays:
                    cmd.append("--dtb-clear-overlays")
                for ov in overlays:
                    cmd.extend(["--dtb-overlay", str(ov)])
                if self.args.dtb_force:
                    cmd.append("--dtb-force")
                return self._run(cmd, sudo=True)

        ok, info = apply_dtb_configuration(
            source_dtb=dtb_file,
            overlays=overlays,
            keep_existing_overlays=keep_overlays,
            menu_description=menu_desc,
            force=bool(self.args.dtb_force),
            dry_run=bool(self.args.dry_run),
            identity=identity,
        )
        if not ok:
            print("设备树校验或写入失败（未改动现有启动配置）：", file=sys.stderr)
            for err in info.get("errors", []):
                print(f"  ✗ {err}", file=sys.stderr)
            for warn in info.get("warnings", []):
                print(f"  ! {warn}", file=sys.stderr)
            return 1

        for warn in info.get("warnings", []):
            print(f"  ! 提示: {warn}")
        prefix = "[预演] " if info.get("dry_run") else ""
        print(f"\n{prefix}设备树配置已就绪：")
        print(f"  原默认项 : {info['previous_default']} -> 新默认项: {info['new_default']}（原厂 primary 已完整保留）")
        print(f"  基础 DTB : {info['fdt']} (sha256:{info['fdt_sha256_short']}...)")
        print(f"  OVERLAYS : {', '.join(info['overlays']) if info['overlays'] else '无'}")
        if info.get("overlay_merged_ok"):
            print("  合并校验 : fdtoverlay 离线预合并 PASS（零冲突）")
        if info.get("backup_path"):
            print(f"  备份文件 : {info['backup_path']}")
        if not info.get("dry_run"):
            print("  注意     : 仅影响 Kernel DTB/DTBO（不含 MB1 Pinmux）；请核对无误后执行 sudo reboot 生效。")
            print("             如需撤销，随时运行菜单 8 -> 回滚，或在开机 3 秒菜单选回 primary。")
        return 0

    @staticmethod
    def _print_dtb_status(identity, status: dict, gmsl_mods: dict[str, bool]) -> None:
        mods_ok = all(gmsl_mods.values())
        mods_text = "已安装 (z_max96724 + z_ar0820)" if mods_ok else "未完整安装"
        overlays = ", ".join(status.get("overlay_names") or []) or "无"
        sections = [
            ("本机硬件识别", [
                ("模组型号", identity.model),
                ("模组 SKU", f"{identity.sku or '未知'}（{identity.sku_label}）"),
                ("L4T / 目录", f"{identity.l4t_release} -> {identity.jetpack_dir or '未映射'}"),
                ("内核版本", identity.kernel_release),
            ]),
            ("当前生效设备树（extlinux.conf）", [
                ("默认启动项", status.get("active_label") or "未检测到"),
                ("基础 DTB", status.get("fdt") or "默认固件 DTB"),
                ("叠加层", overlays),
                ("GMSL2 驱动", mods_text),
                ("历史备份", f"{status.get('backups', 0)} 份"),
            ]),
        ]
        print(_format_info_panel("设备树与载板配置状态", sections))

    def manage_jtop(self) -> int:
        target_user, target_home, user_err = _resolve_jtop_target_user()
        if user_err or not target_user or not target_home:
            print(user_err or "无法识别目标普通用户。", file=sys.stderr)
            return 2

        status = _detect_jtop_status(target_home)
        self._print_jtop_status(target_user, status)

        mode = self.args.jtop_mode
        if not mode:
            if sys.stdin.isatty() and not self.args.yes:
                print("\n可选操作:")
                print("  1. 安装/重装原版 jtop（rbonghi/jetson_stats 官方脚本，免 sudo 运行）")
                print("  2. 升级原版 jtop（rbonghi/jetson_stats 官方升级脚本）")
                print("  3. 卸载原版 jtop（停止 jtop.service 并清理 venv 与软链）")
                print("  0. 返回主菜单")
                try:
                    choice = input("请选择 [0-3]: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return 0
                mode = {"1": "install", "2": "upgrade", "3": "uninstall"}.get(choice)
                if choice == "0" or not choice:
                    return 0
                if not mode:
                    print("无效选项。", file=sys.stderr)
                    return 2
            else:
                mode = "auto"

        if mode == "auto":
            mode = "upgrade" if status["installed"] else "install"

        if mode == "uninstall":
            return self._uninstall_jtop(target_home, status)
        return self._install_or_upgrade_jtop(mode, target_user, target_home)

    @staticmethod
    def _print_jtop_status(target_user: str, status: dict[str, object]) -> None:
        installed_text = f"已安装（{status['version'] or '版本未知'}）" if status["installed"] else "未安装"
        svc_text = str(status["service"])
        web_svc = str(status["web_jtop_service"])
        sections = [
            ("原版 jtop (rbonghi/jetson_stats)", [
                ("安装状态", installed_text),
                ("执行用户", target_user),
                ("命令路径", str(status["bin_path"] or "未找到")),
                ("独立环境", str(status["venv_dir"]) if status["venv_exists"] else "未创建"),
                ("jtop.service", svc_text),
                ("Web Jtop 共存", f"jetson-web-jtop.service: {web_svc}（互不冲突）"),
            ]),
        ]
        print(_format_info_panel("原版 jtop (jetson-stats) 状态", sections))

    def _install_or_upgrade_jtop(self, mode: str, target_user: str, target_home: Path) -> int:
        is_upgrade = mode == "upgrade"
        action_label = "升级" if is_upgrade else "安装"
        urls = JTOP_UPGRADE_URLS if is_upgrade else JTOP_INSTALL_URLS
        jtop_ref = (self.args.jtop_ref or "").strip()

        if not self._confirm(f"将从 rbonghi/jetson_stats 获取官方脚本并{action_label}原版 jtop（使用 uv 独立环境），继续吗？"):
            return 0

        if self.args.dry_run:
            print(f"[预演] 下载官方{action_label}脚本: {urls[0]}")
            env_hint = f"JTOP_REF={jtop_ref} " if jtop_ref else ""
            if os.geteuid() == 0:
                print(f"+ sudo -u {target_user} -H env {env_hint}bash <jtop_{mode}_script.sh>")
            else:
                print("+ sudo -v")
                print(f"+ {env_hint}bash <jtop_{mode}_script.sh>")
            print(f"+ sudo usermod -aG jtop {target_user}")
            return 0

        if not shutil.which("curl"):
            print("未检测到 curl，请先安装 curl 或运行菜单 3（基础环境）。", file=sys.stderr)
            return 1

        script_path: Path | None = None
        try:
            script_path, used_url, err = _download_jtop_script(urls)
            if not script_path:
                print(err or f"下载 jtop 官方{action_label}脚本失败。", file=sys.stderr)
                return 1
            print(f"已获取官方{action_label}脚本: {used_url}")

            env = os.environ.copy()
            env["HOME"] = str(target_home)
            env["PATH"] = f"{target_home / '.local' / 'bin'}:{env.get('PATH', '')}"
            if jtop_ref:
                env["JTOP_REF"] = jtop_ref

            if os.geteuid() == 0:
                # Upstream script refuses EUID==0; drop back to SUDO_USER cleanly.
                os.chmod(script_path, 0o644)
                cmd = ["sudo", "-u", target_user, "-H", "env", f"PATH={env['PATH']}"]
                if jtop_ref:
                    cmd.append(f"JTOP_REF={jtop_ref}")
                cmd.extend(["bash", str(script_path)])
                rc = self._run(cmd, timeout=900)
            else:
                if shutil.which("sudo"):
                    rc = self._run(["sudo", "-v"], timeout=120)
                    if rc != 0:
                        return rc
                rc = self._run(["bash", str(script_path)], timeout=900, env=env)
            if rc != 0:
                return rc
        finally:
            if script_path and script_path.exists():
                try:
                    script_path.unlink()
                except OSError:
                    pass

        # Ensure target user belongs to jtop group so `jtop` works without sudo.
        self._run(["usermod", "-aG", "jtop", target_user], sudo=True, timeout=30)

        after = _detect_jtop_status(target_home)
        print(f"\n原版 jtop {action_label}完成：")
        print(f"  版本     : {after['version'] or '已安装'}")
        print(f"  命令路径 : {after['bin_path'] or '/usr/local/bin/jtop'}")
        print(f"  系统服务 : jtop.service ({after['service']})")
        print("  运行方式 : 直接执行 `jtop`；如首次加入 jtop 用户组，请先执行 `newgrp jtop` 或重新登录。")
        return 0

    def _uninstall_jtop(self, target_home: Path, status: dict[str, object]) -> int:
        if not status["installed"] and not status["venv_exists"] and status["service"] == "未安装":
            print("当前未检测到已安装的原版 jtop，无需卸载。")
            return 0
        if not self._confirm("确认停止 jtop.service 并移除 /usr/local/bin/jtop 与 ~/.local/share/jtop 吗？（不影响 Web Jtop）"):
            return 0

        venv_dir = target_home / ".local" / "share" / "jtop"
        commands = [
            (["systemctl", "disable", "--now", "jtop.service"], True),
            (["rm", "-f", "/etc/systemd/system/jtop.service", "/usr/local/bin/jtop"], True),
            (["systemctl", "daemon-reload"], True),
        ]
        if venv_dir.exists() or self.args.dry_run:
            commands.append((["rm", "-rf", str(venv_dir)], True))
        for cmd, use_sudo in commands:
            self._run(cmd, sudo=use_sudo, timeout=60)
        print("原版 jtop 已卸载（jetson-web-jtop.service 未受影响）。")
        return 0

    def _stress_duration_seconds(self) -> int:
        minutes = self.args.duration_minutes
        if minutes is None and sys.stdin.isatty() and not self.args.yes:
            while True:
                try:
                    value = input("请输入压力测试时间（分钟）[10]: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return 600
                if not value:
                    minutes = 10
                    break
                try:
                    minutes = int(value)
                except ValueError:
                    print("请输入正整数分钟数。")
                    continue
                if minutes > 0:
                    break
                print("测试时间必须大于 0 分钟。")
        minutes = 10 if minutes is None else minutes
        if minutes <= 0:
            print("测试时间必须大于 0 分钟。", file=sys.stderr)
            return 0
        return minutes * 60

    def _factory_test(
        self,
        selected: str,
        config: Path | None = None,
        duration_seconds: int | None = None,
        extra_args: list[str] | None = None,
    ) -> int:
        command = [
            sys.executable, "-m", "factory_test.main", "--config", str(config or Path(self.args.config)),
            "--only", selected,
        ]
        if duration_seconds is not None:
            if duration_seconds <= 0:
                return 2
            command.extend(["--gpu-duration", str(duration_seconds)])
        if extra_args:
            command.extend(extra_args)
        command_timeout = max(1800, (duration_seconds or 0) + 1200)
        return self._run(command, sudo=True, timeout=command_timeout)


MIRRORS = {
    "official": "http://ports.ubuntu.com/ubuntu-ports",
    "ustc": "https://mirrors.ustc.edu.cn/ubuntu-ports",
    "tuna": "https://mirrors.tuna.tsinghua.edu.cn/ubuntu-ports",
}

PYTHON_INDEXES = {
    "official": "https://pypi.org/simple",
    "tuna": "https://pypi.tuna.tsinghua.edu.cn/simple",
    "aliyun": "https://mirrors.aliyun.com/pypi/simple",
}


def _capture(command: list[str]) -> str:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=10)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _package_version(name: str) -> str:
    return _capture(["dpkg-query", "-W", "-f=${Version}", name])


def _detect_tensorrt_version() -> str:
    for package in ("tensorrt", "libnvinfer11", "libnvinfer10", "libnvinfer8"):
        if version := _package_version(package):
            return version
    return ""


def _first_match(text: str, pattern: str, join: str = "") -> str:
    match = re.search(pattern, text, re.I | re.S)
    return join.join(part.strip() for part in match.groups()) if match else ""


def _memory_summary() -> str:
    values: dict[str, int] = {}
    for line in _read_text(Path("/proc/meminfo")).splitlines():
        if match := re.match(r"(MemTotal|MemAvailable):\s+(\d+)\s+kB", line):
            values[match.group(1)] = int(match.group(2)) * 1024
    total, available = values.get("MemTotal", 0), values.get("MemAvailable", 0)
    return f"{_human_bytes(total - available)} / {_human_bytes(total)}" if total else "未检测到"


def _human_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if amount < 1024 or unit == "TiB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TiB"


def _display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1 for char in text)


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _display_width(text))


def _split_visual(text: str, width: int) -> list[str]:
    lines, current, current_width = [], "", 0
    for char in text:
        char_width = 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        if current and current_width + char_width > width:
            lines.append(current)
            current, current_width = "", 0
        current += char
        current_width += char_width
    lines.append(current)
    return lines


def _format_info_panel(title: str, sections: list[tuple[str, list[tuple[str, str]]]], width: int = 76) -> str:
    inner = width - 2
    lines = ["╭" + "─" * inner + "╮", "│" + _pad(f"  {title}", inner) + "│"]
    for section, rows in sections:
        lines.extend(["├" + "─" * inner + "┤", "│" + _pad(f"  ◆ {section}", inner) + "│"])
        for label, value in rows:
            prefix = "    " + _pad(label, 12) + "  "
            continuation = " " * _display_width(prefix)
            for index, part in enumerate(_split_visual(value, inner - _display_width(prefix))):
                content = (prefix if index == 0 else continuation) + part
                lines.append("│" + _pad(content, inner) + "│")
    lines.append("╰" + "─" * inner + "╯")
    return "\n".join(lines)


def _format_preflight(checks: list[tuple[str, str, str]], width: int = 76) -> str:
    symbols = {"PASS": "✓", "WARN": "!", "FAIL": "✗"}
    inner = width - 2
    lines = [
        "╭" + "─" * inner + "╮",
        "│" + _pad("  启动自检（只读，不阻断操作）", inner) + "│",
        "├" + "─" * inner + "┤",
    ]
    for name, status, detail in checks:
        content = f"  {symbols.get(status, '?')}  " + _pad(name, 14) + f"{status:<5}  {detail}"
        lines.append("│" + _pad(content, inner) + "│")
    passed = sum(status == "PASS" for _, status, _ in checks)
    warned = sum(status == "WARN" for _, status, _ in checks)
    lines.extend([
        "├" + "─" * inner + "┤",
        "│" + _pad(f"  汇总：{passed} 项通过，{warned} 项提醒", inner) + "│",
        "╰" + "─" * inner + "╯",
    ])
    return "\n".join(lines)


def jetpack_major_from(version: str, release: str) -> int | None:
    if match := re.search(r"(?:^|\s)([4-9])(?:\.\d+)?", version):
        return int(match.group(1))
    if match := re.search(r"#\s*R(\d+)", release):
        return {32: 4, 35: 5, 36: 6, 38: 7, 39: 7}.get(int(match.group(1)))
    return None


def detect_jetpack_major() -> int | None:
    query = subprocess.run(
        ["dpkg-query", "-W", "-f=${Version}", "nvidia-jetpack"],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        release = Path("/etc/nv_tegra_release").read_text(encoding="utf-8")
    except OSError:
        release = ""
    return jetpack_major_from(query.stdout, release)


def switch_ubuntu_mirror(name: str) -> int:
    if os.geteuid() != 0:
        print("切换软件源需要 root 权限。", file=sys.stderr)
        return 1
    from datetime import datetime

    target = MIRRORS[name]
    candidates = [Path("/etc/apt/sources.list"), *Path("/etc/apt/sources.list.d").glob("ubuntu.sources")]
    changed = 0
    stamp = datetime.now().strftime("%Y%m%d%H%M%S")
    for path in candidates:
        if not path.is_file():
            continue
        original = path.read_text(encoding="utf-8")
        updated = original
        for base in set(MIRRORS.values()) | {
            "http://ports.ubuntu.com/ubuntu-ports", "https://ports.ubuntu.com/ubuntu-ports",
            "http://archive.ubuntu.com/ubuntu", "http://security.ubuntu.com/ubuntu",
        }:
            updated = updated.replace(base, target)
        if updated == original:
            continue
        backup = path.with_name(f"{path.name}.factory-test-{stamp}.bak")
        shutil.copy2(path, backup)
        path.write_text(updated, encoding="utf-8")
        print(f"已修改 {path}，备份为 {backup}")
        changed += 1
    if not changed:
        print("未发现可修改的 Ubuntu 软件源；NVIDIA 源未作改动。")
    return 0


def _resolve_jtop_target_user() -> tuple[str | None, Path | None, str]:
    """Resolve the non-root user for upstream jetson_stats installer scripts."""
    if os.geteuid() != 0:
        try:
            user = pwd.getpwuid(os.getuid()).pw_name
        except KeyError:
            user = os.environ.get("USER") or "jetson"
        return user, Path.home(), ""
    sudo_user = (os.environ.get("SUDO_USER") or "").strip()
    if sudo_user and sudo_user != "root":
        try:
            entry = pwd.getpwnam(sudo_user)
            return sudo_user, Path(entry.pw_dir), ""
        except KeyError:
            pass
    return (
        None,
        None,
        "rbonghi/jetson_stats 官方脚本禁止以纯 root 身份执行；请使用普通用户运行（需要时脚本内部会调用 sudo）。",
    )


def _detect_jtop_status(target_home: Path) -> dict[str, object]:
    venv_dir = target_home / ".local" / "share" / "jtop"
    venv_bin = venv_dir / "bin" / "jtop"
    bin_path = shutil.which("jtop") or (
        "/usr/local/bin/jtop" if Path("/usr/local/bin/jtop").exists()
        else (str(venv_bin) if venv_bin.exists() else "")
    )
    version = _capture([bin_path, "--version"]) if bin_path else ""
    if version:
        version = version.splitlines()[0].strip()

    unit_exists = Path("/etc/systemd/system/jtop.service").exists() or bool(
        _capture(["systemctl", "list-unit-files", "jtop.service", "--no-legend"])
    )
    svc_state = _capture(["systemctl", "is-active", "jtop.service"]) if unit_exists else ""
    service = svc_state or ("inactive" if unit_exists else "未安装")

    web_unit = Path("/etc/systemd/system/jetson-web-jtop.service").exists()
    web_svc = (_capture(["systemctl", "is-active", "jetson-web-jtop.service"]) or "inactive") if web_unit else "未安装"

    return {
        "installed": bool(bin_path),
        "bin_path": bin_path,
        "version": version,
        "venv_dir": venv_dir,
        "venv_exists": venv_dir.is_dir(),
        "service": service,
        "web_jtop_service": web_svc,
    }


def _download_jtop_script(urls: Sequence[str]) -> tuple[Path | None, str, str]:
    """Download an upstream jetson_stats bash script with URL fallback and sanity check."""
    fd, tmp_name = tempfile.mkstemp(prefix="jetson_test_jtop_", suffix=".sh")
    os.close(fd)
    tmp_path = Path(tmp_name)
    last_err = ""
    for url in urls:
        res = subprocess.run(
            ["curl", "-fsSL", "--connect-timeout", "15", "--max-time", "60", url, "-o", str(tmp_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 100:
            head = tmp_path.read_text(encoding="utf-8", errors="replace")[:64]
            if head.startswith("#!"):
                return tmp_path, url, ""
            last_err = f"下载内容不是有效 shell 脚本（{url}）"
        else:
            last_err = (res.stderr or "").strip() or f"curl exit {res.returncode} ({url})"
    try:
        tmp_path.unlink(missing_ok=True)
    except OSError:
        pass
    return None, "", f"下载 rbonghi/jetson_stats 官方脚本失败: {last_err}"


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return Toolbox(parse_args(argv)).run()
    except KeyboardInterrupt:
        print("\n操作已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
