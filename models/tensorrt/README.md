# Prebuilt TensorRT engines

TensorRT engines are platform-specific executable artifacts. Each directory is
named for its target and includes a manifest with the exact JetPack, L4T, CUDA,
TensorRT and compute capability used to build it, plus SHA-256 checksums.

The toolbox verifies the checksums and attempts one deserialization/inference
before accepting an engine. If it is incompatible, the bundled ONNX is rebuilt
on the user's Jetson. Do not treat an engine from another source as ordinary
model data: TensorRT documentation treats deserialization as executable code.
