#include <NvInfer.h>
#include <cuda_fp16.h>
#include <cuda_runtime_api.h>
#include <opencv2/imgcodecs.hpp>
#include <opencv2/imgproc.hpp>

#include <algorithm>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
class Logger final : public nvinfer1::ILogger {
public:
    void log(Severity severity, const char* message) noexcept override {
        if (severity <= Severity::kWARNING) std::cerr << "[TensorRT] " << message << '\n';
    }
};

struct Detection { cv::Rect box; float score; int class_id; };
const std::vector<std::string> kNames = {
    "person","bicycle","car","motorcycle","airplane","bus","train","truck","boat","traffic light",
    "fire hydrant","stop sign","parking meter","bench","bird","cat","dog","horse","sheep","cow",
    "elephant","bear","zebra","giraffe","backpack","umbrella","handbag","tie","suitcase","frisbee",
    "skis","snowboard","sports ball","kite","baseball bat","baseball glove","skateboard","surfboard",
    "tennis racket","bottle","wine glass","cup","fork","knife","spoon","bowl","banana","apple",
    "sandwich","orange","broccoli","carrot","hot dog","pizza","donut","cake","chair","couch",
    "potted plant","bed","dining table","toilet","tv","laptop","mouse","remote","keyboard","cell phone",
    "microwave","oven","toaster","sink","refrigerator","book","clock","vase","scissors","teddy bear",
    "hair drier","toothbrush"
};

void cudaCheck(cudaError_t status, const char* op) {
    if (status != cudaSuccess) throw std::runtime_error(std::string(op) + ": " + cudaGetErrorString(status));
}
std::size_t volume(const nvinfer1::Dims& dims) {
    std::size_t n = 1;
    for (int i = 0; i < dims.nbDims; ++i) {
        if (dims.d[i] <= 0) throw std::runtime_error("dynamic tensor dimensions are unsupported");
        n *= static_cast<std::size_t>(dims.d[i]);
    }
    return n;
}
std::string dimsString(const nvinfer1::Dims& dims) {
    std::string text;
    for (int i = 0; i < dims.nbDims; ++i) text += (i ? "x" : "") + std::to_string(dims.d[i]);
    return text;
}
bool isSupportedTensorType(nvinfer1::DataType dtype) {
    return dtype == nvinfer1::DataType::kFLOAT || dtype == nvinfer1::DataType::kHALF;
}
std::size_t elementSize(nvinfer1::DataType dtype) {
    return dtype == nvinfer1::DataType::kHALF ? sizeof(__half) : sizeof(float);
}
const char* dataTypeName(nvinfer1::DataType dtype) {
    return dtype == nvinfer1::DataType::kHALF ? "FP16" : "FP32";
}
float iou(const cv::Rect& a, const cv::Rect& b) {
    const int inter = (a & b).area(), total = a.area() + b.area() - inter;
    return total > 0 ? static_cast<float>(inter) / total : 0.0F;
}
std::vector<Detection> nms(std::vector<Detection> boxes, float threshold) {
    std::sort(boxes.begin(), boxes.end(), [](const auto& a, const auto& b) { return a.score > b.score; });
    std::vector<Detection> result;
    std::vector<bool> removed(boxes.size());
    for (std::size_t i = 0; i < boxes.size(); ++i) {
        if (removed[i]) continue;
        result.push_back(boxes[i]);
        for (std::size_t j = i + 1; j < boxes.size(); ++j)
            if (!removed[j] && boxes[i].class_id == boxes[j].class_id && iou(boxes[i].box, boxes[j].box) > threshold)
                removed[j] = true;
    }
    return result;
}
} // namespace

int main(int argc, char** argv) {
    if (argc < 4 || argc > 6) {
        std::cerr << "Usage: " << argv[0] << " ENGINE IMAGE OUTPUT_IMAGE [CONFIDENCE=0.25] [NMS=0.45]\n";
        return 2;
    }
    void* deviceInput = nullptr;
    void* deviceOutput = nullptr;
    cudaStream_t cudaStream{};
    try {
        const std::string enginePath = argv[1], imagePath = argv[2], outputPath = argv[3];
        const float confidence = argc >= 5 ? std::stof(argv[4]) : 0.25F;
        const float nmsThreshold = argc >= 6 ? std::stof(argv[5]) : 0.45F;
        std::ifstream file(enginePath, std::ios::binary | std::ios::ate);
        if (!file) throw std::runtime_error("cannot open engine: " + enginePath);
        const auto fileSize = file.tellg();
        if (fileSize <= 0) throw std::runtime_error("engine is empty");
        std::vector<char> engineBytes(static_cast<std::size_t>(fileSize));
        file.seekg(0); file.read(engineBytes.data(), fileSize);

        Logger logger;
        std::unique_ptr<nvinfer1::IRuntime> runtime(nvinfer1::createInferRuntime(logger));
        if (!runtime) throw std::runtime_error("createInferRuntime failed");
        std::unique_ptr<nvinfer1::ICudaEngine> engine(runtime->deserializeCudaEngine(engineBytes.data(), engineBytes.size()));
        if (!engine) throw std::runtime_error("engine deserialization failed (TensorRT/GPU mismatch)");
        std::unique_ptr<nvinfer1::IExecutionContext> context(engine->createExecutionContext());
        if (!context) throw std::runtime_error("createExecutionContext failed");

        const char* inputName = nullptr;
        const char* outputName = nullptr;
        for (int i = 0; i < engine->getNbIOTensors(); ++i) {
            const char* name = engine->getIOTensorName(i);
            if (engine->getTensorIOMode(name) == nvinfer1::TensorIOMode::kINPUT) inputName = name;
            else outputName = name;
        }
        if (!inputName || !outputName) throw std::runtime_error("expected one input and one output tensor");
        const auto inputDims = engine->getTensorShape(inputName), outputDims = engine->getTensorShape(outputName);
        if (inputDims.nbDims != 4 || inputDims.d[0] != 1 || inputDims.d[1] != 3)
            throw std::runtime_error("expected NCHW input, got " + dimsString(inputDims));
        if (outputDims.nbDims != 3 || outputDims.d[0] != 1)
            throw std::runtime_error("expected rank-3 YOLO output, got " + dimsString(outputDims));
        const auto inputType = engine->getTensorDataType(inputName);
        const auto outputType = engine->getTensorDataType(outputName);
        if (!isSupportedTensorType(inputType) || !isSupportedTensorType(outputType))
            throw std::runtime_error("runner requires FP32 or FP16 input and output tensors");

        const int inputH = inputDims.d[2], inputW = inputDims.d[3];
        cv::Mat image = cv::imread(imagePath);
        if (image.empty()) throw std::runtime_error("cannot read image: " + imagePath);
        const float scale = std::min(inputW / static_cast<float>(image.cols), inputH / static_cast<float>(image.rows));
        const int resizedW = std::lround(image.cols * scale), resizedH = std::lround(image.rows * scale);
        const int padX = (inputW - resizedW) / 2, padY = (inputH - resizedH) / 2;
        cv::Mat resized, canvas(inputH, inputW, CV_8UC3, cv::Scalar(114, 114, 114));
        cv::resize(image, resized, cv::Size(resizedW, resizedH));
        resized.copyTo(canvas(cv::Rect(padX, padY, resizedW, resizedH)));
        cv::cvtColor(canvas, canvas, cv::COLOR_BGR2RGB);
        std::vector<float> input(volume(inputDims));
        for (int y = 0; y < inputH; ++y) for (int x = 0; x < inputW; ++x) {
            const auto pixel = canvas.at<cv::Vec3b>(y, x);
            for (int c = 0; c < 3; ++c) input[c * inputH * inputW + y * inputW + x] = pixel[c] / 255.0F;
        }
        std::vector<__half> inputHalf;
        const void* hostInputPtr = input.data();
        const std::size_t inputBytes = input.size() * elementSize(inputType);
        if (inputType == nvinfer1::DataType::kHALF) {
            inputHalf.resize(input.size());
            for (std::size_t i = 0; i < input.size(); ++i) inputHalf[i] = __float2half(input[i]);
            hostInputPtr = inputHalf.data();
        }
        const std::size_t outputCount = volume(outputDims);
        const std::size_t outputBytes = outputCount * elementSize(outputType);
        std::vector<float> output(outputCount);
        std::vector<__half> outputHalf;
        void* hostOutputPtr = output.data();
        if (outputType == nvinfer1::DataType::kHALF) {
            outputHalf.resize(outputCount);
            hostOutputPtr = outputHalf.data();
        }
        cudaCheck(cudaMalloc(&deviceInput, inputBytes), "cudaMalloc input");
        cudaCheck(cudaMalloc(&deviceOutput, outputBytes), "cudaMalloc output");
        cudaCheck(cudaStreamCreate(&cudaStream), "cudaStreamCreate");
        cudaCheck(cudaMemcpyAsync(deviceInput, hostInputPtr, inputBytes, cudaMemcpyHostToDevice, cudaStream), "copy input");
        if (!context->setTensorAddress(inputName, deviceInput) || !context->setTensorAddress(outputName, deviceOutput))
            throw std::runtime_error("setTensorAddress failed");
        // Initialize CUDA kernels and TensorRT execution state before timing.
        if (!context->enqueueV3(cudaStream)) throw std::runtime_error("warm-up enqueueV3 failed");
        cudaCheck(cudaStreamSynchronize(cudaStream), "warm-up synchronize");
        const auto started = std::chrono::steady_clock::now();
        if (!context->enqueueV3(cudaStream)) throw std::runtime_error("enqueueV3 failed");
        cudaCheck(cudaMemcpyAsync(hostOutputPtr, deviceOutput, outputBytes, cudaMemcpyDeviceToHost, cudaStream), "copy output");
        cudaCheck(cudaStreamSynchronize(cudaStream), "inference synchronize");
        const double inferenceMs = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - started).count();
        if (outputType == nvinfer1::DataType::kHALF) {
            for (std::size_t i = 0; i < outputCount; ++i) output[i] = __half2float(outputHalf[i]);
        }
        cudaStreamDestroy(cudaStream); cudaStream = nullptr;
        cudaFree(deviceOutput); deviceOutput = nullptr;
        cudaFree(deviceInput); deviceInput = nullptr;

        const bool channelFirst = outputDims.d[1] <= 256;
        const int channels = channelFirst ? outputDims.d[1] : outputDims.d[2];
        const int candidates = channelFirst ? outputDims.d[2] : outputDims.d[1];
        const int classes = channels - 4;
        if (classes <= 0 || classes > static_cast<int>(kNames.size()))
            throw std::runtime_error("unsupported YOLO output: " + dimsString(outputDims));
        auto at = [&](int channel, int candidate) {
            return channelFirst ? output[channel * candidates + candidate] : output[candidate * channels + channel];
        };
        std::vector<Detection> detections;
        for (int i = 0; i < candidates; ++i) {
            int classId = 0; float score = at(4, i);
            for (int c = 1; c < classes; ++c) if (at(4 + c, i) > score) { score = at(4 + c, i); classId = c; }
            if (score < confidence) continue;
            const float cx = at(0, i), cy = at(1, i), w = at(2, i), h = at(3, i);
            int left = std::lround((cx - w/2 - padX) / scale), top = std::lround((cy - h/2 - padY) / scale);
            int right = std::lround((cx + w/2 - padX) / scale), bottom = std::lround((cy + h/2 - padY) / scale);
            left = std::clamp(left, 0, image.cols-1); right = std::clamp(right, 0, image.cols-1);
            top = std::clamp(top, 0, image.rows-1); bottom = std::clamp(bottom, 0, image.rows-1);
            if (right > left && bottom > top) detections.push_back({cv::Rect(left, top, right-left, bottom-top), score, classId});
        }
        detections = nms(std::move(detections), nmsThreshold);
        for (const auto& detection : detections) {
            const cv::Scalar color(40+(detection.class_id*37)%180, 220, 70+(detection.class_id*53)%160);
            cv::rectangle(image, detection.box, color, 2);
            std::ostringstream label; label << kNames[detection.class_id] << ' ' << std::fixed << std::setprecision(2) << detection.score;
            int baseline = 0; auto text = cv::getTextSize(label.str(), cv::FONT_HERSHEY_SIMPLEX, .55, 1, &baseline);
            int y = std::max(detection.box.y, text.height+4);
            cv::rectangle(image, cv::Rect(detection.box.x, y-text.height-4, text.width+4, text.height+4), color, cv::FILLED);
            cv::putText(image, label.str(), cv::Point(detection.box.x+2, y-3), cv::FONT_HERSHEY_SIMPLEX, .55, cv::Scalar(0,0,0), 1, cv::LINE_AA);
        }
        if (!cv::imwrite(outputPath, image)) throw std::runtime_error("cannot write output: " + outputPath);
        const std::string reportPath = outputPath + ".json";
        std::ofstream report(reportPath);
        report << "{\n  \"engine\": \"" << enginePath << "\",\n  \"input_image\": \"" << imagePath
               << "\",\n  \"output_image\": \"" << outputPath << "\",\n  \"detections\": " << detections.size()
               << ",\n  \"inference_ms\": " << std::fixed << std::setprecision(3) << inferenceMs
               << ",\n  \"objects\": [";
        for (std::size_t i = 0; i < detections.size(); ++i) {
            const auto& d = detections[i];
            report << (i ? "," : "") << "\n    {\"class\": \"" << kNames[d.class_id]
                   << "\", \"confidence\": " << d.score << ", \"bbox_xywh\": ["
                   << d.box.x << ", " << d.box.y << ", " << d.box.width << ", " << d.box.height << "]}";
        }
        report << "\n  ]\n}\n";
        std::cout << "YOLOv8 TensorRT inference PASS\n  input tensor : " << inputName << ' ' << dimsString(inputDims)
                  << " (" << dataTypeName(inputType) << ")\n  output tensor: " << outputName << ' ' << dimsString(outputDims)
                  << " (" << dataTypeName(outputType) << ")\n  detections   : " << detections.size()
                  << "\n  inference    : " << std::fixed << std::setprecision(3) << inferenceMs
                  << " ms\n  output image : " << outputPath << "\n  JSON report  : " << reportPath << '\n';
        return 0;
    } catch (const std::exception& error) {
        if (cudaStream) cudaStreamDestroy(cudaStream);
        if (deviceOutput) cudaFree(deviceOutput);
        if (deviceInput) cudaFree(deviceInput);
        std::cerr << "YOLO TensorRT inference failed: " << error.what() << '\n';
        return 1;
    }
}
