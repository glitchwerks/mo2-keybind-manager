cmake_minimum_required(VERSION 3.21)
project(KeybindDiscovery VERSION 0.2.0 LANGUAGES CXX)

find_package(CommonLibSSE CONFIG REQUIRED)
add_library(KeybindDiscovery SHARED src/plugin.cpp src/mcm_capture.cpp)
target_compile_features(KeybindDiscovery PRIVATE cxx_std_23)
target_link_libraries(KeybindDiscovery PRIVATE CommonLibSSE::CommonLibSSE)

include(CTest)
if(BUILD_TESTING)
    add_executable(mcm_protocol_test src/mcm_protocol_test.cpp)
    target_compile_features(mcm_protocol_test PRIVATE cxx_std_23)
    add_test(NAME mcm_protocol COMMAND mcm_protocol_test)
endif()
