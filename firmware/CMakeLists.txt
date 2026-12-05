# 钢琴 88 键提示灯 — 阶段1 最小联网/OTA/诊断固件
# 目标：ESP32-S3（S3-Zero，目标 4MB Flash / 2MB PSRAM，硬件尚未实测）
# 本工程不含 USB Host、灯带驱动、曲谱解析与识谱。

cmake_minimum_required(VERSION 3.16)

# 固件版本号：由 version.txt 单一来源提供，构建脚本据此命名产物与 manifest。
file(STRINGS "${CMAKE_CURRENT_LIST_DIR}/version.txt" PIANO_FW_VERSION LIMIT_COUNT 1)
string(STRIP "${PIANO_FW_VERSION}" PIANO_FW_VERSION)
set(PROJECT_VER "${PIANO_FW_VERSION}")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(piano-net-min)
