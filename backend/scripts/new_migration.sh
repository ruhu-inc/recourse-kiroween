#!/usr/bin/env bash
# Generate an Alembic migration by diffing models against a throwaway DB at head.
# Usage: scripts/new_migration.sh "message"
set -euo pipefail
MSG="${1:?migration message required}"
DB=recourse_mig_$$
ADMIN="${PG_ADMIN_USER:-alvary}"
CONTAINER="${PG_CONTAINER:-infra-postgres-1}"
docker exec "$CONTAINER" createdb -U "$ADMIN" -O recourse "$DB"
docker exec "$CONTAINER" psql -q -U "$ADMIN" -d "$DB" -c "CREATE EXTENSION IF NOT EXISTS vector;"
trap 'docker exec "$CONTAINER" psql -q -U "$ADMIN" -d recourse -c "DROP DATABASE IF EXISTS $DB;"' EXIT
URL="postgresql://recourse:recourse@localhost:5433/$DB"
DATABASE_URL="$URL" uv run alembic upgrade head
DATABASE_URL="$URL" uv run alembic revision --autogenerate -m "$MSG"
