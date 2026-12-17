# Jetson YOLOv8 C++ / TensorRT inference

This workspace performs end-to-end YOLOv8 image inference: OpenCV letterbox
preprocessing, TensorRT execution, YOLOv8 output decoding, class-aware NMS,
box drawing, output-image saving and JSON reporting.

```bash
./build/yolo_infer models/yolov8n_fp16.engine data/bus.jpg \
  demo_output/bus_yolov8n_cpp.jpg
```

Optional arguments set confidence and NMS thresholds (defaults: 0.25 and 0.45).
The runner validates static NCHW FP32/FP16 input and standard YOLOv8 output layout.
