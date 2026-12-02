"""Appels du contrôleur vers les workflows n8n (stack Docker de infra/).

    POST {N8N_URL}/webhook/intention   une phrase -> une intention structurée (via Ollama)
    POST {N8N_URL}/webhook/decision    trace d'une décision dans Postgres

Bibliothèque standard uniquement. Si n8n ne répond pas, les fonctions renvoient None
au lieu de lever : le contrôleur doit continuer de piloter la clim sans le LLM.
"""
import json
import os
import sys
import urllib.error
import urllib.request

N8N_URL = os.environ.get("N8N_URL", "http://localhost:5678").rstrip("/")
DELAI_INTENTION_S = float(os.environ.get("N8N_DELAI_INTENTION", "20"))
DELAI_JOURNAL_S = float(os.environ.get("N8N_DELAI_JOURNAL", "2"))


def _poster(chemin, corps, delai):
    requete = urllib.request.Request(
        N8N_URL + chemin,
        data=json.dumps(corps, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(requete, timeout=delai) as reponse:
            return json.loads(reponse.read().decode("utf-8") or "{}")
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as erreur:
        print("n8n %s injoignable : %s" % (chemin, erreur), file=sys.stderr)
        return None


def comprendre(texte, occupant=None, message_id=None, minute=None, heure=None, contexte=None,
               run_id=None, scenario=None):
    """Renvoie l'intention ({type, intensite, consigne_demandee, jusqu_a, ...}) ou None."""
    reponse = _poster("/webhook/intention", {
        "texte": texte, "occupant": occupant, "message_id": message_id, "minute": minute, "heure": heure,
        "contexte": contexte or {}, "run_id": run_id, "scenario": scenario,
    }, DELAI_INTENTION_S)
    if not reponse or not isinstance(reponse.get("intention"), dict):
        return None
    if reponse.get("erreur"):
        print("n8n intention : %s" % reponse["erreur"], file=sys.stderr)
    return reponse["intention"]


def journaliser(**decision):
    """Trace une décision (marche, consigne, reponse, raison...) dans Postgres via n8n."""
    _poster("/webhook/decision", decision, DELAI_JOURNAL_S)
