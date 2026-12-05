# Reproducible build: pinned base image, pinned uv, dependencies from the frozen uv.lock.
FROM python:3.12.7-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir uv==0.11.32

WORKDIR /app

# Dependencies first (cached layer). --frozen: fail if uv.lock and pyproject.toml disagree.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen

COPY . .

EXPOSE 8000

# Default: end-to-end demo + invariant self-checks (exit code 1 on any failure). ~5 s.
CMD ["python", "run.py", "demo"]
