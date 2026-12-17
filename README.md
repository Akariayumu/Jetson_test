# Jetson Factory Test & Toolbox

<p align="center">
  <strong>面向 NVIDIA Jetson Orin 系列（Orin Nano / Orin NX / AGX Orin）的一站式环境配置、AI 端到端验证、全芯片满载烤机、局域网 Web Jtop 与安全设备树管理工具</strong>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/JetPack-5%20%7C%206%20%7C%207.2%20(R39)-76b900?style=flat-square&logo=nvidia&logoColor=white" alt="JetPack Support" />
  <img src="https://img.shields.io/badge/TensorRT-8%20%7C%2010%20%7C%2011.4-22c55e?style=flat-square" alt="TensorRT Support" />
  <img src="https://img.shields.io/badge/CUDA-12%20%7C%2013.2-0ea5e9?style=flat-square" alt="CUDA Support" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3b82f6?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/Tests-83%20Passed-10b981?style=flat-square" alt="Tests" />
</p>

<p align="center">
  <img src="docs/images/web_jtop_dashboard.png" alt="Jetson Web Jtop LAN Dashboard" width="100%" />
</p>

---

## 核心特性总览

| 能力模块 | 亮点说明 | 适用平台 |
|---|---|---|
| **系统信息与启动自检** | 一键面板展示型号、SN、JetPack/L4T/CUDA/NVCC/TensorRT（兼容 `libnvinfer11`）、功耗模式、内存与磁盘 | JetPack 5 / 6 / 7.2+ |
| **全芯片满载烤机** | 内置 cuBLAS FP16 Tensor Core GEMM（零 GitHub 外网依赖）+ CPU `matrixprod` + **Orin NX/AGX 自动双 DLA 并发**（Orin Nano 自动跳过）+ **可选解锁峰值电流测极限功耗** + 15s 降温恢复与 `TJ` 急停看门狗 | Orin Nano / NX / AGX |
| **局域网 Web Jtop（可选）** | 零第三方 Python 依赖，直读内核 `sysfs` / `tegrastats`（不受版本映射限制，且与原版 `jtop` 互不冲突）；默认端口 `1234`，提供实时曲线、CSV 导出、网页硬件控制（功耗模式/锁频/风扇）、**单端口内嵌 `ttyd` Web 终端**与 `systemd` 开机自启 | 任意局域网 PC / 手机浏览器 |
| **原版 `jtop` 管理（可选）** | 调用 [`rbonghi/jetson_stats`](https://github.com/rbonghi/jetson_stats) 官方脚本（`uv` 独立环境），支持一键安装、升级、卸载与免 `sudo` 运行（上游 `master` 已支持 JetPack 7.2 / L4T R39） | 本机 / SSH 终端 |
| **安全设备树管理（DTB/DTBO）** | 自动识别模组 SKU（含 Nano 量产 `p3767-0003` 与 DevKit `p3767-0005`）与 L4T 版本，对接 [`Akariayumu/board_dts`](https://github.com/Akariayumu/board_dts) 一键应用 USB 3.2 / UARTB，**自动保留并预合并校验 GMSL2 Overlay**，四重防变砖 + 一键回滚 | C1901 / C1902 / C1903 / C2401 等载板 |
| **YOLO Python & C++ 验证** | Python `uv` 自动配置 GPU 环境；C++ 端到端推理自动兼容 **TensorRT 10 与 TensorRT 11（Strongly Typed FP16/FP32）**，输出检测框图片与 JSON 报告 | JetPack 6 / 7.2+ |

---

## 整体架构

```mermaid
flowchart LR
    Entry["./start_factory_test.sh<br/>只读启动自检 + 交互菜单 [0-9]"]

    subgraph Base["基础配置与 AI 验证"]
        M1["1. 系统信息面板"]
        M2["2-3. Ubuntu 换源 & 基础依赖"]
        M4["4. YOLO Python (uv + CUDA)"]
        M5["5. YOLO C++ (TRT 10/11 FP16/FP32)"]
    end

    subgraph Stress["6. 全芯片满载烤机"]
        GEMM["GPU: 内置 cuBLAS FP16 GEMM"]
        CPU["CPU: matrixprod (留 CPU0 调度)"]
        DLA["NX/AGX: 自动 2×NVDLA FP16<br/>Nano: 自动跳过"]
        Peak["可选: 解锁峰值电流 (auto-restore)<br/>+ 温控急停 + 15s 降温观察"]
    end

    subgraph WebJtop["7. 可选局域网 Web Jtop (:1234)"]
        Col["sysfs / proc 1Hz 采集<br/>CPU/GPU/EMC/功耗/OC/温区"]
        Ctrl["硬件控制: nvpmodel / 锁频 / 风扇"]
        Term["单端口 /terminal/ 反向代理<br/>127.0.0.1 ttyd (系统登录)"]
    end

    subgraph DTB["8-9. 设备树切换 & 原版 jtop 管理"]
        BoardDTS["8. Akariayumu/board_dts<br/>USB 3.2 / USB+UARTB (在线或离线)"]
        GMSL["自动保留 GMSL2 .dtbo<br/>fdtoverlay 合并预演 + .ko 检查"]
        Boot["隔离 LABEL JetsonTestCustom<br/>完整保留 primary 回退与备份"]
        Jtop["9. rbonghi/jetson_stats 官方脚本<br/>uv 独立环境一键安装 / 升级 / 卸载"]
    end

    Entry --> Base
    Entry --> Stress
    Entry --> WebJtop
    Entry --> DTB
    Stress -. "实时进度/温度横幅联动" .-> WebJtop
    DTB -. "顶栏只读展示当前 DTB/Overlay" .-> WebJtop
```

---

## 快速上手

```bash
git clone https://github.com/Akariayumu/Jetson_test.git
cd Jetson_test
./start_factory_test.sh
```

交互主菜单：

```text
1. 查看 Jetson / JetPack / CUDA 信息
2. 切换 Ubuntu 软件源（保留 NVIDIA 源）
3. 安装基础开发和诊断环境
4. 创建 YOLO Python 虚拟环境（自动识别 JetPack）
5. 创建 YOLO C++ / TensorRT 环境
6. 运行满载烤机并记录温度曲线（NX自动含双DLA，可选解锁峰值电流）
7. 局域网 Web Jtop（可选安装：监控 / 控制 / Web 终端，默认端口 1234）
8. 设备树配置（USB3.2 / UARTB / GMSL2 一键切换与回滚）
9. 安装/升级/卸载原版 jtop（jetson-stats 官方脚本）
0. 退出
```

非交互命令行快捷用法：

```bash
# 查看硬件与软件栈信息
python3 -m factory_test.toolbox --action info

# 安装基础环境 / 准备 YOLO C++ (TRT 10/11 自动兼容)
python3 -m factory_test.toolbox --action base --yes
python3 -m factory_test.toolbox --action yolo-cpp --workspace ~/jetson-workspace --yes

# 满载烤机（Orin NX 自动启用 CPU+GPU+双DLA；Orin Nano 自动 CPU+GPU）
python3 -m factory_test.toolbox --action basic-test --duration-minutes 10 --yes
# 可选解锁峰值电流测最大功耗（测试结束或中断自动恢复出厂限流）
python3 -m factory_test.toolbox --action basic-test --duration-minutes 5 --unlock-peak-current --yes

# 可选安装局域网 Web Jtop 开机自启（监控 + 硬件控制 + ttyd 终端，端口 1234）
python3 -m factory_test.toolbox --action web-jtop --web-control --web-terminal --install-web-service --yes

# 一键应用 board_dts 载板设备树（USB 3.2 + UARTB），自动保留现有 GMSL2 Overlay
python3 -m factory_test.toolbox --action dtb --dtb-profile usb-uartb

# 可选通过官方脚本一键安装或升级原版 jtop（与局域网 Web Jtop 并存）
python3 -m factory_test.toolbox --action jtop --yes
```

---

## 功能实机展示

### 1. 终端信息面板、设备树状态与烤机温度曲线

<p align="center">
  <img src="docs/images/toolbox_cli_showcase.png" alt="Jetson_test CLI Info, DTB Status and Stress Summary" width="100%" />
</p>

---

### 2. 局域网 Web Jtop + 单端口内嵌 `ttyd` Web 终端（可选安装，端口 `1234`）

零第三方 Python 依赖，直接读取内核 `sysfs / hwmon / ina3221` 与 `tegrastats`，在 **JetPack 6 / 7.2（L4T R39）** 上开箱即用；默认不随基础环境强制安装，通过菜单 `7` 按需安装/卸载（总内存占用仅 **~14 MB**），且可与菜单 `9` 安装的社区原版 `jtop`（`rbonghi/jetson_stats`）并存运行：

- **实时遥测**：8 核独立负载与频率、GPU/EMC 频率、RAM/磁盘/网卡速率、9 温区、`ina3221` 三轨功率/电压/电流、风扇 PWM/RPM、`OC1–OC3` 过流事件增量、5 分钟 Canvas 趋势图与一键导出 CSV。
- **网页硬件控制**（`--allow-control`）：一键切换 `/etc/nvpmodel.conf` 全部功耗模式、锁频/动态调频、风扇静音（自动切 `user_space` 防内核拉回）/自动（恢复 `step_wise` + `nvfancontrol`）/满速及 PWM 滑块；支持可选 `--token` 鉴权。
- **单端口内嵌 Web 终端**（`--with-terminal`）：`ttyd` 仅监听 `127.0.0.1` 回环，经 `1234` 端口 `/terminal/` HTTP + WebSocket 透明代理，默认走系统 `/usr/bin/login` 登录，支持底部抽屉分屏、增高、全屏与 `?terminal=1` 直达。

<p align="center">
  <img src="docs/images/web_jtop_terminal.png" alt="Jetson Web Jtop with Embedded ttyd Terminal" width="100%" />
</p>

```bash
# 仅本次启动只读监控（无需 root 与 ttyd）
python3 -m factory_test.web_jtop --port 1234

# 一键安装并启动 systemd 开机自启（监控 + 硬件控制 + ttyd 终端）
sudo python3 -m factory_test.web_jtop --install-service --port 1234 --allow-control --with-terminal

# 卸载开机自启服务
sudo python3 -m factory_test.web_jtop --uninstall-service
```

---

### 3. 全芯片满载烤机（CPU + GPU GEMM + NX 双 DLA，可选解锁峰值电流）

- **自动硬件分流**：检测到 `/dev/nvhost-ctrl-nvdla0/1` 且非 Orin Nano 时自动运行 **CPU + GPU + 2×DLA**；Orin Nano 自动跳过 DLA 仅跑 **CPU + GPU**。
- **零外网自包含**：内置 [gpu_gemm_burn.cu](examples/gpu_gemm_burn/gpu_gemm_burn.cu)（cuBLAS FP16 Tensor Core `4096×4096` GEMM，本地 `nvcc` 3 秒编译缓存）与纯 Python 生成的 100% NVDLA 原生 FP16 ONNX（[dla_model.py](factory_test/utils/dla_model.py)，兼容 TRT 8/10/11）。
- **可选解锁峰值电流**：默认关闭；开启 `--unlock-peak-current` 时临时放开 `ina3221` 限流（默认 `2120 / 2520 mA`，设硬安全上限）、温控急停自动收紧至 `88°C`，并通过 `finally` + 信号处理确保 100% 恢复出厂值。

**Orin NX 16GB Super（`MAXN_SUPER` + JetPack 7.2.2）实机对比：**

| 测试模式 | 负载组合 | GPU GEMM 算力 | 双 DLA 并发 | 整机功耗（均值 / 峰值） | 最高 `TJ` / 10s 降温 | `OC2 / OC3` | 电流限值恢复 |
|---|---|---|---|---|---|---|---|
| **标准满载** | `CPU + GPU + 2×DLA` | `5.61 TFLOPS`（峰 `6.00`） | `143.6 FPS` | `35.60 W / 36.14 W` | `52.9°C` / `-5.6°C` | `0 / 1750` | 保持出厂 `2096/2096 mA` |
| **解锁峰值电流** | `CPU + GPU + 2×DLA` | **`6.32 TFLOPS`**（`+12.7%`） | `145.6 FPS` | **`37.27 W / 39.65 W`** | `54.4°C` / `-5.9°C` | `99 / 130` | **`2120/2520 → 2096/2096 mA`** |

---

### 4. 设备树管理与一键切换（对接 `board_dts` + 自动兼容 GMSL2）

采用 **「基础载板 DTB（来自 `Akariayumu/board_dts`）+ 相机 Overlay（`.dtbo`）解耦组合」**，避免与 `jetson-io` 互相覆盖：

```mermaid
flowchart LR
    A["识别本机 SKU & L4T<br/>p3767-0000..0005 + R35/36/39"] --> B["拉取/离线读取 board_dts<br/>USB 3.2 或 USB 3.2 + UARTB"]
    B --> C["四重防变砖校验<br/>1. FDT 魔数 2. SKU 匹配<br/>3. fdtoverlay 合并预演 4. .ko 检查"]
    C --> D["备份 extlinux.conf<br/>保留原厂 primary 回退项<br/>写入独立 LABEL JetsonTestCustom"]
    D --> E["手动 sudo reboot 生效<br/>随时支持 --dtb-rollback 回滚"]
```

**Orin NX 16GB Super（JetPack 7.2.2）真实应用 `usb-uartb` 并重启实测验证：**

| 检查项 | 替换前（原厂 DTB + GMSL2） | 替换并重启后（`JetsonTestCustom`） |
|---|---|---|
| **USB 3.2 `phy-names` / `usb3-2`** | 无 `usb3-2` / `disabled` | **`usb3-2` 已加入 / `okay`**（原有 10G Hub/外设零异常） |
| **UARTB（`/dev/ttyTHS3`）** | 不存在 / `serial@3110000 disabled` | **`/dev/ttyTHS3` 就绪**，`UART2_TX/RX/RTS/CTS` 全部绑定 `uartb` |
| **GMSL2（`zuojisi` MAX96724）** | 已加载 | **完整保留并正常叠加**，`z_max96724` 与 4 路 `z_ar0820` 正常触发探测 |
| **防变砖与回退** | 仅 `primary` + `JetsonIO` | 跨模组 Nano DTB 自动拦截；原厂 `primary`、原 `JetsonIO` 与备份完整保留 |

```bash
# 查看当前生效设备树、Overlay 与 GMSL2 驱动状态
python3 -m factory_test.toolbox --action dtb

# 一键应用 USB 3.2 + UARTB（自动匹配 SKU & JetPack，自动保留现有 GMSL2）
python3 -m factory_test.toolbox --action dtb --dtb-profile usb-uartb

# 离线产线使用本地 board_dts 目录
python3 -m factory_test.toolbox --action dtb --dtb-profile usb-uartb --dtb-repo-dir /path/to/board_dts

# 一键回滚到最近备份或原厂 primary
python3 -m factory_test.toolbox --action dtb --dtb-rollback latest
python3 -m factory_test.toolbox --action dtb --dtb-rollback primary
```

---

### 5. YOLO Python & YOLO C++ / TensorRT 11 端到端实图验证

- **YOLO Python**（菜单 `4`）：自动识别 JetPack 7（含 L4T R39），用 `uv` 创建独立虚拟环境安装 PyTorch CUDA + Ultralytics 并验证 `cuda:0` 推理。
- **YOLO C++ / TensorRT**（菜单 `5`）：自动探测 `trtexec` 是否支持 `--fp16`（兼容 TensorRT 10 与已移除 `--fp16` 的 **TensorRT 11.4 Strongly Typed**），C++ 推理器原生支持 `FP32` 与 `FP16` 张量 I/O，实测 Orin NX + TensorRT 11.4.1 单帧 `bus.jpg` 推理耗时 **`7.605 ms`**（检出 5 目标：4 person + 1 bus）。

<p align="center">
  <img src="docs/images/yolo_cpp_bus.jpg" alt="YOLOv8n C++ TensorRT 11.4 Detection Output" width="460" />
</p>

默认输出目录：
- `~/jetson-workspace/yolo-cpp/demo_output/bus_yolov8n_cpp.jpg`（带检测框图片）
- `~/jetson-workspace/yolo-cpp/demo_output/bus_yolov8n_cpp.jpg.json`（结构化类别、置信度、耗时 JSON）

---

## 直接运行产测框架与开发验证

```bash
# 安装为命令行工具（factory-test / jetson-toolbox / jetson-web-jtop）
python3 -m pip install -e .

# 按板型或指定模块运行产测
sudo factory-test --board C1902 --sn C1902-000123
sudo factory-test --config configs/dual_stress.yaml --only gpu_stress --gpu-duration 300
factory-test --only system,dmesg
factory-test --list-tests
```

退出码：`0` = PASS（允许 WARN），`1` = FAIL / ERROR，`2` = 参数或配置错误。

开发测试验证：

```bash
python3 -m pytest -q
python3 -m compileall -q factory_test
git diff --check
```
