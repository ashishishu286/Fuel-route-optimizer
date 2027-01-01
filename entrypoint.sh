#!/bin/sh
set -eu
alembic upgrade head
python -m scripts.load_fuel_data --bootstrap
exec "$@"
