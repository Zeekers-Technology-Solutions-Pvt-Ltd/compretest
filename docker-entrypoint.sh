#!/bin/sh
set -e
python -m app.bootstrap
exec "$@"
