#!/bin/sh
# No schema creation, migration, seeding or credential mutation in production startup.
set -eu
test "${FLASK_PORT:-8630}" = 8630 || { echo 'Container listener must remain 8630; align Dockerfile/Compose/Gunicorn before changing it.' >&2; exit 1; }
if [ "${1:-}" = gunicorn ]; then
  python scripts/check-container-readiness.py
fi
# Explicit one-off Flask migration commands remain operator-controlled, never automatic.
exec "$@"
