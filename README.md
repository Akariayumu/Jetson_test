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
6. 运行 CPU/GPU 双烤并记录温度曲线（默认 10 分钟）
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

## CPU/GPU 双烤

菜单第 6 项允许手动输入分钟数，直接回车默认 10 分钟：

```bash
python3 -m factory_test.toolbox \
  --action basic-test \
  --duration-minutes 10 \
  --yes
```

测试同时运行 `stress-ng` 与 `gpu_burn`，并每秒采集：

- CPU/GPU 利用率
- RAM 使用量
- CPU、GPU、SoC、TJ 等温区
- VDD 输入和各电源轨功耗
- GPU GFLOP/s 与计算错误

`strict_duration: true` 会为 CUDA 初始化预留 `startup_grace`（默认 10 秒），
到达“设置时间 + 初始化时间”后终止整个 gpu_burn 进程组，避免 CUDA 清理
阶段长期拖延。利用率只按有效压测窗口判定，温度和功耗峰值仍覆盖完整过程。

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
