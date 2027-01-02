#!/bin/sh
# Apply migrations on start, then run the given command (gunicorn by default).
set -e
python manage.py migrate --noinput
# The shared cache's table (config/settings/prod.py); does nothing once it exists.
python manage.py createcachetable
# This version's scripts and styles, for pages open while the next one takes over
# (travel/assets.py). The app starts without them too.
python manage.py keep_assets || echo "Couldn't keep this build's files"
exec "$@"
