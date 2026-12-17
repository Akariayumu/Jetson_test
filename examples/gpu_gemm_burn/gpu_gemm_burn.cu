// Built-in cuBLAS FP16 Tensor Core GEMM stress & TFLOPS validator for Jetson Orin.
// Zero external dependencies; compiles locally via:
//   nvcc -O3 -arch=sm_87 gpu_gemm_burn.cu -lcublas -o gpu_gemm_burn
#include <chrono>
#include <cmath>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <vector>

#include <cublas_v2.h>
#include <cuda_fp16.h>
#include <cuda_runtime.h>

namespace {
volatile sig_atomic_t g_stop = 0;
void on_signal(int) { g_stop = 1; }

bool check_cuda(cudaError_t status, const char* op) {
    if (status == cudaSuccess) return true;
    std::fprintf(stderr, "CUDA_ERROR %s: %s\n", op, cudaGetErrorString(status));
    return false;
}

bool check_cublas(cublasStatus_t status, const char* op) {
    if (status == CUBLAS_STATUS_SUCCESS) return true;
    std::fprintf(stderr, "CUBLAS_ERROR %s: status=%d\n", op, static_cast<int>(status));
    return false;
}
} // namespace

int main(int argc, char** argv) {
    std::signal(SIGTERM, on_signal);
    std::signal(SIGINT, on_signal);

    const int duration_s = (argc > 1) ? std::atoi(argv[1]) : 60;
    const int N = (argc > 2) ? std::atoi(argv[2]) : 4096;
    if (duration_s <= 0 || N < 256 || N > 16384) {
        std::fprintf(stderr, "Usage: %s [DURATION_S=60] [MATRIX_N=4096]\n", argv[0]);
        return 2;
    }

    const std::size_t elems = static_cast<std::size_t>(N) * static_cast<std::size_t>(N);
    const std::size_t bytes = elems * sizeof(__half);

    std::vector<__half> hA(elems), hB(elems);
    // High-entropy finite values scaled by 1/sqrt(N) keep Tensor Core mantissa bits
    // switching at peak power without overflowing FP16 into NaN/Inf.
    unsigned int rng = 20261217u;
    const float scale = 1.0f / std::sqrt(static_cast<float>(N));
    for (std::size_t i = 0; i < elems; ++i) {
        rng = rng * 1664525u + 1013904223u;
        const float a = (static_cast<float>(rng >> 8) / 16777216.0f * 2.0f - 1.0f) * scale;
        rng = rng * 1664525u + 1013904223u;
        const float b = (static_cast<float>(rng >> 8) / 16777216.0f * 2.0f - 1.0f) * scale;
        hA[i] = __float2half(a);
        hB[i] = __float2half(b);
    }

    __half *dA = nullptr, *dB = nullptr, *dC0 = nullptr, *dC1 = nullptr;
    cublasHandle_t handle = nullptr;
    int rc = 0;

    do {
        if (!check_cuda(cudaMalloc(&dA, bytes), "cudaMalloc dA") ||
            !check_cuda(cudaMalloc(&dB, bytes), "cudaMalloc dB") ||
            !check_cuda(cudaMalloc(&dC0, bytes), "cudaMalloc dC0") ||
            !check_cuda(cudaMalloc(&dC1, bytes), "cudaMalloc dC1")) {
            rc = 1;
            break;
        }
        if (!check_cuda(cudaMemcpy(dA, hA.data(), bytes, cudaMemcpyHostToDevice), "copy dA") ||
            !check_cuda(cudaMemcpy(dB, hB.data(), bytes, cudaMemcpyHostToDevice), "copy dB") ||
            !check_cuda(cudaMemset(dC0, 0, bytes), "zero dC0") ||
            !check_cuda(cudaMemset(dC1, 0, bytes), "zero dC1")) {
            rc = 1;
            break;
        }
        if (!check_cublas(cublasCreate(&handle), "cublasCreate") ||
            !check_cublas(cublasSetMathMode(handle, CUBLAS_TENSOR_OP_MATH), "cublasSetMathMode")) {
            rc = 1;
            break;
        }

        const float alpha = 1.0f;
        const float beta = 0.0f;
        for (int i = 0; i < 4; ++i) {
            if (!check_cublas(
                    cublasGemmEx(
                        handle, CUBLAS_OP_N, CUBLAS_OP_N, N, N, N,
                        &alpha, dA, CUDA_R_16F, N, dB, CUDA_R_16F, N,
                        &beta, dC0, CUDA_R_16F, N, CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT_TENSOR_OP
                    ),
                    "warmup cublasGemmEx"
                )) {
                rc = 1;
                break;
            }
        }
        if (rc != 0 || !check_cuda(cudaDeviceSynchronize(), "warmup sync")) {
            rc = 1;
            break;
        }

        const auto started = std::chrono::steady_clock::now();
        auto last_report = started;
        long long total_iters = 0;
        long long window_iters = 0;
        const int batch_launch = 8;
        const double flops_per_gemm = 2.0 * static_cast<double>(N) * static_cast<double>(N) * static_cast<double>(N);

        while (!g_stop) {
            for (int k = 0; k < batch_launch; ++k) {
                __half* dst = (k & 1) ? dC1 : dC0;
                if (!check_cublas(
                        cublasGemmEx(
                            handle, CUBLAS_OP_N, CUBLAS_OP_N, N, N, N,
                            &alpha, dA, CUDA_R_16F, N, dB, CUDA_R_16F, N,
                            &beta, dst, CUDA_R_16F, N, CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT_TENSOR_OP
                        ),
                        "cublasGemmEx"
                    )) {
                    rc = 1;
                    break;
                }
            }
            if (rc != 0 || !check_cuda(cudaDeviceSynchronize(), "batch sync")) {
                rc = 1;
                break;
            }
            total_iters += batch_launch;
            window_iters += batch_launch;

            const auto now = std::chrono::steady_clock::now();
            const double elapsed = std::chrono::duration<double>(now - started).count();
            const double since_report = std::chrono::duration<double>(now - last_report).count();
            if (since_report >= 5.0) {
                const double win_tflops = (window_iters * flops_per_gemm) / (since_report * 1e12);
                std::printf("PROGRESS elapsed_s=%.1f iters=%lld tflops=%.2f errors=0\n", elapsed, total_iters, win_tflops);
                std::fflush(stdout);
                window_iters = 0;
                last_report = now;
            }
            if (elapsed >= static_cast<double>(duration_s)) {
                break;
            }
        }

        if (rc != 0) break;

        // Spot-check output matrix for NaN / Inf numerical corruption.
        const std::size_t sample_count = (elems < 65536) ? elems : 65536;
        std::vector<__half> check_buf(sample_count);
        long long bad_values = 0;
        if (check_cuda(cudaMemcpy(check_buf.data(), dC0, sample_count * sizeof(__half), cudaMemcpyDeviceToHost), "verify copy")) {
            for (std::size_t i = 0; i < sample_count; ++i) {
                const float v = __half2float(check_buf[i]);
                if (!std::isfinite(v)) ++bad_values;
            }
        } else {
            rc = 1;
            break;
        }

        const double total_s = std::chrono::duration<double>(std::chrono::steady_clock::now() - started).count();
        const double avg_tflops = (total_s > 0.0) ? ((total_iters * flops_per_gemm) / (total_s * 1e12)) : 0.0;
        std::printf(
            "GEMM_SUMMARY N=%d iters=%lld elapsed_s=%.3f tflops=%.2f errors=%lld\nGPU 0: %s\n",
            N, total_iters, total_s, avg_tflops, bad_values, (bad_values == 0 ? "OK" : "FAULT")
        );
        std::fflush(stdout);
        if (bad_values > 0) rc = 1;
    } while (false);

    if (handle) cublasDestroy(handle);
    if (dA) cudaFree(dA);
    if (dB) cudaFree(dB);
    if (dC0) cudaFree(dC0);
    if (dC1) cudaFree(dC1);
    return rc;
}
