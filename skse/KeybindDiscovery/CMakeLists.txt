cmake_minimum_required(VERSION 3.21)
project(KeybindDiscovery VERSION 0.1.0 LANGUAGES CXX)

find_package(CommonLibSSE CONFIG REQUIRED)
add_library(KeybindDiscovery SHARED src/plugin.cpp)
target_compile_features(KeybindDiscovery PRIVATE cxx_std_23)
target_link_libraries(KeybindDiscovery PRIVATE CommonLibSSE::CommonLibSSE)
