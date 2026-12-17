# Jetson Factory Test

面向 NVIDIA Jetson 的环境配置、YOLO 演示和硬件压力测试工具，当前版本为
V0.4。

## 快速启动

```bash
git clone https://github.com/Akariayumu/Jetson_test.git
cd Jetson_test
./start_factory_test.sh
```

当前交互菜单只保留以下功能：

```text
1. 查看 Jetson / JetPack / CUDA 信息
2. 切换 Ubuntu 软件源（保留 NVIDIA 源）
3. 安装基础开发和诊断环境
4. 创建 YOLO Python 虚拟环境（自动识别 JetPack）
5. 创建 YOLO C++ / TensorRT 环境
6. 运行满载烤机并记录温度曲线（NX自动含双DLA，可选解锁峰值电流）
7. 局域网 Web Jtop（可选安装：监控 / 控制 / Web 终端，默认端口 1234）
8. 设备树配置（USB3.2 / UARTB / GMSL2 一键切换与回滚）
0. 退出
```

进入菜单前会自动执行只读启动自检，检查 sudo、网络、磁盘空间、JetPack、
CUDA/NVCC、TensorRT、功耗监控工具及压力测试工具。缺失项显示为提醒，但不
阻断菜单操作；需要依赖的具体功能仍会在执行时再次检查。

也可以非交互执行：

```bash
python3 -m factory_test.toolbox --action info
python3 -m factory_test.toolbox --action base --yes
python3 -m factory_test.toolbox --action yolo-python --python-index tuna
python3 -m factory_test.toolbox --action yolo-cpp --workspace ~/jetson-workspace
python3 -m factory_test.toolbox --action basic-test --duration-minutes 5 --yes
# 可选组件：安装并启用局域网 Web Jtop（含硬件控制 + ttyd 终端，端口 1234）
python3 -m factory_test.toolbox --action web-jtop --web-control --web-terminal --install-web-service --yes
# 设备树配置：自动匹配 board_dts（USB3.2 + UARTB）并保留现有 GMSL2 Overlay
python3 -m factory_test.toolbox --action dtb --dtb-profile usb-uartb
```

## 系统信息

菜单第 1 项以结构化面板显示：

- Jetson 型号、序列号、内核和 CPU 核心数
- JetPack、L4T、CUDA、NVCC 和 TensorRT 版本
- 当前 nvpmodel 功耗模式
- 内存及根分区使用情况

长型号会自动换行，缺失项目明确显示“未检测到”或“未安装”。

## 基础环境

菜单第 3 项安装 JetPack、编译工具、OpenCV、Python、硬件诊断及压力测试
依赖。菜单第 5 项也会先检查 `cmake`、Ninja、C++ 编译器、NVCC、OpenCV、
TensorRT 和 `trtexec`；缺失时会询问是否自动安装。

Ubuntu 换源前会备份被修改的 Ubuntu 源文件，并保留 NVIDIA Jetson 软件源。

## YOLO Python

菜单第 4 项自动识别 JetPack。JetPack 7 使用独立虚拟环境和 `uv` 安装
PyTorch、torchvision 与 Ultralytics；JetPack 6 当前不自动改动 Python
环境。

工具会验证 PyTorch CUDA、执行预热和正式图片推理，并确认模型确实位于
`cuda:0`。默认输出为：

```text
~/jetson-workspace/yolo-python/demo_output/bus_yolov8n.jpg
~/jetson-workspace/yolo-python/demo_output/yolov8_benchmark.json
```

## YOLO C++ / TensorRT

菜单第 5 项创建真正的端到端 C++ 推理工作区，不只是环境检查。流程包括：

1. 准备 YOLOv8n ONNX/FP16 TensorRT engine。
2. 下载 Ultralytics 官方 `bus.jpg`。
3. 使用 OpenCV 完成 letterbox、RGB 转换、归一化和 NCHW 排列。
4. 使用 CUDA/TensorRT 10 `enqueueV3` 执行预热和正式推理。
5. 解析标准 YOLOv8 输出、置信度过滤、分类别 NMS 和坐标还原。
6. 绘制类别、置信度和检测框，保存图片及结构化 JSON。

默认结果位置：

```text
~/jetson-workspace/yolo-cpp/demo_output/bus_yolov8n_cpp.jpg
~/jetson-workspace/yolo-cpp/demo_output/bus_yolov8n_cpp.jpg.json
~/jetson-workspace/yolo-cpp/demo_output/tensorrt_times.json
~/jetson-workspace/yolo-cpp/demo_output/tensorrt_layers.json
```

仓库包含适用于 Orin `sm_87`、JetPack 7.2.1、CUDA 13.2 和 TensorRT
10.16.2 的已验证 ONNX/engine。工具校验 SHA-256；engine 不兼容时会从 ONNX
在本机重建。

CMake 配置会：

- 默认传入 `CMAKE_CUDA_ARCHITECTURES=87`，其他 GPU 可用 `--cuda-arch` 覆盖。
- 从 `/usr/local/cuda/bin/nvcc` 等位置自动查找 NVCC，不要求修改 `PATH`。
- 使用 `cmake --fresh` 清理生成缓存，避免旧的 `COMPILER-NOTFOUND` 影响构建。

## 满载烤机（CPU + GPU + NX 双 DLA，可选解锁峰值电流）

菜单第 6 项自动识别硬件平台并允许自定义分钟数（默认 10 分钟）：

- **Orin NX / AGX Orin**（检测到 `/dev/nvhost-ctrl-nvdla0/1`）：自动执行 **CPU + GPU + 双 DLA** 三引擎满载烤机。
- **Orin Nano**（无 DLA）：自动跳过 DLA，执行 **CPU + GPU** 双烤。
- **可选解锁峰值电流**（默认关闭）：交互确认或传 `--unlock-peak-current` 可临时放开 `ina3221` 峰值电流（默认 `curr1_max=2120 mA / curr1_crit=2520 mA`）以测试极限功耗（如 Orin NX Super ~40W），收紧温控急停至 `88°C`，无论正常结束还是 `Ctrl+C` 中断均强制恢复出厂限流值。

```bash
# 标准满载烤机（NX 自动含双 DLA，Nano 自动 CPU+GPU）
python3 -m factory_test.toolbox --action basic-test --duration-minutes 10 --yes

# 可选解锁峰值电流测极限功耗（结束自动恢复出厂电流限制）
python3 -m factory_test.toolbox --action basic-test --duration-minutes 5 --unlock-peak-current --yes
```

负载与采集说明：

- **GPU**：内置 cuBLAS FP16 Tensor Core `4096×4096` GEMM（`examples/gpu_gemm_burn/gpu_gemm_burn.cu`，本地 `nvcc` 编译缓存，零 GitHub 外网依赖，输出实时 TFLOPS 与数值校验）。
- **CPU**：`stress-ng --cpu-method matrixprod` 绑核 `CPU 1..(N-1)`，保留 `CPU 0` 给 GPU/DLA 调度线程。
- **双 DLA**（仅 NX / AGX）：内置纯 Python 生成的 100% NVDLA 原生 FP16 Conv/ReLU ONNX，兼容 TensorRT 8 / 10 / 11，并发输出双 DLA FPS。
- **安全与观测**：1 Hz 采样 CPU/GPU 负载、9 温区、`ina3221` 功耗轨、`OC1–OC3` 过流事件增量；自带 `TJ ≥ 92°C`（解锁峰值电流时 `88°C`）连续 2 秒自动急停看门狗，以及停载后 **15 秒降温回落观察**。

测试结束时终端直接显示温度迷你曲线：

```text
温度曲线 (°C)
  GPU ▁▂▄▅▆▇██▆▄▂  MAX=63.1  P90=62.4  阈值=85.0
  CPU ▁▂▃▄▅▆▇▆▄▂▁  MAX=61.3  P90=60.8  阈值=90.0
```

报告保存在独立的 `artifacts/<SN>-<时间>/` 目录，包括：

```text
result.json
commands.log
factory.log
tegrastats_gpu_stress.log
temperature_curve.csv
raw/gpu_burn.txt
raw/stress_cpu.txt
```

未提供 `--sn` 时，产测程序会自动读取 `/proc/device-tree/serial-number`，并
将其用于报告内容和 artifacts 目录名；只有设备树也没有序列号时才回退为
`UNKNOWN`。命令行 `--sn` 始终优先于自动读取值。

## 可选安装项：局域网 Web Jtop

菜单第 7 项提供可选安装的轻量局域网监控面板（不随基础环境强制安装，默认端口 `1234`），适合在 JetPack 5 / 6 / 7.2（含 L4T R39）上替代官方 `jtop`：

- **实时监控**：8 核 CPU 负载/频率、GPU/EMC 频率、RAM/磁盘/网卡速率、全温区、`ina3221` 各轨功耗、风扇 PWM/RPM、`OC1–OC3` 过流事件增量、实时趋势曲线与 CSV 导出。
- **硬件控制**（`--web-control` / `--allow-control`，需 root）：网页内切换 `nvpmodel` 功耗模式、开关 `jetson_clocks` 锁频、风扇静音/自动/满速与 PWM 滑块调节（支持可选 `--token` 鉴权）。
- **单端口内嵌 Web 终端**（`--web-terminal` / `--with-terminal`）：按需安装 `ttyd`，仅监听 `127.0.0.1` 并通过 `1234` 端口 `/terminal/` 透明代理，支持系统账号密码登录与分屏/全屏终端。
- **开机自启与双烤联动**：支持一键安装/卸载 `jetson-web-jtop.service`；安装运行后执行菜单第 6 项双烤压测会自动在网页顶部显示实时进度与温度阈值横幅（未安装时 `web_jtop: auto` 不会静默开启端口）。

```bash
# 仅本次启动只读监控（无需 root 与 ttyd）
python3 -m factory_test.web_jtop --port 1234

# 一键安装开机自启（含监控 + 硬件控制 + ttyd 终端）
sudo python3 -m factory_test.web_jtop --install-service --port 1234 --allow-control --with-terminal

# 卸载自启服务
sudo python3 -m factory_test.web_jtop --uninstall-service
```

## 设备树配置（对接 `board_dts` + 自动兼容 GMSL2）

菜单第 8 项采用「基础载板 DTB（来自 `Akariayumu/board_dts`）+ 相机 Overlay（`.dtbo`）解耦组合」设计，无需维护几十份静态排列组合文件：

- **自动识别硬件**：读取 `/proc/device-tree/compatible`（区分 `p3767-0000` NX 16G、`p3767-0001` NX 8G、`p3767-0003` Nano 8G 量产、`p3767-0005` Nano 8G DevKit、`p3767-0004` Nano 4G）与 `/etc/nv_tegra_release`，自动匹配对应版本的 `USB 3.2` 或 `USB 3.2 + UARTB` DTB（支持在线拉取缓存或 `--dtb-repo-dir` 本地离线目录）。
- **自动保留 GMSL2**：替换基础 DTB 时自动继承当前已启用的 `OVERLAYS`（如 `tegra234-p3737-camera-zuojisi-overlay.dtbo`），彻底避免与 `jetson-io` 互相覆盖；并顺带检查 `z_max96724.ko` 等驱动模块是否已安装。
- **四重防变砖护栏**：FDT 二进制魔数校验 → `compatible` 跨模组匹配校验 → `fdtoverlay` 离线真实合并预演 → 独立写入 `LABEL JetsonTestCustom` 并完整保留原厂 `primary` 回退项与 `/boot/extlinux/backups/` 历史备份。
- **一键回滚**：随时可恢复到最近备份（`--dtb-rollback latest`）或切回原厂默认启动项（`--dtb-rollback primary`）。

```bash
# 查看当前生效设备树、Overlay 与 GMSL2 驱动状态
python3 -m factory_test.toolbox --action dtb

# 一键应用 USB 3.2 + UARTB（自动匹配本机 SKU & JetPack，自动保留现有 GMSL2）
python3 -m factory_test.toolbox --action dtb --dtb-profile usb-uartb

# 离线产线指定本地 board_dts 目录
python3 -m factory_test.toolbox --action dtb --dtb-profile usb-uartb --dtb-repo-dir /path/to/board_dts

# 一键回滚到上一次配置或原厂 primary
python3 -m factory_test.toolbox --action dtb --dtb-rollback latest
```

## 直接运行产测框架

安装为 Python 项目：

```bash
python3 -m pip install -e .
factory-test --config configs/default.yaml --output ./artifacts
```

常用命令：

```bash
sudo factory-test --board C1902 --sn C1902-000123
sudo factory-test --config configs/C1902.yaml --only gpu_stress --gpu-duration 300
factory-test --only system,dmesg
factory-test --skip ethernet
factory-test --list-tests
factory-test --no-prepare-env --only system
```

退出码含义：

- `0`：PASS（允许存在 WARN）
- `1`：存在 FAIL 或 ERROR
- `2`：启动、参数或配置错误

## 开发验证

```bash
python3 -m pytest -q
python3 -m compileall -q factory_test
git diff --check
```
