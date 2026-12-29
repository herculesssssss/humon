# Stage 1: Build React frontend
FROM node:20-alpine AS frontend-builder
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: Python FastAPI runtime serving API + built SPA
FROM python:3.12-slim
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HUMON_STATIC_DIR=/app/static \
    HUMON_DATABASE_URL=sqlite:////app/data/humon.db \
    HUMON_CONFIG_PATH=/app/config.yaml

COPY backend/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY --from=frontend-builder /web/dist ./static

RUN mkdir -p /app/data && useradd -m -u 10001 humon && chown -R humon:humon /app
USER humon

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
