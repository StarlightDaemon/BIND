# Dual-container variant -- used by docker-compose.yml.
# bind-daemon and bind-rss run as separate services; CMD is overridden per
# service in docker-compose.yml. No supervised entrypoint or tini.
# For the single-container production variant see docker/Dockerfile.single.

# Stage 1: build the React frontend
FROM node:24-slim AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python app
FROM python:3.11-slim
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libxml2-dev \
    libxslt-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN python -I -S -c 'import sys; sys.exit(sys.version_info[:3] < (3, 11, 5))' \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/
COPY --from=frontend-builder /app/src/static/dist /app/src/static/dist

ENV PYTHONPATH=/app BIND_DB_PATH=/app/data/bind.db

RUN useradd -r -U -u 1001 -s /bin/false bind \
    && install -d -m 0750 -o bind -g bind /app/data /app/logs

USER bind

CMD ["python", "-m", "src.bind", "daemon"]
