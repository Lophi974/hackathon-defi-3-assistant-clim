# Stack locale : n8n + Ollama + Postgres (Docker)

```
simulate.py ──JSON/ligne──► assistant/controleur.py ──(seulement quand quelqu'un parle)──► n8n
                             régule chaque minute,                                         │
                             décide dans les limites                         POST /webhook/intention
                                                                                           ▼
                                                              Ollama (qwen2.5) : phrase → intention JSON
                                                                                           │
                                                              Postgres « clim » : intentions, decisions
```

Le LLM ne pilote jamais la clim : il traduit une phrase en intention (`trop_chaud`, `absence jusqu'à 15:00`,
`consigne 10`…). Le contrôleur Python décide et borne aux limites client.

## Lancer

```bash
cd infra
cp .env.example .env            # puis changer les mots de passe et la clé de chiffrement
docker compose up -d            # 1er lancement : télécharge le modèle (~2 Go)
docker compose ps               # n8n, ollama, postgres « healthy » ; ollama-pull et n8n-import « exited (0) »
./test_stack.sh                 # envoie quelques phrases et affiche ce qui est en base
```

> Si `docker` répond `failed to connect … desktop/docker.sock`, ton contexte pointe vers Docker Desktop arrêté :
> `docker context use default`.

Puis, depuis `starter-pack/` :

```bash
SCENARIO=journee_bavarde python3 simulateur/simulate.py --scenario journee_bavarde \
    --controleur "python3 assistant/controleur.py"
```

## Services

| Service | URL (hôte) | Rôle |
|---|---|---|
| n8n | http://localhost:5678 | Workflows. Créer le compte propriétaire au premier accès |
| Ollama | http://localhost:11435 | LLM local (11434 est laissé à l'Ollama de l'hôte) |
| Postgres | localhost:5433 | Base `n8n` (interne) et base `clim` (métier). 5432 est pris par le Postgres de l'hôte |
| Tableau de bord | http://localhost:8501 | Streamlit : courbes de la journée, bilan face à la référence, conversation, intentions en base |
| `ollama-pull` | – | Télécharge `OLLAMA_MODEL` puis s'arrête |
| `n8n-import` | – | Une fois n8n démarré : importe l'identifiant Postgres et les workflows de `n8n/workflows/`, les publie, puis s'arrête |

Tous les ports écoutent sur `127.0.0.1` uniquement.

## Workflows

| Webhook | Workflow | Entrée | Sortie |
|---|---|---|---|
| `POST /webhook/intention` | `intention.json` | `{texte, occupant, message_id, minute, heure, contexte, run_id, scenario}` | `{intention: {type, intensite, consigne_demandee, jusqu_a, nb_personnes, concerne, resume}, duree_ms, erreur}` |
| `POST /webhook/decision` | `decision.json` | `{run_id, minute, heure, message_id, occupant, marche, consigne, ventilation, reponse, raison}` | `{ok: true}` |

`type` ∈ `trop_chaud`, `trop_froid`, `consigne`, `arret`, `marche`, `absence`, `retour`, `visiteurs`, `question`, `autre`.
La sortie d'Ollama est contrainte par un schéma JSON (`format`), à température 0, puis revalidée dans n8n :
le contrôleur reçoit toujours un objet complet.

Modifier un workflow dans l'interface n8n, puis l'exporter pour le versionner :

```bash
docker compose exec n8n n8n export:workflow --id=climIntention001 --pretty --output=/tmp/w.json
docker compose cp n8n:/tmp/w.json n8n/workflows/intention.json
```

## Consulter la base

```bash
docker compose exec postgres psql -U clim -d clim \
  -c "select heure, occupant, texte, intention->>'type' as type, duree_ms from intentions order by id desc limit 20"
```

## GPU NVIDIA

Sans `nvidia-container-toolkit`, Ollama tourne sur le CPU : garder `qwen2.5:3b` (1 à 3 s par phrase).
Avec le GPU (RTX 4050, 6 Go) on peut passer à `qwen2.5:7b` :

```bash
sudo apt install nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker
# dans .env : OLLAMA_MODEL=qwen2.5:7b
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d
docker compose exec ollama ollama ps     # PROCESSOR doit afficher « 100% GPU »
```

## Remettre à zéro

```bash
docker compose down        # garde les données
docker compose down -v     # efface tout : bases, modèle téléchargé, comptes n8n
```
