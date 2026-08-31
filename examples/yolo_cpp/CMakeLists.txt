cmake_minimum_required(VERSION 3.18)
project(jetson_yolo_cpp LANGUAGES CXX CUDA)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(CUDAToolkit REQUIRED)
find_package(OpenCV REQUIRED COMPONENTS core imgproc imgcodecs videoio highgui)
find_path(TENSORRT_INCLUDE_DIR NvInfer.h PATHS /usr/include/aarch64-linux-gnu /usr/include)
find_library(TENSORRT_LIBRARY nvinfer PATHS /usr/lib/aarch64-linux-gnu /usr/lib)

if(NOT TENSORRT_INCLUDE_DIR OR NOT TENSORRT_LIBRARY)
  message(FATAL_ERROR "TensorRT development files were not found; install nvidia-jetpack")
endif()

add_executable(jetson_yolo_env_check src/main.cpp)
target_include_directories(jetson_yolo_env_check PRIVATE ${TENSORRT_INCLUDE_DIR})
target_link_libraries(jetson_yolo_env_check PRIVATE CUDA::cudart ${TENSORRT_LIBRARY} ${OpenCV_LIBS})

file(MAKE_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/models)
