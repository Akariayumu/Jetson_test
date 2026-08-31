# Jetson Factory Test

面向 NVIDIA Jetson 载板的配置驱动产测框架（当前为 V0.4）。

## 数字菜单工具箱

不带参数运行启动脚本会进入数字菜单：

```bash
./start_factory_test.sh
```

菜单提供 Jetson/JetPack/CUDA 信息、Ubuntu 换源（自动备份且不修改 NVIDIA
源）、基础开发环境、YOLO C++/TensorRT 工作区、10 分钟 CPU/GPU 双烤、
其他压力测试和网络诊断。Python YOLO 入口会自动识别 JetPack：JetPack 6
暂不自动安装；JetPack 7 使用隔离环境和 `uv` 安装 CUDA 版 PyTorch、
torchvision 与 Ultralytics，并在完成后执行真实 CUDA 运算验证。

安装项目后也可以通过命令或非交互方式调用：

```bash
jetson-toolbox
jetson-toolbox --action info
jetson-toolbox --action base --yes
jetson-toolbox --action yolo-cpp --workspace ~/jetson-workspace
jetson-toolbox --action yolo-python --python-index tuna
jetson-toolbox --action info
jetson-toolbox --action basic-test
jetson-toolbox --action base --dry-run
```

压力测试会再次确认；换源前会为每个修改的 Ubuntu 源文件建立带时间戳的
备份。YOLO C++ 环境会验证 CUDA、TensorRT 和 OpenCV，并生成独立 CMake
工作区，默认位置为 `~/jetson-workspace/yolo-cpp`。

JetPack 7 的 Python 环境默认使用 PyPI，也可通过 `--python-index tuna` 或
`--python-index aliyun` 切换镜像。CUDA 验证失败时操作会返回失败，不会把
CPU 版 PyTorch 误报为可用环境。默认环境位于
`~/jetson-workspace/yolo-python/.venv`。

如果该虚拟环境已经存在，工具会先验证 `torch`、Ultralytics、CUDA 可用性
及一次实际 CUDA 张量运算；验证通过便跳过重复安装。随后下载/复用官方
`yolov8n.pt` 和 `bus.jpg`，执行一张图片的 GPU 推理。标注图片与包含模型
加载、预处理、推理、后处理和总耗时的 JSON 位于：

```text
~/jetson-workspace/yolo-python/demo_output/bus_yolov8n.jpg
~/jetson-workspace/yolo-python/demo_output/yolov8_benchmark.json
```

演示会先执行一次 CUDA 预热，再对第二次推理计时；同时检查模型参数确实位于
`cuda:0`。若 PyTorch wheel 未包含设备的原生架构（例如 Orin 的 `sm_87`），
结果会标记为 `PASS_WITH_COMPATIBILITY_WARNING`，而不是静默宣称完全兼容。

YOLO C++ 环境也会执行模型级验证：优先加载已有
`models/yolov8n_fp16.engine`；若不存在或与当前 TensorRT/GPU 不兼容，则
下载官方 `yolov8n.onnx`，通过 `trtexec --fp16` 重新构建 engine，然后以
随机输入执行恰好一次 GPU 推理。`trtexec` 会在终端显示延迟，结构化时序及
层信息分别保存到：

```text
~/jetson-workspace/yolo-cpp/demo_output/tensorrt_times.json
~/jetson-workspace/yolo-cpp/demo_output/tensorrt_layers.json
```

仓库同时包含一套已经验证的预构建模型：

```text
models/tensorrt/orin-sm87-jp7.2-trt10.16.2/yolov8n.onnx
models/tensorrt/orin-sm87-jp7.2-trt10.16.2/yolov8n_fp16.engine
models/tensorrt/orin-sm87-jp7.2-trt10.16.2/manifest.json
```

它面向 Orin `sm_87`、JetPack 7.2.1、CUDA 13.2 和 TensorRT 10.16.2。
第 5 项会下载官方 `bus.jpg`，执行完整的 C++ OpenCV 预处理、TensorRT
推理、YOLOv8 输出解析、分类别 NMS 和画框，并把检测图片保存到
`~/jetson-workspace/yolo-cpp/demo_output/bus_yolov8n_cpp.jpg`。
YOLO C++ 配置会显式使用 `CMAKE_CUDA_ARCHITECTURES=87`，并自动修复旧构建
目录中遗留的空缓存；其他 GPU 可用 `--cuda-arch` 覆盖。工具还会从
`/usr/local/cuda/bin/nvcc` 等 Jetson 常见位置查找 CUDA 编译器并把绝对路径
传给 CMake，不要求用户额外修改 `PATH`。
每次配置使用 CMake 的 `--fresh` 模式，只清理生成的 CMake 缓存，避免先前
配置中断留下的 `COMPILER-NOTFOUND` 或空编译特性继续影响下一次构建。
用户 `git clone` 后，工具会校验 SHA-256，再尝试反序列化并推理；匹配便直接
使用，不匹配则用同目录 ONNX 在用户设备上重建，避免错误复用二进制 engine。

菜单第 6 项会提示填写压测时间（单位为分钟，直接回车默认 10 分钟），并通过
`sudo` 同时运行 `stress-ng` 与 `gpu_burn`。也可在非交互模式中使用
`--duration-minutes 5` 指定时间。开始前
用 `jetson_clocks --store` 保存当前状态，再以 `jetson_clocks --fan` 锁定
CPU/GPU/EMC 最大频率并将风扇开到最大，结束或异常退出后执行 `--restore`。
每秒 tegrastats 原始记录和 `temperature_curve.csv` 会与 JSON 报告一起保存
；测试结束时终端还会显示 GPU/CPU 温度迷你曲线、MAX、P90 和配置阈值，
JSON 中保存 `temperature.<zone>.max_c` 与 `temperature.<zone>.p90_c`。
在本次 `artifacts/` 目录中；终端同时每秒打印 CPU/GPU 利用率、所有温区
温度和 VDD_IN 输入功耗。

## 快速开始

```bash
python3 -m pip install -e .
factory-test --config configs/default.yaml --output ./artifacts
```

也可以直接通过启动脚本运行，所有参数都会原样传递给产测程序：

```bash
./start_factory_test.sh --board C1902 --sn C1902-000123
./start_factory_test.sh --list-tests
```

在 Jetson 上执行完整的硬件检查通常需要 root 权限：

```bash
sudo factory-test --board C1902 --sn C1902-000123
```

如果以普通用户交互运行且检测到缺少环境依赖，程序会询问是否立即通过
`sudo` 安装并继续。非交互运行不会等待输入。

启动时程序会根据本次启用的模块检查环境。缺少的 apt 软件包会自动安装；
GPU 压测启用时还会自动安装 JetPack/CUDA，并获取、编译和安装 gpu_burn。
首次准备 CUDA 环境可能耗时较长且需要网络连接。离线或维护场景可以使用：

```bash
factory-test --no-prepare-env --only system
```

默认从维护中的 `wilicc/gpu-burn` 获取源码，并以 `compute_87` 构建，适配
Jetson Orin 及 JetPack 6.2 的 CUDA 12.6。配置成旧版 Jetson fork 时，其中
写死的 `compute_50` 也会在构建前自动修正；如用于其他 GPU，可通过
`gpu_burn_compute` 配置覆盖。

可用参数：

```bash
factory-test --help
factory-test --only system,dmesg
factory-test --skip ethernet
factory-test --list-tests
```

每次运行会创建独立目录，生成 `result.json`、`factory.log`、
`commands.log` 以及原始命令输出。程序退出码为 0 表示最终 PASS，1 表示
存在 FAIL/ERROR，2 表示启动或配置错误。

## 已实现模块

- system、dmesg、PCIe、Ethernet
- NVMe 枚举、SMART 和可选文件级 fio
- USB 枚举、拓扑、链路速度和可选文件级 fio
- CPU/内存 stress-ng 验证
- Linux thermal zone 温度阈值检查
- 10 分钟 CUDA gpu_burn 压测及 tegrastats 指标采集

fio 不接受 `/dev/*` 裸设备。测试文件默认必须已经存在；写入负载还需在
对应配置中明确设置 `allow_write: true`。

## CUDA 压力测试

使用支持现代 CUDA Driver API 的 `wilicc/gpu-burn`。正常通过
`sudo factory-test` 启动时会自动完成以下环境准备；也可以手动执行：

```bash
git clone https://github.com/wilicc/gpu-burn.git
cd gpu-burn
make COMPUTE=87
sudo install -d /opt/jetson-gpu-burn
sudo install -m 0755 gpu_burn /opt/jetson-gpu-burn/gpu_burn
sudo install -m 0644 compare.fatbin /opt/jetson-gpu-burn/compare.fatbin
```

随后运行：

```bash
sudo factory-test --config configs/C1902.yaml --only gpu_stress --sn TEST-001
```

可用 `--gpu-duration 300` 临时把 GPU 压测改为 300 秒，而无需修改 YAML。

默认持续 600 秒，每秒采集 GPU/CPU 利用率、RAM、各温区温度和 VDD
指标。`strict_duration: true` 会在“设定时间 + `startup_grace`（默认 10 秒
CUDA 初始化时间）”到达时终止整个 `gpu_burn` 进程组，避免 CUDA 清理阶段
继续拖延测试；GPU 利用率从检测到实际负载后开始统计。
功耗，汇总最小值、最大值及平均值写入 `result.json`，原始数据保存在
`tegrastats_gpu_stress.log`。`configure_power` 会执行 `nvpmodel -m 2` 和
`jetson_clocks --fan`，只应为对应 SOM 验证模式编号后启用。
