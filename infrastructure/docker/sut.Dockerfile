# 合成被测系统（SUT）。复用阶段 0 已验收的合成订单服务，按 poc/uv.lock 锁定依赖。
# poc/ 在阶段 1 只读：这里只安装与运行，不修改其代码。
FROM python:3.12-slim-trixie

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app/poc
COPY poc/pyproject.toml poc/uv.lock ./
RUN uv sync --locked --python 3.12

COPY poc/api_testing ./api_testing
COPY infrastructure/fixtures/order_sut.py ./order_sut.py

RUN useradd --no-create-home --uid 10002 sut && chown -R sut /app
USER sut

EXPOSE 8001
CMD ["uvicorn", "order_sut:app", "--host", "0.0.0.0", "--port", "8001"]
