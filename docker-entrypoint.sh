#!/bin/sh
set -e

attempts=0
until flask --app app init-db; do
  attempts=$((attempts + 1))
  if [ "$attempts" -ge 15 ]; then
    echo "Database did not become ready in time." >&2
    exit 1
  fi
  echo "Waiting for database (attempt ${attempts})..."
  sleep 2
done

exec gunicorn --workers 2 --bind 0.0.0.0:8000 --timeout 60 "app:create_app()"
