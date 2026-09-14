#!/usr/bin/env bash
# 在 arm-free 上以 opc 用户把最小服务跑在回环 127.0.0.1:9310，并执行权限与输入负例。
#
# 只监听回环，不碰 nginx、不碰任何现有服务、不用 sudo。
# 测试实例的管理员口令是本次随机生成的，只存在于本脚本的进程环境里，不落盘、不打印。
set -uo pipefail

ROOT=~/piano/server
VENV=${ROOT}/.venv
SRC=~/piano-build/src/server
PORT=9310

mkdir -p "${ROOT}"
# 先清掉旧副本再拷贝：cp -r 到已存在的同名目录会嵌套成 app/app，重跑就会读到旧代码。
rm -rf "${ROOT}/app" "${ROOT}/tools" "${ROOT}/tests"
cp -r "${SRC}"/app "${SRC}"/tools "${SRC}"/tests "${SRC}"/requirements.txt "${ROOT}/"

if [ ! -x "${VENV}/bin/python" ]; then
    echo "--- 建独立 venv（系统 Python 3.9，不动 Hermes、不装系统包）---"
    python3 -m venv "${VENV}" || exit 1
    "${VENV}/bin/python" -m pip install --disable-pip-version-check -q --upgrade pip
fi
echo "venv python: $("${VENV}/bin/python" --version 2>&1)"

echo "--- 安装锁定依赖 ---"
"${VENV}/bin/python" -m pip install --disable-pip-version-check -q -r "${ROOT}/requirements.txt" || exit 1
"${VENV}/bin/python" -m pip list --disable-pip-version-check 2>/dev/null | grep -iE "fastapi|uvicorn|pydantic|starlette"

# 随机测试口令，只活在本进程环境里。
TESTPW=$("${VENV}/bin/python" -c "import secrets;print(secrets.token_urlsafe(24))")
HASH=$("${VENV}/bin/python" -c "
import sys; sys.path.insert(0,'${ROOT}')
from app.security import admin_password_hash
print(admin_password_hash('''${TESTPW}'''))
")

export PIANO_BASE_DIR="${ROOT}"
export PIANO_ADMIN_USER=admin
export PIANO_ADMIN_PASS_HASH="${HASH}"
export PIANO_BIND_HOST=127.0.0.1
export PIANO_BIND_PORT=${PORT}

# 每轮从干净库开始，测试结果才可复现。
rm -f "${ROOT}/data/piano.sqlite3"*

echo "--- 启动 uvicorn（仅回环）---"
cd "${ROOT}" || exit 1
"${VENV}/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port ${PORT} \
    > "${ROOT}/server.log" 2>&1 &
SRV=$!
sleep 4

if ! kill -0 ${SRV} 2>/dev/null; then
    echo "!!! 服务启动失败，日志："
    tail -30 "${ROOT}/server.log"
    exit 1
fi
echo "服务 PID=${SRV}"
echo "--- 确认只监听回环，没有对外暴露 ---"
ss -ltnH | awk '{print $4}' | grep -E ":${PORT}$" || echo "（未见 ${PORT} 监听）"

echo "--- 独立核对响应头（不经测试脚本）---"
curl -s -D - -o /dev/null "http://127.0.0.1:${PORT}/healthz" | grep -iE "^(cache-control|x-content-type-options|x-frame-options|referrer-policy|content-security-policy)"

echo
echo "==================== 权限与输入负例 ===================="
PIANO_TEST_BASE="http://127.0.0.1:${PORT}" \
PIANO_TEST_ADMIN_PASS="${TESTPW}" \
PIANO_ADMIN_USER=admin \
"${VENV}/bin/python" "${ROOT}/tests/loopback_negative.py"
TEST_RC=$?
echo "TEST_RC=${TEST_RC}"

echo
echo "--- 管理页可达性（只确认返回 HTML 且不含数据）---"
curl -s -o /dev/null -w "GET /admin/ui = %{http_code}\n" "http://127.0.0.1:${PORT}/admin/ui"
curl -s "http://127.0.0.1:${PORT}/admin/ui" | grep -c "csrf" || true

echo
echo "--- 停服务 ---"
kill ${SRV} 2>/dev/null
wait ${SRV} 2>/dev/null
echo "服务日志尾部："
tail -12 "${ROOT}/server.log"
exit ${TEST_RC}
