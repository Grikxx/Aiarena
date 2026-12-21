# Source this in a developer shell from the project root after starting db.
export PGHOST=127.0.0.1
export PGDATABASE=parapet
export PGUSER=parapet
export PGPORT
PGPORT=$(docker compose port db 5432 | awk -F: 'NR == 1 {print $NF}')
export PGPASSWORD
PGPASSWORD=${POSTGRES_PASSWORD:-$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)}
if [ -z "$PGPORT" ] || [ -z "$PGPASSWORD" ]; then
    echo "Start the Compose database and check .env first." >&2
    return 1
fi
