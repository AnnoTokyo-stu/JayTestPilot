FROM mcr.microsoft.com/playwright/python:v1.65.3-noble
COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv PATH=/opt/venv/bin:$PATH \
    HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --only-group web-runner --python /usr/bin/python3 --no-python-downloads
COPY infrastructure/docker/run_api.py ./run_api.py
USER 10004:10004
ENTRYPOINT ["python", "/app/run_api.py"]
