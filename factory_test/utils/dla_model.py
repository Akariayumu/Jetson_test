from __future__ import annotations

import math
import struct
from pathlib import Path

# Pure-Python ONNX protobuf generator (zero external dependencies).
# Builds a 100% NVDLA-native FP16 Conv2D + ReLU network compatible with
# TensorRT 8 / 10 / 11 (Strongly Typed FP16 without requiring --fp16).

_ONNX_FLOAT16 = 10  # TensorProto.DataType.FLOAT16


def _varint(value: int) -> bytes:
    if value < 0:
        value &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            break
    return bytes(out)


def _tag(field_number: int, wire_type: int) -> bytes:
    return _varint((field_number << 3) | wire_type)


def _field_varint(field_number: int, value: int) -> bytes:
    return _tag(field_number, 0) + _varint(value)


def _field_bytes(field_number: int, payload: bytes) -> bytes:
    return _tag(field_number, 2) + _varint(len(payload)) + payload


def _field_str(field_number: int, text: str) -> bytes:
    return _field_bytes(field_number, text.encode("utf-8"))


def _packed_varints(field_number: int, values: list[int]) -> bytes:
    return _field_bytes(field_number, b"".join(_varint(v) for v in values))


def _attr_ints(name: str, values: list[int]) -> bytes:
    # AttributeProto: name=1, ints=8 (repeated int64), type=20 (INTS=7)
    return _field_str(1, name) + b"".join(_field_varint(8, v) for v in values) + _field_varint(20, 7)


def _tensor_proto_fp16(name: str, dims: list[int], raw_fp16: bytes) -> bytes:
    # TensorProto: dims=1 (repeated int64), data_type=2, name=8, raw_data=9
    return (
        b"".join(_field_varint(1, d) for d in dims)
        + _field_varint(2, _ONNX_FLOAT16)
        + _field_str(8, name)
        + _field_bytes(9, raw_fp16)
    )


def _value_info_fp16(name: str, dims: list[int]) -> bytes:
    # TensorShapeProto.Dimension: dim_value=1
    shape = b"".join(_field_bytes(1, _field_varint(1, d)) for d in dims)
    # TypeProto.Tensor: elem_type=1, shape=2
    tensor_type = _field_varint(1, _ONNX_FLOAT16) + _field_bytes(2, shape)
    # TypeProto: tensor_type=1
    type_proto = _field_bytes(1, tensor_type)
    # ValueInfoProto: name=1, type=2
    return _field_str(1, name) + _field_bytes(2, type_proto)


def _node_proto(op_type: str, inputs: list[str], outputs: list[str], name: str, attrs: list[bytes] | None = None) -> bytes:
    # NodeProto: input=1, output=2, name=3, op_type=4, attribute=5
    parts = [
        *(_field_str(1, item) for item in inputs),
        *(_field_str(2, item) for item in outputs),
        _field_str(3, name),
        _field_str(4, op_type),
    ]
    if attrs:
        parts.extend(_field_bytes(5, attr) for attr in attrs)
    return b"".join(parts)


def _deterministic_fp16_weights(count: int, scale: float, seed: int) -> bytes:
    rng = seed & 0xFFFFFFFF
    buf = bytearray(count * 2)
    for i in range(count):
        rng = (rng * 1664525 + 1013904223) & 0xFFFFFFFF
        val = ((rng >> 8) / 16777216.0 * 2.0 - 1.0) * scale
        struct.pack_into("<e", buf, i * 2, val)
    return bytes(buf)


def build_dla_stress_onnx_bytes(
    *,
    batch: int = 8,
    channels: int = 64,
    height: int = 112,
    width: int = 112,
    layers: int = 8,
) -> bytes:
    """Create a 100% NVDLA-native FP16 Conv(3x3)+ReLU ONNX model in memory."""
    nodes: list[bytes] = []
    initializers: list[bytes] = []

    prev = "input"
    scale = 1.0 / math.sqrt(channels * 9)
    for idx in range(layers):
        w_name = f"conv{idx}_w"
        b_name = f"conv{idx}_b"
        conv_out = f"conv{idx}_out"
        relu_out = "output" if idx == layers - 1 else f"relu{idx}_out"

        w_bytes = _deterministic_fp16_weights(channels * channels * 3 * 3, scale, seed=1000 + idx * 97)
        b_bytes = bytes(channels * 2)  # zero biases in FP16
        initializers.append(_tensor_proto_fp16(w_name, [channels, channels, 3, 3], w_bytes))
        initializers.append(_tensor_proto_fp16(b_name, [channels], b_bytes))

        attrs = [
            _attr_ints("kernel_shape", [3, 3]),
            _attr_ints("strides", [1, 1]),
            _attr_ints("pads", [1, 1, 1, 1]),
            _attr_ints("dilations", [1, 1]),
        ]
        nodes.append(_node_proto("Conv", [prev, w_name, b_name], [conv_out], f"Conv_{idx}", attrs))
        nodes.append(_node_proto("Relu", [conv_out], [relu_out], f"Relu_{idx}"))
        prev = relu_out

    dims = [batch, channels, height, width]
    # GraphProto: node=1, name=2, initializer=5, input=11, output=12
    graph = b"".join([
        *(_field_bytes(1, node) for node in nodes),
        _field_str(2, "jetson_dla_fp16_stress"),
        *(_field_bytes(5, init) for init in initializers),
        _field_bytes(11, _value_info_fp16("input", dims)),
        _field_bytes(12, _value_info_fp16("output", dims)),
    ])
    # OperatorSetIdProto: domain=1 (""), version=2 (13)
    opset = _field_str(1, "") + _field_varint(2, 13)
    # ModelProto: ir_version=1 (7), producer_name=2, graph=7, opset_import=8
    return (
        _field_varint(1, 7)
        + _field_str(2, "jetson-factory-test")
        + _field_bytes(7, graph)
        + _field_bytes(8, opset)
    )


def write_dla_stress_onnx(path: Path, **kwargs) -> Path:
    """Write the FP16 DLA stress ONNX model to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(build_dla_stress_onnx_bytes(**kwargs))
    return path


def detect_dla_cores(
    dev_root: Path = Path("/dev"),
    model_path: Path = Path("/proc/device-tree/model"),
) -> int:
    """Detect hardware NVDLA core count (2 on Orin NX/AGX, 0 on Orin Nano)."""
    try:
        model = model_path.read_text(encoding="utf-8", errors="replace").replace("\x00", "").strip().lower()
    except OSError:
        model = ""
    if "orin nano" in model:
        return 0
    try:
        nodes = sorted(dev_root.glob("nvhost-ctrl-nvdla[0-9]*"))
    except OSError:
        nodes = []
    return len(nodes)
