#!/usr/bin/env bash
# Vérifie la stack : quelques phrases passées au webhook d'intention, puis ce qui est en base.
set -euo pipefail
cd "$(dirname "$0")"
N8N_URL="${N8N_URL:-http://localhost:5678}"

phrase() {
  curl -sS -m 60 -X POST "$N8N_URL/webhook/intention" -H 'Content-Type: application/json' \
    -d "{\"texte\": \"$1\", \"occupant\": \"$2\", \"heure\": \"14:05\", \"run_id\": \"test_stack\",
         \"contexte\": {\"t_piece\": 25.8, \"t_ext\": 31, \"consigne\": 24.5, \"marche\": true, \"occupants_detectes\": 6}}"
  echo
}

phrase "j'ai chaud" lea
phrase "mets 10 degrés" client
phrase "on part en réunion jusqu'à 15h" tom
phrase "il gèle ici, on peut monter un peu ?" ines
phrase "quatre clients arrivent dans 5 minutes" maya

docker compose exec -T postgres psql -U "${POSTGRES_USER:-clim}" -d clim -c \
  "select heure, occupant, texte, intention->>'type' as type, intention->>'consigne_demandee' as consigne,
          intention->>'jusqu_a' as jusqu_a, duree_ms, erreur
     from intentions where run_id = 'test_stack' order by id desc limit 5"
