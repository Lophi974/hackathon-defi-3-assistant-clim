#!/bin/sh
# Lancé par le service n8n-import : identifiant Postgres + workflows, puis publication.
# Idempotent : relancer « docker compose up » réimporte les workflows versionnés.
set -eu

CREDS=/tmp/credentials.json
cat > "$CREDS" <<EOF
[{
  "id": "climPostgres0001",
  "name": "Postgres clim",
  "type": "postgres",
  "data": {
    "host": "postgres", "port": 5432, "database": "clim",
    "user": "${POSTGRES_USER}", "password": "${POSTGRES_PASSWORD}",
    "ssl": "disable", "allowUnauthorizedCerts": false, "sshTunnel": false
  }
}]
EOF
n8n import:credentials --input="$CREDS"
rm -f "$CREDS"

n8n import:workflow --separate --input=/import/workflows

for fichier in /import/workflows/*.json; do
  id=$(sed -n 's/^  "id": "\([^"]*\)".*/\1/p' "$fichier" | head -n 1)
  n8n publish:workflow --id="$id"
done
echo "import terminé"
