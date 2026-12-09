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
: "${IMPORTDOC_DEMO_PASSWORD:?Set IMPORTDOC_DEMO_PASSWORD in Render}"
port=${PORT:-10000}
case "$port" in
    *[!0-9]*) exit 1 ;;
esac

hash=$(printf '%s\n' "$IMPORTDOC_DEMO_PASSWORD" | openssl passwd -apr1 -stdin)
printf 'demo:%s\n' "$hash" > /etc/nginx/importdoc.htpasswd
chown root:www-data /etc/nginx/importdoc.htpasswd
chmod 640 /etc/nginx/importdoc.htpasswd
unset IMPORTDOC_DEMO_PASSWORD hash

sed -e 's/server backend:8012;/server 127.0.0.1:8012;/' \
    -e "s/listen 80;/listen ${port};/" \
    -e "s/listen \[::\]:80;/listen [::]:${port};/" \
    -e '/server_name _;/a\    auth_basic "ImportDoc demo";\n    auth_basic_user_file /etc/nginx/importdoc.htpasswd;' \
    -e '/location = \/healthz {/,/^    }/c\    location = /healthz {\n        auth_basic off;\n        proxy_pass http://backend/api/v1/health;\n    }' \
    /etc/importdoc-nginx.conf > /etc/nginx/conf.d/importdoc.conf

nginx -t
exec supervisord -n -c /etc/importdoc-supervisor.conf
