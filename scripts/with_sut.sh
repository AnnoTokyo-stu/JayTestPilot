#!/usr/bin/env bash
# 在同一个 shell 调用里：启动 SUT → 等待就绪 → 执行给定命令 → 清理 SUT。
#
# 为什么需要这个脚本：当前沙箱的执行环境不保留跨命令的后台进程，
# 每次 bash 调用结束后 SUT 进程会被回收。因此凡是要访问 SUT 的命令，
# 都必须和 SUT 的启动放在同一次调用里。
#
# 用法：
#   bash scripts/with_sut.sh poc/.venv/bin/pytest poc/tests -q
#   bash scripts/with_sut.sh --keep-log artifacts/runs/xxx/sut.log poc/.venv/bin/pytest -q
set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SUT_DIR="${SUT_DIR:-/tmp/sut/juice/juice-shop_20.5.0}"
SUT_PORT="${SUT_PORT:-3000}"
SUT_LOG=""
export LD_LIBRARY_PATH="/tmp/envfix/libs/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"

if [ "${1:-}" = "--keep-log" ]; then
  SUT_LOG="$2"; shift 2
fi

# 保留 --fresh 调用方式。v20.5.0 启动时会重建测试数据库。
if [ "${1:-}" = "--fresh" ]; then
  shift
fi

if [ ! -d "$SUT_DIR" ]; then
  echo "SUT 不存在：$SUT_DIR（先运行 bash scripts/sandbox_setup.sh）" >&2
  exit 2
fi

if [ -z "$SUT_LOG" ]; then
  SUT_LOG="$(mktemp /tmp/sut-XXXXXX.log)"
else
  mkdir -p "$(dirname "$SUT_LOG")"
fi

cleanup() {
  if [ -n "${SUT_PID:-}" ] && kill -0 "$SUT_PID" 2>/dev/null; then
    kill "$SUT_PID" 2>/dev/null || true
    wait "$SUT_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "[with_sut] 启动 Juice Shop :$SUT_PORT（日志 $SUT_LOG）"
# 注意：不要设置 NODE_ENV=test，该模式下 Juice Shop 不挂载 frontend/dist 静态资源，
# 根路径会返回 404 "Cannot GET /"。
( cd "$SUT_DIR" && PORT="$SUT_PORT" exec node --require "$REPO_ROOT/scripts/loopback-sut.cjs" build/app.js ) >"$SUT_LOG" 2>&1 &
SUT_PID=$!

for i in $(seq 1 60); do
  if curl -sf -o /dev/null --max-time 1 "http://127.0.0.1:$SUT_PORT/"; then
    echo "[with_sut] 就绪，用时 ${i}s"
    break
  fi
  if ! kill -0 "$SUT_PID" 2>/dev/null; then
    echo "[with_sut] SUT 启动失败，日志：" >&2
    tail -30 "$SUT_LOG" >&2
    exit 3
  fi
  sleep 1
done

if ! curl -sf -o /dev/null --max-time 2 "http://127.0.0.1:$SUT_PORT/"; then
  echo "[with_sut] 等待超时（60s）" >&2
  tail -30 "$SUT_LOG" >&2
  exit 4
fi

echo "[with_sut] 执行： $*"
"$@"
RC=$?
echo "[with_sut] 命令退出码 $RC，清理 SUT"
exit $RC
