# Stage 1: Build offline React + Tailwind + Vazirmatn PWA bundle
FROM node:22-alpine AS frontend-builder
WORKDIR /build/app/frontend
COPY app/frontend/package*.json ./
RUN npm ci
COPY app/frontend/ ./
RUN npm run build

# Stage 2: Single-process Python 3.11 FastAPI runtime
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    PORT=8080

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini pyproject.toml .env.example ./
COPY app/__init__.py ./app/
COPY app/backend ./app/backend
COPY --from=frontend-builder /build/app/static ./app/static
COPY scripts ./scripts
COPY docs ./docs

RUN mkdir -p /app/data/db /app/data/uploads /app/data/vectors /app/data/models-config /app/data/logs /app/data/knowledge-packs /app/data/backups

VOLUME ["/app/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/health || exit 1

CMD ["uvicorn", "app.backend.main:app", "--host", "0.0.0.0", "--port", "8080"]
