from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

import torch
from ultralytics import YOLO
import ultralytics


ROOT = Path(__file__).resolve().parent
MODEL_DIR = ROOT / "models"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "demo_output"
MODEL = MODEL_DIR / "yolov8n.pt"
IMAGE = DATA_DIR / "bus.jpg"
MODEL_URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8n.pt"
IMAGE_URL = "https://ultralytics.com/images/bus.jpg"


def main() -> int:
    if not torch.cuda.is_available():
        raise RuntimeError("PyTorch CUDA is unavailable")
    for directory in (MODEL_DIR, DATA_DIR, OUTPUT_DIR):
        directory.mkdir(parents=True, exist_ok=True)
    if not IMAGE.is_file():
        print(f"Downloading official sample image: {IMAGE_URL}")
        urllib.request.urlretrieve(IMAGE_URL, IMAGE)
    if not MODEL.is_file():
        print(f"Downloading official YOLOv8n model: {MODEL_URL}")
        urllib.request.urlretrieve(MODEL_URL, MODEL)

    started = time.perf_counter()
    model = YOLO(str(MODEL))
    model_load_ms = (time.perf_counter() - started) * 1000

    # The first call initializes the CUDA context and kernels. Keep it visible
    # as warm-up time, then report a second call as the steady-state result.
    torch.cuda.synchronize()
    started = time.perf_counter()
    warmup_results = model.predict(source=str(IMAGE), device=0, imgsz=640, conf=0.25, verbose=False)
    torch.cuda.synchronize()
    warmup_wall_ms = (time.perf_counter() - started) * 1000
    if not warmup_results:
        raise RuntimeError("YOLOv8 warm-up returned no result object")

    torch.cuda.synchronize()
    started = time.perf_counter()
    results = model.predict(source=str(IMAGE), device=0, imgsz=640, conf=0.25, verbose=False)
    torch.cuda.synchronize()
    wall_ms = (time.perf_counter() - started) * 1000
    if not results:
        raise RuntimeError("YOLOv8 returned no result object")

    model_device = str(next(model.model.parameters()).device)
    if not model_device.startswith("cuda"):
        raise RuntimeError(f"YOLOv8 model is not on CUDA: {model_device}")
    capability = torch.cuda.get_device_capability(0)
    expected_arch = f"sm_{capability[0]}{capability[1]}"
    compiled_arches = torch.cuda.get_arch_list()
    native_arch = expected_arch in compiled_arches

    result = results[0]
    annotated = OUTPUT_DIR / "bus_yolov8n.jpg"
    result.save(filename=str(annotated))
    speed = {key: round(float(value), 3) for key, value in result.speed.items()}
    report = {
        "model": "yolov8n.pt",
        "image": str(IMAGE),
        "annotated_image": str(annotated),
        "device": torch.cuda.get_device_name(0),
        "model_device": model_device,
        "device_capability": f"{capability[0]}.{capability[1]}",
        "expected_arch": expected_arch,
        "compiled_arches": compiled_arches,
        "native_arch_supported": native_arch,
        "torch": torch.__version__,
        "torch_cuda": torch.version.cuda,
        "ultralytics": ultralytics.__version__,
        "detections": len(result.boxes),
        "model_load_ms": round(model_load_ms, 3),
        "warmup_wall_ms": round(warmup_wall_ms, 3),
        "predict_wall_ms": round(wall_ms, 3),
        "speed_ms_per_image": speed,
    }
    report_path = OUTPUT_DIR / "yolov8_benchmark.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    status = "PASS" if native_arch else "PASS_WITH_COMPATIBILITY_WARNING"
    print(f"\nYOLOv8 GPU inference {status}")
    print(f"  GPU          : {report['device']}")
    print(f"  model device : {model_device}")
    print(f"  capability   : {report['device_capability']} ({expected_arch})")
    print(f"  native arch  : {'yes' if native_arch else 'no'}")
    print(f"  detections   : {report['detections']}")
    print(f"  model load   : {report['model_load_ms']:.3f} ms")
    print(f"  first warmup : {report['warmup_wall_ms']:.3f} ms")
    print(f"  preprocess   : {speed.get('preprocess', 0):.3f} ms")
    print(f"  inference    : {speed.get('inference', 0):.3f} ms")
    print(f"  postprocess  : {speed.get('postprocess', 0):.3f} ms")
    print(f"  predict wall : {report['predict_wall_ms']:.3f} ms")
    print(f"  output image : {annotated}")
    print(f"  JSON report  : {report_path}")
    if not native_arch:
        print("  WARNING      : this PyTorch wheel does not contain native sm_87 kernels;")
        print("                 this YOLOv8 path ran on CUDA, but other models may be incompatible.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
