#!/bin/sh
# Apply migrations on start, then run the given command (gunicorn by default).
set -e
python manage.py migrate --noinput
exec "$@"
