cmake_minimum_required(VERSION 3.18)

# An interrupted/older configure may leave an empty value in CMakeCache.txt.
# CMake validates this variable before CUDA compiler detection, so repair it
# before project() is evaluated. Jetson Orin uses compute capability 8.7.
if(NOT DEFINED CMAKE_CUDA_ARCHITECTURES OR "${CMAKE_CUDA_ARCHITECTURES}" STREQUAL "")
  set(CMAKE_CUDA_ARCHITECTURES 87 CACHE STRING "CUDA architectures to build" FORCE)
endif()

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

add_executable(yolo_infer src/main.cpp)
target_include_directories(yolo_infer PRIVATE ${TENSORRT_INCLUDE_DIR})
target_link_libraries(yolo_infer PRIVATE CUDA::cudart ${TENSORRT_LIBRARY} ${OpenCV_LIBS})

file(MAKE_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/models)
file(MAKE_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/data)
file(MAKE_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR}/demo_output)
