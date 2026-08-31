#include <NvInferVersion.h>
#include <cuda_runtime_api.h>
#include <opencv2/core/version.hpp>

#include <iostream>

int main() {
    int count = 0;
    const cudaError_t status = cudaGetDeviceCount(&count);
    if (status != cudaSuccess || count < 1) {
        std::cerr << "CUDA device unavailable: " << cudaGetErrorString(status) << '\n';
        return 1;
    }

    cudaDeviceProp device{};
    if (cudaGetDeviceProperties(&device, 0) != cudaSuccess) {
        std::cerr << "Cannot read CUDA device properties\n";
        return 1;
    }

    std::cout << "CUDA device : " << device.name << '\n'
              << "Compute     : " << device.major << '.' << device.minor << '\n'
              << "TensorRT    : " << NV_TENSORRT_MAJOR << '.' << NV_TENSORRT_MINOR << '.'
              << NV_TENSORRT_PATCH << '\n'
              << "OpenCV      : " << CV_VERSION << '\n'
              << "Environment ready for a model-specific YOLO TensorRT runner.\n";
    return 0;
}
