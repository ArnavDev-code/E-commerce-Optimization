# One image for a hosted demo: builds the web app, then serves it from the API.
# Debian-based image on purpose: Alpine's small thread stack makes Rollup's
# native parser fail with "Code is nested too deeply".
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci
# The lock file was made on Windows and can omit this platform's Rollup binary.
RUN npm ls @rollup/rollup-linux-x64-gnu >/dev/null 2>&1 \
    || npm install --no-save @rollup/rollup-linux-x64-gnu@$(node -p "require('rollup/package.json').version")
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 STATIC_DIR=/app/static
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ .
COPY --from=web /web/dist /app/static
# Migrate, then serve on the port the host provides.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
