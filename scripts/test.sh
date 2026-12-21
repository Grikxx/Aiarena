#!/bin/sh
set -eu
python3 scripts/configure.py
docker compose up --wait -d db
. ./scripts/db-env.sh
export AIARENA_TEST_DATABASE=1
uv run --locked pytest "$@"
