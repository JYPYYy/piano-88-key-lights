#!/usr/bin/env bash
# 在 arm-free 上以普通用户 opc 安装 ESP-IDF v5.5.4。
#
# 零 root：源码进 ~/piano-build/esp-idf，工具链与 venv 进 ~/.espressif。
# 不碰系统包、不碰 Hermes 环境、不用 sudo、不加 docker 组。
#
# 已知约束：IDF v5.5.4 官方工具表在 linux-arm64 上没有 ninja（只有 cmake 有 aarch64 版），
# 所以 ninja 由 IDF 自己那个 venv 里的 pip 补，wheel 装不上就报错停手，不擅自 sudo。
set -uo pipefail

IDF_TAG="v5.5.4"
ROOT="${HOME}/piano-build"
IDF_DIR="${ROOT}/esp-idf"
LOG="${ROOT}/setup.log"

mkdir -p "${ROOT}"
exec > >(tee -a "${LOG}") 2>&1

echo "=== [$(date -Is)] 开始安装 ESP-IDF ${IDF_TAG} ==="
echo "用户=$(id -un) 主机架构=$(uname -m) 家目录=${HOME}"
echo "起始磁盘："; df -h "${HOME}" | tail -1

if [ ! -d "${IDF_DIR}/.git" ]; then
    echo "--- clone esp-idf ${IDF_TAG} ---"
    git clone -b "${IDF_TAG}" --depth 1 --shallow-submodules --recursive \
        https://github.com/espressif/esp-idf.git "${IDF_DIR}"
    rc=$?
    if [ $rc -ne 0 ]; then echo "!!! clone 失败 rc=${rc}"; exit 1; fi
else
    echo "--- esp-idf 已存在，跳过 clone ---"
fi

cd "${IDF_DIR}" || exit 1
echo "IDF commit: $(git rev-parse HEAD)"
echo "IDF describe: $(git describe --tags --always)"

echo "--- install.sh esp32s3（下载 aarch64 交叉工具链与 cmake，建独立 venv）---"
./install.sh esp32s3
rc=$?
if [ $rc -ne 0 ]; then echo "!!! install.sh 失败 rc=${rc}"; exit 1; fi

echo "--- 补 ninja（IDF 官方工具表 linux-arm64 没有 ninja）---"
# shellcheck disable=SC1091
. "${IDF_DIR}/export.sh" >/dev/null 2>&1
if command -v ninja >/dev/null 2>&1; then
    echo "ninja 已可用: $(command -v ninja) $(ninja --version)"
else
    python -m pip install --disable-pip-version-check "ninja==1.13.0"
    rc=$?
    if [ $rc -ne 0 ]; then
        echo "!!! venv 内 pip 装 ninja 失败 rc=${rc}"
        echo "!!! 这是零 root 路线的已知缺口。需要单独授权 sudo dnf install ninja-build 才能继续，本脚本不自行提权。"
        exit 2
    fi
    hash -r
    echo "ninja 就绪: $(command -v ninja) $(ninja --version)"
fi

echo "--- 版本指纹 ---"
echo "python: $(python --version 2>&1)"
echo "cmake:  $(cmake --version 2>&1 | head -1)"
echo "ninja:  $(ninja --version 2>&1)"
echo "gcc:    $(xtensa-esp32s3-elf-gcc --version 2>&1 | head -1)"
echo "idf.py: $(idf.py --version 2>&1 | head -1)"

echo "结束磁盘："; df -h "${HOME}" | tail -1
echo "工具链占用：$(du -sh "${HOME}/.espressif" 2>/dev/null | cut -f1)"
echo "源码占用：$(du -sh "${IDF_DIR}" 2>/dev/null | cut -f1)"
echo "=== [$(date -Is)] 安装完成 rc=0 ==="
