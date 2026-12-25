# 产品后端镜像（api 与 worker 共用）。构建上下文为仓库根目录。
FROM python:3.12-slim-trixie

# Tesseract and language data (Apache-2.0), used for project-local screenshot OCR.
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
ARG JTP_LIGHT=0
RUN if [ "$JTP_LIGHT" = 1 ]; then \
    uv sync --locked --no-dev --python 3.12 --no-install-package fastembed --no-install-package onnxruntime --no-install-package tokenizers; \
    else uv sync --locked --no-dev --python 3.12; fi

COPY backend/ ./
COPY infrastructure/database/migrations /app/infrastructure/database/migrations

RUN useradd --no-create-home --uid 10001 JayTestPilot && chown -R JayTestPilot /app
USER JayTestPilot

EXPOSE 8000
# 容器内绑定 0.0.0.0，宿主侧只发布到 127.0.0.1，见 compose.yaml 的端口映射。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
