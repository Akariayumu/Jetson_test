# Jetson 载板 Factory-Test 一键产测程序技术实现指南

## 1. 项目目标

开发一个运行于 Jetson Ubuntu / Jetson Linux 上的一键载板测试程序：

```bash
sudo factory-test
```

程序自动完成：

```text
识别载板
 ↓
加载对应配置
 ↓
获取系统基线
 ↓
执行接口测试
 ↓
执行性能测试
 ↓
执行联合压力测试
 ↓
检查新增 dmesg 错误
 ↓
生成 PASS / FAIL
 ↓
保存 JSON / HTML / 日志
```

目标不是简单执行若干 Linux 命令，而是形成一套：

> **可配置、可扩展、可追踪、可判定、可自动化的 Jetson 载板测试框架。**

---

## 2. 推荐技术栈

第一版建议：

```text
Python 3.10+
PyYAML
psutil
subprocess
dataclasses
logging
jinja2
```

系统工具依赖：

```text
fio
iperf3
ethtool
pciutils
usbutils
v4l-utils
i2c-tools
stress-ng
nvme-cli
lm-sensors
```

Jetson 自带或者 BSP 提供：

```text
tegrastats
nvpmodel
jetson_clocks
```

安装依赖：

```bash
sudo apt update

sudo apt install -y \
    python3 \
    python3-pip \
    fio \
    iperf3 \
    ethtool \
    pciutils \
    usbutils \
    v4l-utils \
    i2c-tools \
    stress-ng \
    nvme-cli

pip3 install pyyaml psutil jinja2
```

---

## 3. 总体架构

建议不要写成一个几千行的 `factory_test.py`，使用模块化结构：

```text
jetson-factory-test/
│
├── factory_test/
│   ├── __init__.py
│   ├── main.py
│   │
│   ├── core/
│   │   ├── runner.py
│   │   ├── result.py
│   │   ├── context.py
│   │   ├── command.py
│   │   ├── logger.py
│   │   └── exceptions.py
│   │
│   ├── tests/
│   │   ├── base.py
│   │   ├── system_info.py
│   │   ├── boot_log.py
│   │   ├── usb.py
│   │   ├── ethernet.py
│   │   ├── pcie.py
│   │   ├── nvme.py
│   │   ├── camera.py
│   │   ├── display.py
│   │   ├── i2c.py
│   │   ├── gpio.py
│   │   ├── uart.py
│   │   ├── spi.py
│   │   ├── fan.py
│   │   ├── cpu.py
│   │   ├── memory.py
│   │   ├── gpu.py
│   │   ├── thermal.py
│   │   └── stress.py
│   │
│   ├── fixtures/
│   │   ├── mcu.py
│   │   └── serial_protocol.py
│   │
│   ├── reports/
│   │   ├── json_report.py
│   │   ├── html_report.py
│   │   └── templates/
│   │
│   └── utils/
│       ├── tegra.py
│       ├── pci.py
│       ├── usb.py
│       └── sysfs.py
│
├── configs/
│   ├── default.yaml
│   ├── C1901.yaml
│   ├── C1902.yaml
│   └── C19022.yaml
│
├── whitelist/
│   └── dmesg.yaml
│
├── scripts/
│   └── install.sh
│
├── tests/
│
├── pyproject.toml
└── README.md
```

核心原则：

> 每一种硬件功能 = 一个独立测试模块。

以后增加 CAN、RS485、第二张网卡等接口，不需要修改主程序架构。

---

## 4. 核心运行模型

程序内部维护一个 `TestContext`：

```python
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

@dataclass
class TestContext:
    serial_number: str
    board_name: str
    board_revision: str

    config: dict

    output_dir: Path

    start_time: datetime

    dmesg_before: str

    results: list
```

所有测试模块共享这个 Context。

---

## 5. 统一测试结果模型

所有模块不能随意返回字符串，统一使用结构化结果：

```python
from dataclasses import dataclass, field
from enum import Enum

class Status(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"
    SKIP = "SKIP"
    ERROR = "ERROR"

@dataclass
class TestResult:
    name: str
    status: Status
    duration: float
    metrics: dict = field(default_factory=dict)
    message: str = ""
    errors: list[str] = field(default_factory=list)
    attachments: list[str] = field(default_factory=list)
```

例如 Ethernet 测试：

```python
TestResult(
    name="ethernet.eth0",
    status=Status.PASS,
    duration=12.4,
    metrics={
        "speed_mbps": 1000,
        "tx_mbps": 941.2,
        "rx_mbps": 938.5,
        "crc_delta": 0
    },
    message="Ethernet test passed"
)
```

不要只记录：

```text
网卡 OK
```

结构化结果后续才能支持数据库、统计分析和批次质量追踪。

---

## 6. Test Module 统一接口

建立基础测试类：

```python
class BaseTest:
    name = "base"

    def prepare(self, ctx):
        pass

    def run(self, ctx) -> TestResult:
        raise NotImplementedError

    def cleanup(self, ctx):
        pass
```

例如：

```python
class UsbTest(BaseTest):
    name = "usb"

    def run(self, ctx):
        ...
```

Runner 不需要知道 USB 的具体测试过程，只负责统一调用。

---

## 7. Test Runner

核心 Runner 逻辑：

```python
for test in enabled_tests:
    try:
        test.prepare(ctx)
        result = test.run(ctx)

    except Exception as e:
        result = TestResult(
            name=test.name,
            status=Status.ERROR,
            duration=0,
            errors=[str(e)]
        )

    finally:
        test.cleanup(ctx)

    ctx.results.append(result)
    print_result(result)
```

最终结果：

```python
if any(
    r.status in [Status.FAIL, Status.ERROR]
    for r in ctx.results
):
    final = "FAIL"
else:
    final = "PASS"
```

---

## 8. Command 执行封装

不要在每个模块里面直接大量调用 `subprocess.run()`。

建立统一接口：

```python
@dataclass
class CommandResult:
    returncode: int
    stdout: str
    stderr: str
    duration: float

def run_command(
    cmd: list[str],
    timeout=30,
    check=False
) -> CommandResult:
    ...
```

统一处理：

- timeout
- stdout
- stderr
- return code
- duration
- logging
- exceptions

例如：

```python
r = run_command([
    "ethtool",
    "eth0"
])
```

所有命令执行记录建议保存到：

```text
commands.log
```

---

## 9. 配置驱动

不同载板不要硬编码在测试程序中。

例如：

```text
configs/C1902.yaml
```

示例：

```yaml
board:
  name: C1902
  revisions:
    - A1
    - A2

tests:

  system:
    enabled: true

  usb:
    enabled: true

    ports:
      - name: USB3_FRONT_1
        expected_speed_mbps: 5000
        min_read_mbps: 250

      - name: USB3_FRONT_2
        expected_speed_mbps: 5000
        min_read_mbps: 250

  ethernet:
    enabled: true

    interfaces:
      - name: eth0
        expected_speed: 1000
        min_tx_mbps: 850
        min_rx_mbps: 850
        max_crc_delta: 0

  nvme:
    enabled: true

    devices:
      - device: /dev/nvme0n1
        expected_width: 4
        min_link_speed_gts: 8
        min_read_mbps: 1000

  camera:
    enabled: true

    devices:
      - /dev/video0
      - /dev/video1

    frame_count: 300

  cpu:
    enabled: true
    duration: 60

  gpu:
    enabled: true

  stress:
    enabled: true
    duration: 180

thermal:
  max_cpu_temp: 85
  max_gpu_temp: 85
  max_soc_temp: 90
```

这样：

- C1901
- C1902
- C19022

都可以使用同一套程序，只替换 YAML。

---

## 10. 自动识别载板

理想方案是在载板 EEPROM 中保存：

```text
BOARD=C1902
REV=A2
SN=C1902A22608210031
```

程序启动时：

```python
board = detect_board()
```

然后自动加载：

```text
configs/C1902.yaml
```

如果暂时没有 EEPROM，可以通过 Device Tree 获取：

```bash
cat /proc/device-tree/model
```

也可以在自定义 DTS 中加入：

```text
carrier-board
board-revision
board-id
```

---

## 11. CLI 设计

基本执行：

```bash
sudo factory-test
```

手动指定：

```bash
sudo factory-test \
    --sn C1902-000123 \
    --board C1902
```

单项测试：

```bash
sudo factory-test --only usb
```

多个模块：

```bash
sudo factory-test \
    --only usb,nvme,ethernet
```

跳过压力测试：

```bash
sudo factory-test --skip stress
```

调试模式：

```bash
sudo factory-test --debug
```

建议支持：

```text
--sn
--board
--config
--only
--skip
--profile
--quick
--full
--debug
--no-html
--output
--fixture-port
```

---

## 12. System Info 模块

首先采集系统基础信息：

```bash
uname -a
cat /etc/nv_tegra_release
cat /proc/device-tree/model
nvpmodel -q
free -m
lsblk
```

结构化保存：

```json
{
  "som": "Jetson Orin Nano 8GB",
  "carrier": "C1902",
  "revision": "A2",
  "l4t": "R36.x",
  "kernel": "5.15.x",
  "memory_mb": 7620
}
```

作用主要是验证：

- SOM 是否正确
- BSP 是否正确
- Kernel 是否正确
- DTB 是否正确
- Power Mode 是否正确
- RAM 容量是否符合预期

---

## 13. dmesg 基线机制

测试前：

```bash
dmesg --color=never
```

保存：

```text
dmesg_before.log
```

测试完成后：

```bash
dmesg --color=never
```

保存：

```text
dmesg_after.log
```

推荐更进一步：

```bash
dmesg -w
```

在整个测试期间后台持续采集。

这样可以准确知道哪一个测试模块产生了错误。

---

## 14. dmesg 规则引擎

建立：

```text
whitelist/dmesg.yaml
```

示例：

```yaml
fatal:
  - "kernel panic"
  - "PCIe Bus Error"
  - "I/O error"
  - "controller reset"
  - "NETDEV WATCHDOG"
  - "uncorr_err"

warning:
  - "timeout"
  - "reset"
  - "failed"

ignore:
  - "known harmless BSP message"
```

逻辑：

```text
fatal   -> FAIL
warning -> WARN
ignore  -> IGNORE
```

后续建议升级成 Regex：

```yaml
rules:
  - pattern: ".*PCIe Bus Error.*"
    level: fatal

  - pattern: ".*tegra.*timeout.*"
    level: warning
```

---

## 15. Hardware Manifest

建立：

```text
manifest.yaml
```

描述应存在的硬件。

例如：

```yaml
expected_pci:
  - vendor: "8086"
    device: "1533"
    name: Intel I210

expected_usb:
  - vendor: "2109"
    product: "2817"

expected_block:
  - type: nvme

expected_network:
  - eth0
```

系统启动后首先检查：

```text
Missing Device
Unexpected Device
```

可以快速发现：

- USB HUB 未启动
- I210 未枚举
- NVMe 未识别
- 网卡未创建

---

## 16. USB 测试模块

流程：

```text
识别指定 USB 测试设备
 ↓
确认 USB 拓扑
 ↓
确认链路速度
 ↓
挂载测试 SSD
 ↓
fio 性能测试
 ↓
检查新增 dmesg
```

不要依赖：

```text
/dev/sda
```

建议通过：

- VID
- PID
- Serial

识别 Golden USB SSD。

查看：

```bash
lsusb
lsusb -t
udevadm info
```

需要判断实际速率：

```text
480M
5000M
10000M
```

如果 USB3 设备只协商到 `480M`，应直接判定高速链路异常。

---

## 17. USB fio

不要直接做裸盘破坏性测试。

在测试 SSD 上创建固定测试文件：

```text
/media/testssd/factory_test.bin
```

使用：

```bash
fio \
  --name=usbtest \
  --filename=/media/testssd/factory_test.bin \
  --size=1G \
  --rw=readwrite \
  --bs=1M \
  --direct=1 \
  --output-format=json
```

程序读取 JSON：

```python
data = json.loads(result.stdout)

read_bw = (
    data["jobs"][0]["read"]["bw_bytes"]
    / 1024
    / 1024
)
```

原则：

> 尽量使用工具本身提供的 JSON 输出，不要解析人类可读文本。

---

## 18. PCIe 测试模块

执行：

```bash
lspci -D
lspci -vv -s <BDF>
```

重点解析：

```text
LnkCap
LnkSta
```

例如：

```text
LnkSta:
Speed 16GT/s
Width x4
```

转换成：

```json
{
  "bdf": "0001:01:00.0",
  "speed_gts": 16,
  "width": 4
}
```

按照 YAML 中设定的阈值进行判定。

例如设计要求：

```text
Gen4 x4
```

但检测为：

```text
Gen3 x2
```

即使 NVMe 能正常使用，也应判定 FAIL 或至少 WARN。

---

## 19. NVMe 模块

枚举：

```bash
nvme list -o json
```

检查：

- Model
- Serial
- Firmware
- Capacity

读取 SMART：

```bash
nvme smart-log /dev/nvme0
```

检查：

```text
critical_warning
media_errors
temperature
```

---

## 20. NVMe 性能测试

建议使用文件级 fio。

测试文件：

```text
/mnt/nvme/factory_test.bin
```

项目建议包括：

```text
Sequential Read
Sequential Write
Random Read
```

量产测试可以采用：

```text
15 s × 3
```

主要目标不是跑峰值，而是判断：

- 是否稳定
- 是否掉盘
- 是否 Reset
- 是否出现 AER
- 是否出现 I/O Timeout

---

## 21. Ethernet 模块

流程：

```text
ethtool
 ↓
读取错误计数器 before
 ↓
iperf3 TX
 ↓
iperf3 RX
 ↓
读取错误计数器 after
 ↓
计算 delta
```

基本信息：

```bash
ethtool eth0
```

检查：

```text
Link detected
Speed
Duplex
```

---

## 22. Ethernet 测试服务器

产线准备固定服务器：

```text
192.168.100.1
```

服务器：

```bash
iperf3 -s
```

Jetson：

```bash
iperf3 \
    -c 192.168.100.1 \
    -t 10 \
    -J
```

反向：

```bash
iperf3 \
    -c 192.168.100.1 \
    -R \
    -t 10 \
    -J
```

建议测试网络独立：

```text
192.168.100.0/24
```

避免办公 LAN 流量影响结果。

---

## 23. Ethernet 错误计数

测试前：

```bash
ethtool -S eth0
```

读取：

```text
rx_crc_errors
rx_errors
tx_errors
drops
```

跑完 iperf 再读取一次。

计算：

```python
delta = after - before
```

原则上：

```text
CRC delta > 0 -> FAIL
```

具体以网卡驱动实际暴露的统计字段为准。

---

## 24. Camera 模块

首先：

```bash
v4l2-ctl --list-devices
```

例如针对：

```text
/dev/video0
```

执行：

```bash
v4l2-ctl \
    -d /dev/video0 \
    --stream-mmap \
    --stream-count=300 \
    --stream-to=/dev/null
```

判断：

- return code
- frame count
- timeout
- dmesg 中是否出现 CSI/VI 错误

配置示例：

```yaml
camera:
  devices:
    - device: /dev/video0
      name: CSI0
      width: 1920
      height: 1080
      fps: 30
      frames: 300
```

多 CSI 载板需要：

- 单口测试
- 多摄并行测试

---

## 25. GPIO / UART / SPI / I2C

这些接口最好配合独立测试夹具 MCU。

推荐：

```text
STM32 / RP2040
```

通过：

```text
USB CDC
```

与 Jetson 通讯。

原因是单纯 Jetson 自回环无法完整覆盖：

- 连接器焊接
- 电平转换芯片
- 外部走线
- 上下拉
- 实际 IO Pin

---

## 26. MCU 通信协议

第一版可以采用简单 ASCII：

```text
PING
```

返回：

```text
OK
```

GPIO：

```text
GPIO SET 12 1
GPIO GET 13
```

SPI：

```text
SPI LOOP 1000
```

返回：

```text
PASS 1000 0
```

后续建议升级成 JSON：

```json
{
  "cmd": "gpio_read",
  "pin": 12
}
```

返回：

```json
{
  "status": "ok",
  "value": 1
}
```

---

## 27. CPU 测试

使用：

```bash
stress-ng \
    --cpu 0 \
    --timeout 60s
```

同时采集：

```bash
tegrastats
```

监控：

- CPU Load
- CPU Frequency
- Temperature
- Power

不能只看 `stress-ng` return code。

还应该验证实际 CPU 是否达到预期负载。

---

## 28. tegrastats Monitor

建议单独做一个：

```python
class TegrastatsMonitor:
    ...
```

后台运行：

```bash
tegrastats --interval 1000
```

解析：

```text
RAM
CPU
GR3D_FREQ
Temperature
Power
```

多个测试模块可以共享这个 Monitor。

---

## 29. 统一 Metrics 命名

建议从一开始统一：

```text
cpu.temperature.max
cpu.frequency.min

gpu.temperature.max
gpu.utilization.avg

nvme.read_mbps

eth0.tx_mbps

usb.port1.read_mbps
```

这样以后：

- JSON
- SQLite
- PostgreSQL
- Dashboard

都可以复用。

---

## 30. GPU 测试

推荐两种方式。

### 方式一：CUDA Workload

适合基础 GPU 稳定性检测。

### 方式二：固定 TensorRT Benchmark

更适合 Jetson 产测。

例如：

```bash
trtexec \
    --loadEngine=factory.engine \
    --iterations=500
```

记录：

```text
GPU Compute Time
Throughput
Latency
GPU Utilization
Temperature
```

不同 SOM 应有不同阈值，例如：

```yaml
performance:

  orin_nano_8gb:
    trt_max_latency_ms: 6.5

  orin_nx_8gb:
    trt_max_latency_ms: 4.0
```

---

## 31. Power Mode 检测

所有性能测试前必须统一 Power Mode。

检查：

```bash
nvpmodel -q
jetson_clocks --show
```

否则不同设备性能结果不可直接比较。

---

## 32. Memory 测试

建议：

```bash
stress-ng \
    --vm 2 \
    --vm-bytes 60% \
    --verify \
    --timeout 60s
```

也可以使用：

```text
memtester
```

量产测试优先使用：

```text
stress-ng --verify
```

---

## 33. 联合压力测试

建立：

```text
stress.py
```

同时运行：

```text
CPU 100%
GPU workload
Memory stress
NVMe fio
USB fio
iperf3
Camera Streaming
```

推荐时间：

```text
180 s
```

不要串行执行，应使用：

```python
subprocess.Popen()
```

实现并行。

---

## 34. Stress Process Manager

建议：

```python
class StressProcess:
    ...
```

和：

```python
class ProcessManager:
    ...
```

例如：

```python
manager.start(cpu)
manager.start(gpu)
manager.start(nvme)
manager.start(eth)
manager.start(camera)

sleep(180)

manager.stop_all()
```

必须处理：

```text
SIGTERM
SIGKILL
timeout
异常退出
```

---

## 35. Ctrl+C 清理

主程序必须保证中断后不会遗留后台测试进程。

```python
try:
    runner.run()

except KeyboardInterrupt:
    cleanup()
    sys.exit(130)
```

`cleanup()` 至少需要：

```text
kill stress-ng
kill fio
kill iperf3
停止 Camera
unmount test SSD
恢复风扇策略
释放串口
```

---

## 36. 测试依赖关系

例如：

```text
PCIe FAIL
```

则后续：

```text
NVMe Performance
```

很可能没有继续执行价值。

可以设置：

```python
depends_on = ["pcie"]
```

依赖失败时：

```text
NVMe Test: SKIP
Reason: dependency pcie failed
```

---

## 37. PASS / FAIL / WARN / ERROR / SKIP

### PASS

达到标准。

### FAIL

硬件或系统实际不满足标准。

例如：

```text
USB3 只运行在 480 Mbps
```

### WARN

能够工作但偏离目标。

例如：

```text
GPU 温度比 Golden Board 高 12℃
```

### ERROR

测试程序自身失败。

例如：

```text
fio executable missing
```

### SKIP

设备不存在或前置依赖失败。

---

## 38. Test Profile

建议设计：

```text
quick
normal
full
burnin
```

### quick

```text
System
Enumeration
dmesg
USB
Ethernet
PCIe
NVMe
```

目标约 1 分钟。

### normal

增加：

```text
Camera
IO
CPU
GPU
Thermal
```

目标约 3～5 分钟。

### full

增加：

```text
Memory
180s Joint Stress
Reboot
```

目标约 8～10 分钟。

### burnin

```text
30 min ～ 8 h
```

---

## 39. Profile 配置

```yaml
profiles:

  quick:
    - system
    - dmesg
    - usb
    - ethernet
    - pcie
    - nvme

  normal:
    - system
    - usb
    - ethernet
    - pcie
    - nvme
    - camera
    - gpio
    - uart
    - i2c
    - spi
    - cpu
    - gpu
    - thermal
    - dmesg

  full:
    - system
    - usb
    - ethernet
    - pcie
    - nvme
    - camera
    - gpio
    - uart
    - i2c
    - spi
    - cpu
    - memory
    - gpu
    - stress
    - thermal
    - dmesg
```

执行：

```bash
factory-test --profile normal
```

---

## 40. 输出目录

建议：

```text
/var/lib/factory-test/
```

例如：

```text
/var/lib/factory-test/
└── C1902-260821-000123/
    │
    ├── result.json
    ├── report.html
    ├── factory.log
    ├── commands.log
    ├── dmesg_before.log
    ├── dmesg_after.log
    ├── tegrastats.log
    │
    └── raw/
        ├── lspci.txt
        ├── lsusb.txt
        ├── ethtool_eth0.txt
        ├── fio_nvme.json
        ├── fio_usb.json
        └── iperf.json
```

---

## 41. result.json 格式

```json
{
  "serial_number": "C1902-260821-000123",

  "board": {
    "model": "C1902",
    "revision": "A2"
  },

  "som": {
    "model": "Orin Nano 8GB"
  },

  "software": {
    "factory_test": "1.0.3",
    "l4t": "R36.x",
    "kernel": "5.15.x"
  },

  "result": "PASS",

  "tests": [
    {
      "name": "ethernet.eth0",
      "status": "PASS",
      "metrics": {
        "speed": 1000,
        "tx_mbps": 941,
        "rx_mbps": 938,
        "crc_errors": 0
      }
    }
  ]
}
```

---

## 42. HTML 报告

使用 Jinja2 生成静态报告：

```text
C1902 Factory Test

SN
Board
SOM
Date

System           PASS
USB1             PASS
USB2             PASS
Ethernet         PASS
NVMe             PASS
Camera0          PASS
Camera1          PASS
CPU              PASS
GPU              PASS
Stress           PASS
dmesg            PASS

FINAL PASS
```

第一版不需要做复杂 Web UI。

---

## 43. Terminal UI

建议：

```text
Jetson Factory Test 1.0

Board : C1902 A2
SOM   : Orin Nano 8GB
SN    : C1902-260821-00123

[01/14] SYSTEM        PASS
[02/14] DMESG         PASS
[03/14] USB1          PASS  5000Mbps
[04/14] USB2          PASS  5000Mbps
[05/14] ETH0          PASS  TX=941 RX=938
[06/14] PCIe NVMe     PASS  Gen4 x4
[07/14] NVMe          PASS  3201MB/s
[08/14] CSI0          PASS  300/300
[09/14] CSI1          PASS  300/300
[10/14] GPIO          PASS
[11/14] CPU           PASS  Tmax=63C
[12/14] GPU           PASS  Tmax=66C
[13/14] STRESS        PASS
[14/14] DMESG FINAL   PASS

================================

FINAL RESULT: PASS

Total: 284.3s

================================
```

---

## 44. Failure 输出

示例：

```text
[06/14] PCIe NVMe

FAIL

Expected:
Gen4 x4

Detected:
Gen3 x2

BDF:
0001:01:00.0

Failure Code:
PCIE-LINK-001
```

---

## 45. Failure Code

建议：

```text
SYS-001

USB-001
USB-002

ETH-001
ETH-002

PCIE-001
PCIE-002

NVME-001
NVME-002

CSI-001

GPIO-001
UART-001
I2C-001
SPI-001

CPU-001
GPU-001
MEM-001

THERM-001

KERNEL-001
```

后续方便统计不同批次的失败原因。

---

## 46. 推荐 Test Runner 顺序

```text
01 System Info

02 Initial dmesg

03 Hardware Enumeration

04 USB

05 Ethernet

06 PCIe

07 NVMe

08 Camera

09 GPIO / UART / I2C / SPI

10 Fan

11 CPU

12 Memory

13 GPU

14 Full Stress

15 Thermal

16 Final dmesg

17 Report
```

---

## 47. Golden Baseline

除了绝对阈值之外，建议建立金样数据：

```text
golden/C1902_A2.json
```

例如：

```json
{
  "usb_read": 420,
  "eth_tx": 941,
  "nvme_read": 3510,
  "gpu_latency": 4.82,
  "cpu_temp": 61
}
```

可以使用相对判定：

```text
NVMe >= Golden × 0.75
```

比统一写死：

```text
NVMe > 2000 MB/s
```

更适合不同 SOM / BSP / SSD 的实际差异。

---

## 48. 数据库存储

第一版：

```text
JSON
```

量产后：

```text
SQLite
```

再进一步：

```text
PostgreSQL
```

保存字段：

```text
SN
PCB Revision
Date
Factory Test Version
Config Version
BSP Version
SOM
Result
Failure Code
Metrics
```

以后可以直接统计：

```text
C1902 A2 PCIe 失败率
USB3 速度分布
某批板 Ethernet CRC 异常率
NVMe Link Width 降级率
```

---

## 49. 软件版本追踪

每次结果必须记录：

```text
Factory Test Version
Config Version
BSP Version
Golden Baseline Version
```

建议进一步记录 Git Commit：

```bash
git rev-parse HEAD
```

写入：

```json
{
  "factory_test_git": "83ab912..."
}
```

这样可以准确复现历史测试环境。

---

## 50. 安装方式

最终不要让产线操作员执行：

```bash
cd xxx
python3 main.py
```

通过 `pyproject.toml` 安装 CLI：

```toml
[project.scripts]
factory-test = "factory_test.main:main"
```

安装：

```bash
pip install .
```

之后：

```bash
sudo factory-test
```

---

## 51. root 权限

第一版建议直接：

```bash
sudo factory-test
```

因为测试过程中可能需要访问：

```text
dmesg
GPIO
I2C
SPI
NVMe
sysfs
tegrastats
设备节点
```

后续可以再通过：

- udev rules
- Linux capabilities
- sudoers

进行权限细分。

---

## 52. Systemd 模式

如果需要上电自动测试，可以建立：

```text
factory-test.service
```

示例：

```ini
[Unit]
Description=Jetson Factory Test
After=multi-user.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/factory-test --profile normal
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
```

但量产环境更推荐：

```text
操作员扫码
 ↓
启动测试
```

避免上电后无条件执行测试。

---

# 53. 推荐开发路线

## V0.1：框架

首先实现：

```text
CLI
YAML Config
CommandRunner
TestResult
TestRunner
Logger
JSON Report
```

测试模块只实现：

```text
System
dmesg
PCIe
Ethernet
```

目标是先把整个框架跑通。

---

## V0.2：核心系统测试

增加：

```text
USB
NVMe
CPU
Memory
Thermal
```

完成以后已经可以覆盖大部分 Jetson 载板系统级异常。

---

## V0.3：Jetson 特有接口

增加：

```text
GPU
CSI Camera
Display
```

---

## V0.4：FCT 工装

增加：

```text
Fixture MCU
GPIO
UART
SPI
I2C
PWM
Fan
```

形成真正完整的 FCT。

---

## V1.0：量产版

增加：

```text
Golden Baseline
HTML Report
SN
Failure Code
Database
Full Stress
Reboot Test
Burn-In
Production Mode
```

即可进入稳定量产阶段。

---

# 54. 第一阶段开发优先级

建议按以下顺序实现：

```text
1. CommandRunner

2. Config Loader

3. TestResult

4. TestRunner

5. SystemInfoTest

6. DmesgMonitor

7. PcieTest

8. NvmeTest

9. UsbTest

10. EthernetTest

11. TegrastatsMonitor

12. StressManager

13. JSON Report
```

这 13 项完成以后，主体框架基本已经形成。

---

# 55. MVP 主程序

第一版整体逻辑：

```python
def main():

    args = parse_args()

    board = detect_board(args)

    config = load_config(board)

    ctx = create_context(
        config=config,
        sn=args.sn
    )

    monitor = DmesgMonitor()

    monitor.start()

    runner = FactoryTestRunner(ctx)

    runner.add(SystemInfoTest())
    runner.add(UsbTest())
    runner.add(EthernetTest())
    runner.add(PcieTest())
    runner.add(NvmeTest())
    runner.add(CpuTest())
    runner.add(GpuTest())
    runner.add(StressTest())

    runner.run()

    monitor.stop()

    runner.add_result(
        analyze_dmesg(monitor.logs)
    )

    report = build_report(ctx)

    save_json(report)
    save_html(report)

    print_summary(report)

    sys.exit(
        0 if report.pass_
        else 1
    )
```

真正需要重点设计的是：

```text
配置
 ↓
统一结果
 ↓
统一 Metrics
 ↓
统一异常处理
 ↓
统一报告
```

而不是单个 Linux 命令怎么执行。

---

# 56. Measurement 与 Validator 分离

不要大量写：

```python
if "5000M" in output:
    PASS
```

推荐：

```text
Test
 ↓
Measurement
 ↓
Validator
 ↓
TestResult
```

例如 PCIe：

Measurement：

```text
speed = 16 GT/s
width = x4
```

Validator：

```text
speed >= expected_speed
width >= expected_width
```

Result：

```text
PASS
```

这样不同型号只需要改配置，不需要修改代码。

---

# 57. 最终推荐软件架构

```text
               factory-test
                    │
                    ▼
               CLI / SN
                    │
                    ▼
             Board Detection
                    │
                    ▼
             Config Loader
                    │
                    ▼
              Test Runner
                    │
       ┌────────────┼──────────────┐
       │            │              │
       ▼            ▼              ▼
    System         IO          Performance
       │            │              │
    dmesg          USB             CPU
    BSP            ETH             GPU
    DTB            PCIe            RAM
                   NVMe            Thermal
                   CSI
                   GPIO
                    │
                    ▼
              Full Stress
                    │
                    ▼
             dmesg Analyze
                    │
                    ▼
                Validator
                    │
                    ▼
              PASS / FAIL
                    │
          ┌─────────┴────────┐
          ▼                  ▼
        JSON                HTML
          │
          ▼
       Database
```

---

# 58. 推荐第一版范围

不要一开始就开发：

```text
GUI
Web 平台
MES
复杂数据库
自动刷机服务器
```

第一版先完成：

```text
Python CLI
YAML Config
Plugin Test
JSON Report
dmesg Monitor
自动 PASS / FAIL
```

目标使用方式：

```bash
sudo factory-test --profile normal
```

输出：

```text
SN: C1902-000123

USB        PASS
ETH        PASS
PCIE       PASS
NVME       PASS
CSI        PASS
CPU        PASS
GPU        PASS
STRESS     PASS
DMESG      PASS

FINAL      PASS
```

同时生成：

```text
result.json
report.html
factory.log
dmesg.log
```

---

# 59. 建议第一版重点实现的 8 个模块

如果目标是尽快形成可投入实际使用的系统级载板测试工具，第一阶段建议锁定：

1. `SystemInfoTest`
2. `DmesgMonitor`
3. `UsbTest`
4. `EthernetTest`
5. `PcieTest`
6. `NvmeTest`
7. `CpuGpuTest`
8. `FullStressTest`

这 8 个模块基本已经能够覆盖 Jetson 载板中最常见、且能够通过软件观察到的系统级异常。

之后再逐步增加：

```text
CSI
GPIO
UART
I2C
SPI
PWM
Fan
Display
RTC
Fixture MCU
```

最终演进成完整的 Jetson Carrier Board FCT 平台。
