# The host program, from the same sources as the firmware. Built by firmware/tests/build_host.py.
cmake_minimum_required(VERSION 3.16)
project(fwhost C CXX)

set(FIRMWARE ${CMAKE_CURRENT_SOURCE_DIR}/../..)
set(DEPS ${FIRMWARE}/.deps)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
add_compile_options(-O2 -g)  # no build type: those define NDEBUG, and the checks inside littlefs must stay on

add_library(littlefs STATIC ${DEPS}/littlefs/lfs.c ${DEPS}/littlefs/lfs_util.c)
target_include_directories(littlefs SYSTEM PUBLIC ${DEPS}/littlefs)
target_compile_definitions(littlefs PRIVATE LFS_NO_DEBUG LFS_NO_WARN LFS_NO_ERROR)  # they would print on stdout

add_executable(fwhost
    main.cpp
    littlefs_files.cpp
    simulated_flash.cpp
    ${FIRMWARE}/common/store.cpp)
target_include_directories(fwhost PRIVATE ${FIRMWARE}/common)
target_compile_options(fwhost PRIVATE -Wall -Wextra)
target_link_libraries(fwhost PRIVATE littlefs)
