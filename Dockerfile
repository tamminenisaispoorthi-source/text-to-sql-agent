# --- Stage 1: build the React UI (frontend/) into static files.
FROM node:24-slim AS ui
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# vite.config.js writes the build to ../api/app/static, i.e. /build/api/app/static.
RUN npm run build

# --- Stage 2: the API. Only the built UI files are copied over; no Node in the final image.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /srv
COPY api/requirements.txt .
RUN pip install -r requirements.txt

COPY api/app ./app
COPY --from=ui /build/api/app/static ./app/static

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8080
# Cloud Run sets $PORT. --factory builds the app at startup (no import-time DB connection).
CMD ["sh", "-c", "uvicorn app.main:create_app --factory --host 0.0.0.0 --port ${PORT} --proxy-headers --no-server-header"]
