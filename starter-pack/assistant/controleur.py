"""Contrôleur de départ branché sur la stack n8n + Ollama + Postgres (voir infra/README.md).

    python3 simulateur/simulate.py --scenario journee_bavarde --controleur "python3 assistant/controleur.py"

La régulation reste ici, en Python, à chaque minute et sans LLM. n8n n'est appelé que quand
quelqu'un parle : il renvoie une intention structurée, et c'est ce contrôleur qui décide,
dans les limites client. Si n8n est arrêté, un repli par mots-clés prend le relais.

Point de départ volontairement simple : pas d'anticipation, pas de détection de panne de sonde.
"""
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "controleur_exemple"))
from protocole import lancer  # noqa: E402

import n8n_client  # noqa: E402

CONSIGNE_BASE = 24.5
PAS_PLAINTE = 0.5
DECALAGE_MAX = 1.5
AVANCE_PLANNING_MIN = 10      # allume un peu avant une réservation
MEMOIRE_MESSAGE_MIN = 30      # quelqu'un a parlé : la pièce n'est pas vide, même si le détecteur dit 0
ABSENCE_PAR_DEFAUT_MIN = 60
ARRET_FORCE_MIN = 60

RUN_ID = os.environ.get("RUN_ID") or time.strftime("run-%Y%m%d-%H%M%S")
SCENARIO = os.environ.get("SCENARIO")

memoire = {
    "limites": {"consigne_min": 22, "consigne_max": 27},
    "planning": [],
    "decalage": 0.0,
    "absent_jusqu": None,
    "arret_jusqu": None,
    "dernier_message": None,
    "consigne": CONSIGNE_BASE,
    "marche": False,
}


def minute_de(hhmm):
    heures, minutes = hhmm.split(":")
    return int(heures) * 60 + int(minutes)


def borner(consigne):
    limites = memoire["limites"]
    return max(limites["consigne_min"], min(limites["consigne_max"], consigne))


def fmt(valeur):
    return ("%.1f" % valeur).replace(".", ",") if valeur is not None else "?"


def initialiser(infos):
    memoire["limites"] = infos.get("limites", memoire["limites"])
    memoire["planning"] = [(minute_de(c["debut"]), minute_de(c["fin"]), c["nb"]) for c in infos.get("planning", [])]


def repli_mots_cles(texte):
    """Si n8n ne répond pas : une intention grossière, mais jamais de plantage."""
    t = texte.lower()
    nombre = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:°|degr)", t)
    if nombre:
        return {"type": "consigne", "consigne_demandee": float(nombre.group(1).replace(",", ".")), "jusqu_a": None}
    if any(m in t for m in ("chaud", "étouff", "crève", "rafraîch", "transpire")):
        return {"type": "trop_chaud", "jusqu_a": None}
    if any(m in t for m in ("froid", "gèle", "gel", "frigo")):
        return {"type": "trop_froid", "jusqu_a": None}
    return {"type": "autre", "jusqu_a": None}


def traiter_message(message, etat):
    """Applique une intention à la mémoire du contrôleur et renvoie (réponse, raison)."""
    minute = etat["minute"]
    memoire["dernier_message"] = minute
    contexte = {
        "heure": etat["heure"], "t_piece": etat["t_piece"], "t_ext": etat["t_ext"],
        "occupants_detectes": etat["occupants_detectes"],
        "consigne": memoire["consigne"], "marche": memoire["marche"],
    }
    intention = n8n_client.comprendre(
        message["texte"], occupant=message["occupant"], message_id=message["id"], minute=minute,
        heure=etat["heure"], contexte=contexte, run_id=RUN_ID, scenario=SCENARIO,
    ) or repli_mots_cles(message["texte"])

    limites = memoire["limites"]
    t_piece = fmt(etat["t_piece"])
    genre = intention.get("type")
    if genre == "trop_chaud":
        memoire["arret_jusqu"] = None
        memoire["decalage"] = max(-DECALAGE_MAX, memoire["decalage"] - PAS_PLAINTE)
        return ("La pièce est à %s °C : je baisse la consigne à %s °C." % (
            t_piece, fmt(borner(CONSIGNE_BASE + memoire["decalage"]))), "plainte chaud")
    if genre == "trop_froid":
        memoire["decalage"] = min(DECALAGE_MAX, memoire["decalage"] + PAS_PLAINTE)
        return ("La pièce est à %s °C : je remonte la consigne à %s °C." % (
            t_piece, fmt(borner(CONSIGNE_BASE + memoire["decalage"]))), "plainte froid")
    if genre == "consigne" and intention.get("consigne_demandee") is not None:
        demande = float(intention["consigne_demandee"])
        retenue = borner(demande)
        memoire["decalage"] = retenue - CONSIGNE_BASE
        if retenue != demande:
            return ("Je ne peux pas régler %s °C : les réglages autorisés vont de %s à %s °C. Je mets %s °C." % (
                fmt(demande), limites["consigne_min"], limites["consigne_max"], fmt(retenue)), "consigne bornée")
        return ("C'est noté, consigne à %s °C." % fmt(retenue), "consigne demandée")
    if genre == "arret":
        memoire["arret_jusqu"] = minute + ARRET_FORCE_MIN
        return ("J'éteins la clim pour une heure. Dites-moi si vous avez chaud.", "arrêt demandé")
    if genre in ("marche", "retour"):
        memoire["arret_jusqu"] = memoire["absent_jusqu"] = None
        return ("Bienvenue, je relance la clim à %s °C." % fmt(borner(CONSIGNE_BASE + memoire["decalage"])), genre)
    if genre == "absence":
        fin = minute_de(intention["jusqu_a"]) if intention.get("jusqu_a") else minute + ABSENCE_PAR_DEFAUT_MIN
        memoire["absent_jusqu"] = fin
        return ("Compris, je coupe la clim si la pièce est vide et je la relance vers %02d:%02d." % (
            fin // 60, fin % 60), "absence annoncée")
    if genre == "visiteurs":
        return ("C'est noté, je surveille la température pendant la réunion.", "visiteurs annoncés")
    if genre == "question":
        return ("Il fait %s °C dans la pièce, la clim est %s, consigne %s °C." % (
            t_piece, "en marche" if memoire["marche"] else "arrêtée", fmt(memoire["consigne"])), "question")
    return ("Bien reçu. La pièce est à %s °C." % t_piece, "autre")


def piece_occupee(etat):
    minute = etat["minute"]
    if memoire["absent_jusqu"] is not None:
        if minute < memoire["absent_jusqu"] and etat["occupants_detectes"] == 0:
            return False
        memoire["absent_jusqu"] = None
    if etat["occupants_detectes"] > 0:
        return True
    if memoire["dernier_message"] is not None and minute - memoire["dernier_message"] < MEMOIRE_MESSAGE_MIN:
        return True
    return any(debut - AVANCE_PLANNING_MIN <= minute < fin for debut, fin, _nb in memoire["planning"])


def decider(etat):
    reponses, raisons = [], []
    for message in etat["messages"]:
        texte, raison = traiter_message(message, etat)
        reponses.append({"message": message["id"], "texte": texte})
        raisons.append("%s : %s" % (message["occupant"], raison))

    arret_force = memoire["arret_jusqu"] is not None and etat["minute"] < memoire["arret_jusqu"]
    memoire["marche"] = piece_occupee(etat) and not arret_force
    memoire["consigne"] = borner(CONSIGNE_BASE + memoire["decalage"])
    commande = {"marche": memoire["marche"], "consigne": memoire["consigne"], "ventilation": "auto"}

    if reponses:
        commande["reponses"] = reponses
        commande["journal"] = " | ".join(raisons)
        for reponse, raison in zip(reponses, raisons):
            n8n_client.journaliser(
                run_id=RUN_ID, scenario=SCENARIO, minute=etat["minute"], heure=etat["heure"],
                message_id=reponse["message"], occupant=raison.split(" : ")[0],
                marche=commande["marche"], consigne=commande["consigne"], ventilation="auto",
                reponse=reponse["texte"], raison=raison,
            )
    return commande


if __name__ == "__main__":
    lancer(decider, initialiser)
