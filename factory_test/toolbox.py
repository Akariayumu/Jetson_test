from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import re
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
    ("6", "运行 10 分钟 CPU/GPU 双烤并记录温度曲线", "basic-test"),
    ("7", "运行 CPU / 内存 / GPU 压力测试", "stress-test"),
    ("8", "运行网络联通性诊断", "network-test"),
    ("9", "安装基础环境并创建全部 YOLO 环境", "setup-all"),
    ("0", "退出", "exit"),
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
            "stress-test": self.stress_test,
            "network-test": self.network_test,
            "setup-all": self.setup_all,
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
    ) -> int:
        cmd = (["sudo"] if sudo and os.geteuid() != 0 else []) + command
        print("+", subprocess.list2cmdline(cmd))
        if self.args.dry_run:
            return 0
        try:
            return subprocess.run(cmd, check=False, timeout=timeout, cwd=cwd).returncode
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

    def system_info(self) -> int:
        commands = [
            ["uname", "-a"],
            ["bash", "-lc", "tr -d '\\0' </proc/device-tree/model 2>/dev/null || true"],
            ["bash", "-lc", "cat /etc/nv_tegra_release 2>/dev/null || true"],
            ["bash", "-lc", "dpkg-query -W nvidia-jetpack nvidia-l4t-core 2>/dev/null || true"],
            ["bash", "-lc", "/usr/local/cuda/bin/nvcc --version 2>/dev/null || nvcc --version 2>/dev/null || true"],
            ["bash", "-lc", "df -h /; free -h"],
        ]
        return max(self._run(command) for command in commands)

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
        if not self.args.dry_run:
            target.mkdir(parents=True, exist_ok=True)
        required = [Path("/usr/include/opencv4"), Path("/usr/include/aarch64-linux-gnu/NvInfer.h")]
        missing = [str(path) for path in required if not path.exists()]
        trtexec = shutil.which("trtexec")
        if not trtexec:
            missing.append("trtexec")
        if missing and not self.args.dry_run:
            print("缺少 C++ 依赖: " + ", ".join(missing), file=sys.stderr)
            print("请先运行基础环境安装，并确认 nvidia-jetpack/TensorRT 开发包已安装。", file=sys.stderr)
            return 3
        template = self.project_root / "examples" / "yolo_cpp"
        if not self.args.dry_run:
            shutil.copytree(template, target, dirs_exist_ok=True)
        build = target / "build"
        rc = self._run(["cmake", "-S", str(target), "-B", str(build), "-G", "Ninja", "-DCMAKE_BUILD_TYPE=Release"])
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
                return 0
            print("已有 engine 与当前 TensorRT/GPU 不兼容，将从 ONNX 重新构建。")

        if not onnx.is_file():
            print("当前没有 ONNX，下载 Ultralytics 官方 YOLOv8n 临时模型。")
            rc = self._run([
                "curl", "-L", "--fail", "--retry", "3", "-o", str(onnx),
                "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.onnx",
            ], timeout=900, cwd=target)
            if rc:
                return rc

        print(f"将 ONNX 转换为 FP16 TensorRT engine: {engine}")
        build = [
            trtexec, f"--onnx={onnx}", f"--saveEngine={engine}", "--fp16",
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
        if not self._confirm("双烤将锁定 CPU/GPU/EMC 频率并把风扇开到最大，确认散热与供电正常后继续？"):
            return 0
        config = self.project_root / "configs" / "dual_stress.yaml"
        return self._factory_test("gpu_stress", config=config)

    def stress_test(self) -> int:
        if not self._confirm("压力测试将提高功耗和温度，确认散热与供电正常后继续？"):
            return 0
        return self._factory_test("cpu,memory,gpu_stress")

    def network_test(self) -> int:
        commands = [
            ["ip", "-br", "address"],
            ["ip", "route"],
            ["ping", "-c", "3", "-W", "2", "127.0.0.1"],
            ["ping", "-c", "3", "-W", "2", "1.1.1.1"],
            ["getent", "hosts", "github.com"],
            ["curl", "-I", "--connect-timeout", "5", "https://github.com"],
        ]
        failed = 0
        for command in commands:
            failed += self._run(command, timeout=20) != 0
        return 1 if failed else 0

    def setup_all(self) -> int:
        for handler in (self.install_base, self.setup_yolo_cpp):
            rc = handler()
            if rc:
                return rc
        return 0

    def _factory_test(self, selected: str, config: Path | None = None) -> int:
        command = [
            sys.executable, "-m", "factory_test.main", "--config", str(config or Path(self.args.config)),
            "--only", selected,
        ]
        return self._run(command, sudo=True, timeout=1800)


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


def jetpack_major_from(version: str, release: str) -> int | None:
    if match := re.search(r"(?:^|\s)([4-9])(?:\.\d+)?", version):
        return int(match.group(1))
    if match := re.search(r"#\s*R(\d+)", release):
        return {32: 4, 35: 5, 36: 6, 38: 7}.get(int(match.group(1)))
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


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return Toolbox(parse_args(argv)).run()
    except KeyboardInterrupt:
        print("\n操作已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
