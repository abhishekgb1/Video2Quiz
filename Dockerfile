FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FRONTEND_DIST_DIR=/app/frontend/dist
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg tesseract-ocr build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
COPY migrations/ ./migrations/
COPY alembic.ini ./
COPY --from=frontend /app/frontend/dist ./frontend/dist
ENV OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
CMD ["sh", "-c", "mkdir -p /tmp/video2quiz && if echo \"$DATABASE_URL\" | grep -q '^sqlite'; then python -c \"import backend.models; from backend.database.database import Base, engine; Base.metadata.create_all(engine)\" && alembic stamp head; else alembic upgrade head; fi && exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
