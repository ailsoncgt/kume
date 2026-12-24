#!/bin/sh
set -e

if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  mkdir -p staticfiles
  python manage.py migrate --noinput
fi
exec "$@"
