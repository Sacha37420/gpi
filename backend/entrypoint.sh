#!/bin/sh
set -e

echo "Applying database migrations..."
python manage.py migrate --noinput

# Pas de `loaddata initial_roles` ici : les rôles sont seedés par la migration
# initiale, par nom et non par clé primaire (cf. 0001_initial.py).

exec "$@"
