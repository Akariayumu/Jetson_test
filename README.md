# Jetson Factory Test

面向 NVIDIA Jetson 载板的配置驱动产测框架（当前为 V0.4）。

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

默认持续 600 秒，每秒采集 GPU/CPU 利用率、RAM、各温区温度和 VDD
功耗，汇总最小值、最大值及平均值写入 `result.json`，原始数据保存在
`tegrastats_gpu_stress.log`。`configure_power` 会执行 `nvpmodel -m 2` 和
`jetson_clocks --fan`，只应为对应 SOM 验证模式编号后启用。
