#!/usr/bin/env bash
# 沙箱专用环境准备脚本（幂等，可重复执行）
#
# 目的：在无 sudo 的 Linux 沙箱里把 Playwright + Chromium 跑起来。
# 说明：这里的手段属于「环境适配技巧」，不是产品代码。用户本机（WSL2，
#       有 sudo）应当直接用 `playwright install --with-deps chromium`，不要用本脚本。
#
# 用法： bash scripts/sandbox_setup.sh
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
POC_DIR="$REPO_ROOT/poc"
ENVFIX="/tmp/envfix"
SUT_DIR="${SUT_DIR:-/tmp/sut/juice/juice-shop_20.5.0}"
SUT_VERSION="20.5.0"

echo "==> 1/4 Python 3.12 + 依赖（uv）"
cd "$POC_DIR"
uv python install 3.12 >/dev/null 2>&1 || true
uv sync --quiet

echo "==> 2/4 Playwright Chromium"
"$POC_DIR/.venv/bin/playwright" install chromium 2>&1 | tail -2

echo "==> 3/4 补齐缺失的系统库（无 sudo 场景）"
mkdir -p "$ENVFIX/debs" "$ENVFIX/libs"
if [ ! -e "$ENVFIX/libs/usr/lib/x86_64-linux-gnu/libXdamage.so.1" ]; then
  cd "$ENVFIX/debs"
  apt-get download libxdamage1 >/dev/null 2>&1
  dpkg-deb -x libxdamage1_*.deb "$ENVFIX/libs"
fi
export LD_LIBRARY_PATH="$ENVFIX/libs/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
echo "    libXdamage ok: $(ls "$ENVFIX/libs/usr/lib/x86_64-linux-gnu/" | grep -c libXdamage)"

echo "==> 4/4 OWASP Juice Shop $SUT_VERSION（官方预编译包）"
if [ ! -d "$SUT_DIR" ]; then
  mkdir -p "$(dirname "$SUT_DIR")"
  cd "$(dirname "$SUT_DIR")"
  curl -sL --max-time 300 -o js.tgz \
    "https://github.com/juice-shop/juice-shop/releases/download/v${SUT_VERSION}/juice-shop-${SUT_VERSION}_node22_linux_x64.tgz"
  tar xzf js.tgz && rm -f js.tgz
fi
echo "    SUT: $SUT_DIR"
echo "    版本: $(python3 -c "import json;print(json.load(open('$SUT_DIR/package.json'))['version'])")"

echo ""
echo "完成。运行测试请用： bash scripts/with_sut.sh poc/.venv/bin/pytest poc/tests/test_baseline_journey.py -q"
