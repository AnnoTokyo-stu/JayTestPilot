FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

COPY --from=ghcr.io/astral-sh/uv:0.13.13 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group runner --python /usr/bin/python3 --no-python-downloads

COPY browsers/ browsers/
COPY tests/conftest.py tests/conftest.py
COPY runner/entrypoint.sh entrypoint.sh

ENV PATH="/app/.venv/bin:$PATH" HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
ENTRYPOINT ["bash", "/app/entrypoint.sh"]
