# syntax=docker/dockerfile:1.7
FROM node:22-alpine AS frontend
WORKDIR /build
COPY src/frontend/package.json src/frontend/package-lock.json ./
RUN npm ci
COPY src/frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data/storage \
    DATABASE_URL=sqlite+aiosqlite:////app/data/app.db

RUN apt-get update \
 && apt-get install -y --no-install-recommends nginx supervisor openssl curl git openssh-client libgl1 libglib2.0-0 tesseract-ocr tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/* /etc/nginx/sites-enabled/default \
 && mkdir -p /usr/share/nginx/html /app/data/storage \
 && chown -R www-data:www-data /app/data

WORKDIR /app/src/backend
COPY src/backend/pyproject.toml ./
RUN pip install --no-cache-dir '.[archive]'
COPY src/backend/app ./app
COPY --from=frontend /build/dist /usr/share/nginx/html
COPY docker/nginx.conf /etc/importdoc-nginx.conf
COPY docker/render-supervisor.conf /etc/importdoc-supervisor.conf
COPY docker/render-start.sh /usr/local/bin/importdoc-render
RUN sed -i 's/\r$//' /usr/local/bin/importdoc-render \
 && sed -i -e '1i daemon off;' -e 's/^worker_processes auto;/worker_processes 1;/' /etc/nginx/nginx.conf \
 && sed -i 's|application/javascript[[:space:]]*js;|application/javascript js mjs;|' /etc/nginx/mime.types
EXPOSE 10000
CMD ["sh", "/usr/local/bin/importdoc-render"]
