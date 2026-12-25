#!/bin/sh
# Apply migrations on start, then run the given command (gunicorn by default).
set -e
python manage.py migrate --noinput
# The shared cache's table (config/settings/prod.py); does nothing once it exists.
python manage.py createcachetable
exec "$@"
