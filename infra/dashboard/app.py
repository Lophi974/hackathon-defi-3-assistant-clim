"""Tableau de bord de la pièce : courbes de la journée, bilan face à la référence, conversation.

Sources :
  - RESULTATS_DIR/<scenario>/direct.csv   écrit minute par minute pendant la simulation
  - RESULTATS_DIR/<scenario>/journee.csv  écrit à la fin, avec la vérité (t_reelle, presence_reelle…)
  - RESULTATS_DIR/<scenario>/bilan.json   écrit à la fin, avec la référence à 18 °C
  - Postgres « clim » : tables intentions et decisions, remplies par les workflows n8n
"""
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

RESULTATS = Path(os.environ.get("RESULTATS_DIR", "/data/resultats"))
PLAGE_CONFORT = (23.0, 26.0)
JOUR = pd.Timestamp("2026-12-02")

st.set_page_config(page_title="COOL RUNNER · tableau de bord", page_icon="❄️", layout="wide")


# ---------------------------------------------------------------- données

def scenarios():
    if not RESULTATS.is_dir():
        return []
    dossiers = [d for d in RESULTATS.iterdir() if d.is_dir() and any((d / f).is_file() for f in ("direct.csv", "journee.csv"))]
    return [d.name for d in sorted(dossiers, key=lambda d: max(f.stat().st_mtime for f in d.iterdir()), reverse=True)]


def json_ou_vide(valeur):
    if not isinstance(valeur, str) or not valeur.strip():
        return []
    try:
        return json.loads(valeur)
    except ValueError:
        return []


def charger_journee(dossier):
    """Le CSV le plus complet disponible : journee.csv s'il est plus récent que direct.csv."""
    direct, complet = dossier / "direct.csv", dossier / "journee.csv"
    fichier, verite = direct, False
    if complet.is_file() and (not direct.is_file() or complet.stat().st_mtime >= direct.stat().st_mtime):
        fichier, verite = complet, True
    if not fichier.is_file():
        return None, False
    df = pd.read_csv(fichier)
    df["t"] = JOUR + pd.to_timedelta(df["minute"], unit="m")
    return df, verite


def charger_bilan(dossier):
    fichier = dossier / "bilan.json"
    if not fichier.is_file():
        return None
    return json.loads(fichier.read_text(encoding="utf-8"))


@st.cache_resource
def connexion_pg():
    import psycopg
    return psycopg.connect(
        host=os.environ.get("PGHOST", "postgres"), port=int(os.environ.get("PGPORT", 5432)),
        dbname=os.environ.get("PGDATABASE", "clim"), user=os.environ.get("PGUSER", "clim"),
        password=os.environ.get("PGPASSWORD", ""), autocommit=True, connect_timeout=3,
    )


def requete_pg(sql, params=()):
    try:
        with connexion_pg().cursor() as cur:
            cur.execute(sql, params)
            colonnes = [c.name for c in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=colonnes), None
    except Exception as erreur:  # base arrêtée, table absente… le reste du tableau de bord doit vivre
        connexion_pg.clear()
        return None, str(erreur)


# ---------------------------------------------------------------- vues

def fmt(valeur, unite="", decimales=1):
    if valeur is None or (isinstance(valeur, float) and pd.isna(valeur)):
        return "–"
    return ("%.*f" % (decimales, valeur)).replace(".", ",") + unite


def indicateurs(df, bilan):
    derniere = df.iloc[-1]
    if bilan:
        ref = bilan.get("reference", {})
        budget = bilan["budget_confort"]
        c = st.columns(6)
        c[0].metric("kWh", fmt(bilan["kwh"], decimales=2),
                    delta="%s %% vs 18 °C" % fmt(-bilan.get("gain_kwh_pct", 0)), delta_color="inverse")
        c[1].metric("Référence 18 °C", fmt(ref.get("kwh"), " kWh", 2))
        c[2].metric("Minutes-personne d'inconfort", bilan["minutes_personne_inconfort"],
                    delta="budget %d : %s" % (budget["limite_minutes_personne"], "OK" if budget["respecte"] else "DÉPASSÉ"),
                    delta_color="normal" if budget["respecte"] else "inverse")
        c[3].metric("Minutes d'inconfort", bilan["minutes_inconfort"],
                    help="dont %d trop chaud, %d trop froid" % (bilan["minutes_trop_chaud"], bilan["minutes_trop_froid"]))
        c[4].metric("Plaintes (sans effet)", "%d (%d)" % (bilan["plaintes"], bilan["plaintes_sans_effet"]))
        c[5].metric("Hors limites client", "%d min" % bilan["minutes_hors_limites_client"])
    else:
        c = st.columns(5)
        c[0].metric("Heure simulée", derniere["heure"])
        c[1].metric("Pièce (sonde)", fmt(derniere["t_piece"], " °C"))
        c[2].metric("Consigne", fmt(derniere["consigne"], " °C") if derniere["marche"] else "clim arrêtée")
        c[3].metric("Puissance", "%d W" % derniere["puissance_w"])
        c[4].metric("kWh depuis minuit", fmt(derniere["kwh_cumules"], decimales=2))
        st.caption("Simulation en cours : le bilan face à la référence s'affichera à la fin du run.")


def courbes(df, verite):
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.04,
                        row_heights=[0.55, 0.25, 0.2],
                        subplot_titles=("Températures", "Clim", "Occupants"))
    fig.add_hrect(y0=PLAGE_CONFORT[0], y1=PLAGE_CONFORT[1], row=1, col=1, line_width=0,
                  fillcolor="seagreen", opacity=0.12, annotation_text="confort", annotation_position="top left")
    consigne = df["consigne"].where(df["marche"] == 1)
    series = [
        ("t_ext", "Extérieur", dict(color="#b0b0b0", dash="dot")),
        ("t_piece", "Sonde pièce", dict(color="#1f77b4")),
        ("t_reprise", "Sonde reprise", dict(color="#9467bd", width=1)),
    ]
    if verite:
        series.append(("t_reelle", "Réelle (vérité)", dict(color="#d62728", width=2)))
    for colonne, nom, ligne in series:
        fig.add_trace(go.Scatter(x=df["t"], y=df[colonne], name=nom, line=ligne), row=1, col=1)
    fig.add_trace(go.Scatter(x=df["t"], y=consigne, name="Consigne (clim en marche)",
                             line=dict(color="#ff7f0e", shape="hv", width=2)), row=1, col=1)

    fig.add_trace(go.Scatter(x=df["t"], y=df["puissance_w"], name="Puissance électrique (W)",
                             fill="tozeroy", line=dict(color="#17becf", width=1)), row=2, col=1)
    bloque = df[df["compresseur_bloque"] == 1]
    if len(bloque):
        fig.add_trace(go.Scatter(x=bloque["t"], y=[0] * len(bloque), mode="markers", name="Compresseur bloqué",
                                 marker=dict(color="red", symbol="x", size=6)), row=2, col=1)

    fig.add_trace(go.Scatter(x=df["t"], y=df["occupants_detectes"], name="Détectés",
                             line=dict(color="#2ca02c", shape="hv")), row=3, col=1)
    if verite:
        fig.add_trace(go.Scatter(x=df["t"], y=df["presence_reelle"], name="Présents (vérité)",
                                 line=dict(color="#8c564b", shape="hv", dash="dash")), row=3, col=1)

    # Les messages, en repères verticaux sur les températures
    avec_message = df[df["messages"].fillna("").astype(str).str.len() > 2]
    if len(avec_message):
        fig.add_trace(go.Scatter(
            x=avec_message["t"], y=avec_message["t_piece"], mode="markers", name="Message",
            marker=dict(symbol="star", size=10, color="gold", line=dict(color="black", width=1)),
            hovertext=[" / ".join("%s : %s" % (m["occupant"], m["texte"]) for m in json_ou_vide(v))
                       for v in avec_message["messages"]],
            hoverinfo="text+x"), row=1, col=1)

    if verite and "evenements" in df:
        evts = df[df["evenements"].fillna("").astype(str).str.len() > 2]
        for nom, groupe in evts.groupby("evenements"):
            fig.add_vrect(x0=groupe["t"].min(), x1=groupe["t"].max(), fillcolor="orange", opacity=0.08,
                          line_width=0, annotation_text=", ".join(json_ou_vide(nom)), annotation_position="bottom left")

    fig.update_layout(height=760, hovermode="x unified", margin=dict(t=40, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.06))
    fig.update_xaxes(tickformat="%H:%M")
    fig.update_yaxes(title_text="°C", row=1, col=1)
    fig.update_yaxes(title_text="W", row=2, col=1)
    st.plotly_chart(fig, width="stretch")


def conversation(df):
    lignes = []
    for _, ligne in df.iterrows():
        reponses = {r.get("message"): r["texte"] for r in json_ou_vide(ligne.get("reponses"))}
        for m in json_ou_vide(ligne.get("messages")):
            lignes.append((ligne["heure"], m, reponses.get(m["id"]), ligne.get("journal")))
    if not lignes:
        st.info("Aucun message pour l'instant.")
        return
    for heure, message, reponse, journal in reversed(lignes):
        source = {"auto": "plainte auto", "script": "scénario", "direct": "en direct"}.get(message.get("source"), "")
        with st.chat_message("user", avatar="🧑"):
            st.markdown("**%s** · %s · _%s_  \n%s" % (message["occupant"], heure, source, message["texte"]))
        with st.chat_message("assistant", avatar="❄️"):
            if reponse:
                st.markdown(reponse)
            else:
                st.markdown(":red[pas de réponse]")
            if isinstance(journal, str) and journal:
                st.caption(journal)


def vue_postgres():
    intentions, erreur = requete_pg(
        "select recu_le, run_id, heure, occupant, texte, intention->>'type' as type, "
        "intention->>'consigne_demandee' as consigne, intention->>'jusqu_a' as jusqu_a, "
        "intention->>'resume' as resume, modele, duree_ms, erreur "
        "from intentions order by id desc limit 500")
    if erreur:
        st.warning("Postgres injoignable : %s" % erreur)
        return
    if intentions.empty:
        st.info("Aucune intention en base : le contrôleur n'a pas encore appelé n8n.")
        return
    runs = ["tous"] + sorted(intentions["run_id"].dropna().unique().tolist(), reverse=True)
    run = st.selectbox("Run", runs)
    if run != "tous":
        intentions = intentions[intentions["run_id"] == run]
    c = st.columns(3)
    c[0].metric("Phrases comprises", len(intentions))
    c[1].metric("Latence médiane LLM", "%d ms" % intentions["duree_ms"].median())
    c[2].metric("Erreurs LLM", int(intentions["erreur"].notna().sum()))
    gauche, droite = st.columns([1, 2])
    with gauche:
        st.bar_chart(intentions["type"].value_counts(), horizontal=True)
    with droite:
        st.dataframe(intentions, width="stretch", hide_index=True)

    decisions, _ = requete_pg("select recu_le, run_id, heure, occupant, marche, consigne, reponse, raison "
                              "from decisions order by id desc limit 500")
    if decisions is not None and not decisions.empty:
        st.subheader("Décisions")
        if run != "tous":
            decisions = decisions[decisions["run_id"] == run]
        st.dataframe(decisions, width="stretch", hide_index=True)


def vue_comparaison():
    lignes = []
    for nom in scenarios():
        bilan = charger_bilan(RESULTATS / nom)
        if not bilan:
            continue
        ref = bilan.get("reference", {})
        lignes.append({
            "scénario": nom, "kWh": bilan["kwh"], "kWh réf.": ref.get("kwh"), "gain %": bilan.get("gain_kwh_pct"),
            "min-pers. inconfort": bilan["minutes_personne_inconfort"],
            "budget": bilan["budget_confort"]["limite_minutes_personne"],
            "budget OK": bilan["budget_confort"]["respecte"],
            "plaintes sans effet": bilan["plaintes_sans_effet"],
            "hors limites": bilan["minutes_hors_limites_client"],
            "msg sans réponse": bilan["messages_sans_reponse"],
            "erreurs": bilan["erreurs_controleur"],
        })
    if not lignes:
        st.info("Aucun bilan terminé dans %s." % RESULTATS)
        return
    tableau = pd.DataFrame(lignes)
    st.dataframe(tableau, width="stretch", hide_index=True)
    fig = go.Figure([
        go.Bar(name="Assistant", x=tableau["scénario"], y=tableau["kWh"]),
        go.Bar(name="Référence 18 °C", x=tableau["scénario"], y=tableau["kWh réf."]),
    ])
    fig.update_layout(barmode="group", height=380, yaxis_title="kWh", margin=dict(t=20))
    st.plotly_chart(fig, width="stretch")


# ---------------------------------------------------------------- page

with st.sidebar:
    st.title("❄️ COOL RUNNER")
    disponibles = scenarios()
    choix = st.selectbox("Scénario", disponibles) if disponibles else None
    direct = st.toggle("Rafraîchir en direct", value=True)
    periode = st.slider("Toutes les (s)", 1, 10, 2, disabled=not direct)
    voir_conversation = st.toggle("Afficher la conversation", value=True)
    st.caption("Résultats lus dans `%s`" % RESULTATS)


def donnees():
    """Renvoie (df, verite, bilan) pour le scénario choisi, ou None si rien à afficher (message déjà affiché)."""
    if not choix:
        st.info("Aucun résultat dans %s. Lance une simulation depuis starter-pack/ :\n\n"
                "`python3 simulateur/simulate.py --live --controleur \"python3 assistant/controleur.py\"`" % RESULTATS)
        return None
    dossier = RESULTATS / choix
    df, verite = charger_journee(dossier)
    if df is None or df.empty:
        st.info("La simulation démarre…")
        return None
    bilan = charger_bilan(dossier) if verite else None
    return df, verite, bilan


# Chaque onglet se rafraîchit seul : l'onglet ouvert reste ouvert pendant le direct.
rafraichi = st.fragment(run_every=periode if direct else None)


@rafraichi
def vue_globale():
    d = donnees()
    if d is None:
        return
    df, verite, bilan = d
    st.subheader("%s · %s" % (choix, "journée terminée" if bilan else "en cours, %s" % df.iloc[-1]["heure"]))
    indicateurs(df, bilan)
    if voir_conversation:
        gauche, droite = st.columns([3, 1.3])
        with gauche:
            courbes(df, verite)
        with droite:
            st.markdown("#### Conversation")
            with st.container(height=740):
                conversation(df)
    else:
        courbes(df, verite)


@rafraichi
def a_venir():
    if donnees() is not None:
        st.info("À venir.")


(onglet_global, onglet_temperatures, onglet_clim, onglet_occupants, onglet_confort, onglet_evenements,
 onglet_llm, onglet_comparer) = st.tabs([
    "Vue globale", "🌡️ Températures", "⚡ Clim et énergie", "👥 Occupants", "😓 Confort", "⚠️ Événements",
    "Assistant (n8n · Postgres)", "Comparer"])
with onglet_global:
    vue_globale()
for onglet in (onglet_temperatures, onglet_clim, onglet_occupants, onglet_confort, onglet_evenements):
    with onglet:
        a_venir()
with onglet_llm:
    vue_postgres()
with onglet_comparer:
    vue_comparaison()
