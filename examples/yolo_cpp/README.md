# Jetson YOLO C++ workspace

This workspace verifies the CUDA, TensorRT and OpenCV C++ toolchain supplied by
JetPack 6.2. Run the generated checker with:

```bash
./build/jetson_yolo_env_check
```

Place exported ONNX or TensorRT engine files in `models/`. YOLO preprocessing,
binding shapes and output decoding depend on the chosen YOLO family and export
settings, so the runner must be matched to that model rather than guessing a
layout.
