#!/usr/bin/env bash
set -euo pipefail

run_dir="/out/runs/$JAYTESTPILOT_RUN_ID"
{
    printf 'Runner uid=%s, Docker socket=%s\n' "$(id -u)" "$(test -S /var/run/docker.sock && echo present || echo absent)"
    test "$(id -u)" -ne 0
    test ! -S /var/run/docker.sock
    python --version
    timeout --signal=TERM --kill-after=10s 120s python -m pytest \
        -q -o cache_dir=/tmp/pytest-cache --alluredir "$run_dir/allure-results" \
        tests/test_generated_login.py
} 2>&1 | tee "$run_dir/pytest.log"
