#!/bin/sh
set -eu

if [ "${1:-}" = worker ]; then
    until curl -fsS http://127.0.0.1:8012/api/v1/health >/dev/null 2>&1; do
        sleep 1
    done
    exec python -m app.worker
fi

: "${BIOTURING_API_KEY:?Set BIOTURING_API_KEY in Render}"
: "${BIOTURING_BASE_URL:?Set BIOTURING_BASE_URL in Render}"
port=${PORT:-10000}
case "$port" in
    *[!0-9]*) exit 1 ;;
esac

sed -e 's/server backend:8012;/server 127.0.0.1:8012;/' \
    -e "s/listen 80;/listen ${port};/" \
    -e "s/listen \[::\]:80;/listen [::]:${port};/" \
    -e '/location = \/healthz {/,/^    }/c\    location = /healthz {\n        proxy_pass http://backend/api/v1/health;\n    }' \
    /etc/importdoc-nginx.conf > /etc/nginx/conf.d/importdoc.conf

nginx -t
exec supervisord -n -c /etc/importdoc-supervisor.conf
