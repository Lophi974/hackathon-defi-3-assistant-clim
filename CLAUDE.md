# Travail sur le dashboard COOL RUNNER

## Méthode (non négociable)

- Ne prends aucune décision seul : propose 2 ou 3 options (avantages et inconvénients), puis attends le choix.
- Une étape à la fois. À la fin de chaque étape, résume ce que tu as fait et attends une confirmation explicite.
- Avant toute modification de fichier, montre quels fichiers et quelles lignes changent, et pourquoi.
- Périmètre : uniquement `infra/dashboard/` et le service `dashboard` de `infra/docker-compose.yml`.
  Ne modifie jamais `starter-pack/simulateur/`, `starter-pack/scenarios/` ni les contrôleurs.
- Pas de nouvelle dépendance (pip, image Docker…) sans accord.
- Git : branche dédiée et petits commits. Montre chaque message de commit avant de commiter, et ne pushe jamais sans accord.
- En cas de doute sur le sens d'une colonne ou d'une donnée, pose la question. N'invente rien.

## Données du dashboard

Référence : `starter-pack/simulateur/CONTRAT.md` §6 et `COMPORTEMENT.md` §8. En cas d'écart, c'est le contrat qui fait foi.

- Le dashboard est montré à la démo sur un **scénario inconnu**. Il doit fonctionner avec n'importe quel CSV du simulateur, sans rien coder en dur propre à un scénario.
- Sources, dans `RESULTATS_DIR/<scenario>/` :
  - `direct.csv` : écrit pendant le run, 21 colonnes ;
  - `journee.csv` : écrit à la fin, avec en plus la vérité (`t_reelle`, `presence_reelle`, `inconfort`, `evenements`…) ;
  - `bilan.json` : écrit à la fin, avec la `reference` à 18 °C.
  - Au début d'un run, `journee.csv` et `bilan.json` sont supprimés.
- Le CSV contient au plus 1440 lignes, une par minute (moins avec `--jusqu`). Les booléens valent `1`/`0`, un `null` donne une cellule vide, les listes sont en JSON.
- Dans `messages`, `reponses` et `evenements`, une cellule vide veut dire liste vide.
- Pièges :
  - `t_piece` et `t_reprise` peuvent être vides ou fausses (sonde en panne) ;
  - `consigne` (appliquée) n'est pas `consigne_demandee` ;
  - `puissance_w` est électrique, pas frigorifique ;
  - `journal` peut être du texte ou un objet JSON.
- Plage de confort : 23 à 26 °C sur la température **réelle**.
- Le conteneur lit les résultats en lecture seule dans `/data/resultats` (variable `RESULTATS_DIR` de `infra/.env`). `app.py` est monté à chaud.
- Pour tester : `cd infra && docker compose up -d --build dashboard`, puis ouvrir http://localhost:8501.
