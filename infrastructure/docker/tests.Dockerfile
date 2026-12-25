# 产品侧测试镜像。在 Compose 内部网络运行集成测试，使 Redis 无需对宿主发布。
FROM python:3.12-slim-trixie

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr=5.5.0-1+b1 tesseract-ocr-eng=1:4.1.0-2 tesseract-ocr-chi-sim=1:4.1.0-2 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --python 3.12

COPY backend/ ./
COPY tests/ /app/tests/
COPY frontend/src/app/modules.ts frontend/src/app/router.tsx /app/frontend/src/app/
COPY scripts/native-run.py scripts/report-ci.py scripts/mcp_viewer.py /app/scripts/
COPY benchmarks/knowledge_queries.json /app/benchmarks/knowledge_queries.json
COPY benchmarks/collaboration_benchmark.py benchmarks/collaboration_candidate.py benchmarks/collaboration_holdout.py benchmarks/collaboration_holdout.json benchmarks/phase2_harness.py /app/benchmarks/
COPY pilots/runner.py pilots/mobile.py pilots/protocols.py /app/pilots/
COPY infrastructure/database/migrations /app/infrastructure/database/migrations

RUN useradd --no-create-home --uid 10003 tester && chown -R tester /app
USER tester

CMD ["pytest", "-q"]
