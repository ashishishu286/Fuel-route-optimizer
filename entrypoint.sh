#!/bin/sh
set -eu
python manage.py migrate --noinput
python manage.py load_fuel_data --bootstrap
exec "$@"
