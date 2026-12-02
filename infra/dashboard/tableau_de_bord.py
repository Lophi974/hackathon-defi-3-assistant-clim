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


def duree(minutes):
    """480 -> « 8 h 00 », 45 -> « 45 min »."""
    minutes = int(round(abs(minutes)))
    return "%d min" % minutes if minutes < 60 else "%d h %02d" % divmod(minutes, 60)


def ecart_reference(ecart, texte):
    """Écart face à la clim à 18 °C, pour le delta d'un st.metric : (texte, couleur).

    Le signe en tête du texte donne la flèche ; moins = mieux ici, d'où la couleur « inverse ».
    """
    if ecart == 0:
        return "autant que la clim à 18 °C", "off"
    return ("-" if ecart < 0 else "+") + texte + " face à la clim à 18 °C", "inverse"


def indicateurs(df, bilan):
    derniere = df.iloc[-1]
    if bilan:
        ref = bilan.get("reference", {})
        budget = bilan["budget_confort"]
        c = st.columns(4)

        # Électricité : gain_kwh_pct = (référence - assistant) / référence, positif = économie
        gain = bilan.get("gain_kwh_pct") or 0
        delta, couleur = None, "off"
        if ref.get("kwh") is not None:
            ecart_kwh = round(bilan["kwh"] - ref["kwh"], 2)
            delta, couleur = ecart_reference(ecart_kwh, "%s kWh (%s %% %s)" % (
                fmt(abs(ecart_kwh), decimales=2), fmt(abs(gain), decimales=0), "d'économie" if gain > 0 else "de plus"))
        c[0].metric("Électricité consommée", fmt(bilan["kwh"], " kWh", 2), delta=delta, delta_color=couleur,
                    help="Clim réglée à 18 °C de 7 h à 19 h, sur la même journée : %s." % fmt(ref.get("kwh"), " kWh", 2))

        # Budget de confort : minutes-personne d'inconfort face à la limite du jury
        limite = budget["limite_minutes_personne"]
        if budget["respecte"]:
            delta, couleur = "respecté", "normal"
        elif limite and bilan["minutes_personne_inconfort"] >= 2 * limite:
            delta, couleur = "dépassé, %d fois la limite" % (bilan["minutes_personne_inconfort"] // limite), "inverse"
        else:
            delta, couleur = "dépassé de %d min" % (bilan["minutes_personne_inconfort"] - limite), "inverse"
        c[1].metric("Budget de confort", "%d / %d min" % (bilan["minutes_personne_inconfort"], limite),
                    delta=delta, delta_color=couleur,
                    help="Chaque minute d'inconfort compte une fois par personne présente : "
                         "10 min trop chaudes avec 3 personnes = 30. Le jury tolère %d au plus." % limite)

        # Temps hors confort : minutes où quelqu'un est là et la pièce hors de 23-26 °C
        delta, couleur = None, "off"
        if ref.get("minutes_inconfort") is not None:
            ecart_min = bilan["minutes_inconfort"] - ref["minutes_inconfort"]
            delta, couleur = ecart_reference(ecart_min, duree(ecart_min))
        c[2].metric("Temps hors confort", duree(bilan["minutes_inconfort"]), delta=delta, delta_color=couleur,
                    help="Temps où quelqu'un était présent et où la pièce était hors de %d-%d °C : "
                         "%s trop chaud, %s trop froid." % (PLAGE_CONFORT[0], PLAGE_CONFORT[1],
                                                            duree(bilan["minutes_trop_chaud"]),
                                                            duree(bilan["minutes_trop_froid"])))

        # Plaintes ignorées
        c[3].metric("Plaintes ignorées",
                    "%d sur %d" % (bilan["plaintes_sans_effet"], bilan["plaintes"]) if bilan["plaintes"] else "aucune plainte",
                    help="Plaintes restées sans réponse de l'assistant et sans action dans le bon sens sous 15 minutes.")
    else:
        c = st.columns(4)
        c[0].metric("Heure simulée", derniere["heure"])
        c[1].metric("Pièce (sonde)", fmt(derniere["t_piece"], " °C"))
        c[2].metric("Clim", fmt(derniere["consigne"], " °C") if derniere["marche"] else "arrêtée")
        c[3].metric("kWh depuis minuit", fmt(derniere["kwh_cumules"], decimales=2))
        st.caption("Simulation en cours : le bilan face à la référence s'affichera à la fin du run.")


def periodes(df, masque):
    """Les intervalles (début, fin) de temps où le masque est vrai, fin incluse (+1 minute)."""
    bloc = (masque != masque.shift()).cumsum()
    fins = df["t"] + pd.to_timedelta(1, unit="m")
    return [(df.loc[g.index[0], "t"], fins.loc[g.index[-1]]) for _, g in masque[masque].groupby(bloc[masque])]


def legende(fig, nom, couleur):
    """Entrée de légende pour une zone de fond (les zones elles-mêmes n'apparaissent pas dans la légende)."""
    fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=nom,
                             marker=dict(symbol="square", size=12, color=couleur)))


def axe_plausible(df, colonnes):
    """Axe vertical calé sur les valeurs entre 0 et 50 °C : une sonde à -40 °C ne doit pas écraser la courbe."""
    valeurs = pd.concat([pd.to_numeric(df[c], errors="coerce") for c in colonnes if c in df])
    valeurs = valeurs[(valeurs >= 0) & (valeurs <= 50)]
    bas = min(PLAGE_CONFORT[0], valeurs.min() if len(valeurs) else PLAGE_CONFORT[0]) - 1
    haut = max(PLAGE_CONFORT[1], valeurs.max() if len(valeurs) else PLAGE_CONFORT[1]) + 1
    return [bas, haut]


def etoiles_messages(fig, df, colonne):
    """Les messages, en étoiles sur la courbe `colonne` (dernière valeur connue si la sonde est muette)."""
    avec_message = df[df["messages"].fillna("").astype(str).str.len() > 2]
    if len(avec_message):
        y = df[colonne].ffill().loc[avec_message.index]
        fig.add_trace(go.Scatter(
            x=avec_message["t"], y=y, mode="markers", name="Message",
            marker=dict(symbol="star", size=10, color="gold", line=dict(color="black", width=1)),
            hovertext=[" / ".join("%s : %s" % (m["occupant"], m["texte"]) for m in json_ou_vide(v))
                       for v in avec_message["messages"]],
            hoverinfo="text+x"))


def courbes(df, verite):
    """Vue globale : une seule courbe. Température, consigne, confort, présence en fond, clim en bas."""
    fig = go.Figure()
    fig.add_hrect(y0=PLAGE_CONFORT[0], y1=PLAGE_CONFORT[1], line_width=0,
                  fillcolor="seagreen", opacity=0.12, annotation_text="confort", annotation_position="top left")

    # Présence en fond gris : réelle à la fin du run, détectée pendant
    presence = pd.to_numeric(df["presence_reelle" if verite else "occupants_detectes"], errors="coerce").fillna(0) > 0
    for debut, fin in periodes(df, presence):
        fig.add_vrect(x0=debut, x1=fin, fillcolor="gray", opacity=0.10, line_width=0, layer="below")
    legende(fig, "Présence (réelle)" if verite else "Présence (détectée)", "rgba(128,128,128,0.35)")

    # Clim en marche : fine bande bleue en bas du graphique
    for debut, fin in periodes(df, df["marche"] == 1):
        fig.add_vrect(x0=debut, x1=fin, y0=0, y1=0.03, fillcolor="#1f77b4", opacity=0.7, line_width=0)
    legende(fig, "Clim en marche", "#1f77b4")

    # Température : réelle + sonde en pointillé à la fin, sonde seule pendant le run
    if verite:
        principale = "t_reelle"
        fig.add_trace(go.Scatter(x=df["t"], y=df["t_reelle"], name="Température réelle",
                                 line=dict(color="#d62728", width=2)))
        fig.add_trace(go.Scatter(x=df["t"], y=df["t_piece"], name="Sonde pièce",
                                 line=dict(color="#1f77b4", width=1, dash="dot")))
    else:
        principale = "t_piece"
        fig.add_trace(go.Scatter(x=df["t"], y=df["t_piece"], name="Sonde pièce",
                                 line=dict(color="#1f77b4", width=2)))
    fig.add_trace(go.Scatter(x=df["t"], y=df["consigne"].where(df["marche"] == 1), name="Consigne (clim en marche)",
                             line=dict(color="#ff7f0e", shape="hv", width=2)))

    etoiles_messages(fig, df, principale)

    fig.update_yaxes(title_text="°C", range=axe_plausible(df, ("t_piece", "t_reelle", "consigne")))

    fig.update_layout(height=560, hovermode="x unified", margin=dict(t=20, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.12))
    # Axe des heures forcé : sinon Plotly le devine à partir des entrées de légende vides et le croit numérique
    fig.update_xaxes(type="date", tickformat="%H:%M")
    st.plotly_chart(fig, width="stretch")


def temperatures(df, verite):
    """Onglet Températures : toutes les sondes, sans filtre, et les pannes de la sonde pièce."""
    sonde = pd.to_numeric(df["t_piece"], errors="coerce")
    absente = sonde.isna()
    aberrante = sonde.notna() & ((sonde < 0) | (sonde > 50))
    c = st.columns(2)
    c[0].metric("Sonde pièce absente", "%d min" % absente.sum())
    c[1].metric("Sonde pièce aberrante", "%d min" % aberrante.sum(), help="valeur hors de 0 à 50 °C")

    fig = go.Figure()
    fig.add_hrect(y0=PLAGE_CONFORT[0], y1=PLAGE_CONFORT[1], line_width=0,
                  fillcolor="seagreen", opacity=0.12, annotation_text="confort", annotation_position="top left")
    panne = absente | aberrante
    for debut, fin in periodes(df, panne):
        fig.add_vrect(x0=debut, x1=fin, fillcolor="red", opacity=0.15, line_width=0, layer="below")

    series = [
        ("t_ext", "Extérieur", dict(color="#b0b0b0", dash="dot")),
        ("t_piece", "Sonde pièce", dict(color="#1f77b4")),
        ("t_reprise", "Sonde reprise", dict(color="#9467bd", width=1)),
    ]
    if verite:
        series += [
            ("t_reelle", "Réelle", dict(color="#d62728", width=2)),
            ("t_masse", "Murs", dict(color="#8c564b", dash="dash")),
        ]
    for colonne, nom, ligne in series:
        if colonne in df:
            fig.add_trace(go.Scatter(x=df["t"], y=df[colonne], name=nom, line=ligne))
    if panne.any():
        legende(fig, "Panne sonde pièce", "rgba(255,0,0,0.4)")

    fig.update_layout(height=560, hovermode="x unified", margin=dict(t=20, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.12))
    fig.update_xaxes(type="date", tickformat="%H:%M")
    fig.update_yaxes(title_text="°C", range=axe_plausible(df, [c for c, _, _ in series]))
    st.plotly_chart(fig, width="stretch")


def clim_energie(df, verite, bilan):
    """Onglet Clim et énergie : comment la consommation se construit au fil de la journée."""
    marche = df["marche"] == 1
    bloque = df["compresseur_bloque"] == 1
    ref = (bilan or {}).get("reference", {})

    c = st.columns(4)
    c[0].metric("Temps de marche de la clim", duree(marche.sum()),
                help="Temps où la clim était réellement en marche (colonne `marche`).")
    if bilan:
        delta, couleur = None, "off"
        if ref.get("demarrages_compresseur") is not None:
            ecart = bilan["demarrages_compresseur"] - ref["demarrages_compresseur"]
            delta, couleur = ecart_reference(ecart, "%d démarrages" % abs(ecart))
        c[1].metric("Démarrages du compresseur", bilan["demarrages_compresseur"], delta=delta, delta_color=couleur,
                    help="Nombre de mises en marche. Trop de démarrages usent le matériel : "
                         "signe d'une régulation qui fait du yo-yo.")
        c[2].metric("Changements de consigne", bilan["changements_de_consigne"],
                    help="Nombre de fois où la consigne appliquée a changé. "
                         "Une vraie clim n'aime pas recevoir un ordre par minute.")
    else:
        c[1].metric("Démarrages du compresseur", "–", help="Disponible à la fin du run, dans le bilan.")
        c[2].metric("Changements de consigne", "–", help="Disponible à la fin du run, dans le bilan.")
    c[3].metric("Compresseur bloqué", duree(bloque.sum()),
                help="Temps où la clim voulait redémarrer mais attendait la fin de ses 3 minutes de protection. "
                     "Souvent bloqué = le contrôleur coupe et relance trop vite.")

    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, vertical_spacing=0.07, row_heights=[0.36, 0.36, 0.28],
                        subplot_titles=("Consommation cumulée depuis minuit (kWh)", "Puissance (W)",
                                        "Consigne demandée et appliquée (°C)"))

    # 1. Consommation cumulée : c'est elle qui donne le total du bilan
    fig.add_trace(go.Scatter(x=df["t"], y=df["kwh_cumules"], name="Consommation cumulée",
                             fill="tozeroy", line=dict(color="#1f77b4", width=2)), row=1, col=1)
    haut = df["kwh_cumules"].max()
    if ref.get("kwh") is not None:
        fig.add_hline(y=ref["kwh"], row=1, col=1, line=dict(color="#7f7f7f", dash="dash"),
                      annotation_text="total de la clim à 18 °C : %s" % fmt(ref["kwh"], " kWh", 2),
                      annotation_position="top left")
        haut = max(haut, ref["kwh"])
    fig.update_yaxes(title_text="kWh", range=[0, (haut or 1) * 1.15], row=1, col=1)

    # 2. Puissance électrique (ce qu'on paie) et froid produit (vérité, fin de run)
    fig.add_trace(go.Scatter(x=df["t"], y=df["puissance_w"], name="Puissance électrique",
                             fill="tozeroy", line=dict(color="#17becf", width=1)), row=2, col=1)
    if verite and "puissance_froid_w" in df:
        fig.add_trace(go.Scatter(x=df["t"], y=df["puissance_froid_w"], name="Froid produit",
                                 line=dict(color="#9467bd", width=1)), row=2, col=1)
    if bloque.any():
        fig.add_trace(go.Scatter(x=df.loc[bloque, "t"], y=[0] * int(bloque.sum()), mode="markers",
                                 name="Compresseur bloqué", marker=dict(color="red", symbol="x", size=7)),
                      row=2, col=1)
    fig.update_yaxes(title_text="W", row=2, col=1)

    # 3. Consigne demandée par le contrôleur et consigne appliquée par la clim
    fig.add_trace(go.Scatter(x=df["t"], y=df["consigne_demandee"], name="Consigne demandée",
                             line=dict(color="#ff7f0e", shape="hv", width=1, dash="dot")), row=3, col=1)
    fig.add_trace(go.Scatter(x=df["t"], y=df["consigne"].where(marche), name="Consigne appliquée (clim en marche)",
                             line=dict(color="#ff7f0e", shape="hv", width=2)), row=3, col=1)
    fig.update_yaxes(title_text="°C", row=3, col=1)

    fig.update_layout(height=820, hovermode="x unified", margin=dict(t=40, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.06))
    fig.update_xaxes(type="date", tickformat="%H:%M")
    st.plotly_chart(fig, width="stretch")


def occupants(df, verite):
    """Onglet Occupants : personnes détectées et réellement présentes, erreurs du détecteur."""
    detectes = pd.to_numeric(df["occupants_detectes"], errors="coerce")
    reels = pd.to_numeric(df["presence_reelle"], errors="coerce") if verite and "presence_reelle" in df else None
    reference = reels if reels is not None else detectes
    erreur = (detectes != reels) & reels.notna() if reels is not None else None

    c = st.columns(3)
    c[0].metric("Présence dans la pièce", duree((reference.fillna(0) > 0).sum()),
                help="Temps où au moins une personne était là : présence %s." % (
                    "réelle" if reels is not None else "détectée (la présence réelle arrive à la fin du run)"))
    maximum = reference.max()
    c[1].metric("Maximum de personnes", "–" if pd.isna(maximum) else "%d" % maximum,
                help="Nombre maximum de personnes en même temps.")
    if erreur is not None:
        c[2].metric("Détecteur en erreur", duree(erreur.sum()),
                    help="Temps où le nombre de personnes détectées diffère du nombre réellement présent.")
    else:
        c[2].metric("Détecteur en erreur", "–", help="Disponible à la fin du run, avec la présence réelle.")

    fig = go.Figure()
    if erreur is not None:
        for debut, fin in periodes(df, erreur):
            fig.add_vrect(x0=debut, x1=fin, fillcolor="red", opacity=0.15, line_width=0, layer="below")
    fig.add_trace(go.Scatter(x=df["t"], y=detectes, name="Détectées",
                             line=dict(color="#2ca02c", shape="hv", width=2)))
    if reels is not None:
        fig.add_trace(go.Scatter(x=df["t"], y=reels, name="Réellement présentes",
                                 line=dict(color="#8c564b", shape="hv", width=2, dash="dot")))
    if erreur is not None and erreur.any():
        legende(fig, "Détecteur en erreur", "rgba(255,0,0,0.4)")
    fig.update_layout(height=460, hovermode="x unified", margin=dict(t=20, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.15))
    fig.update_xaxes(type="date", tickformat="%H:%M")
    fig.update_yaxes(title_text="personnes", rangemode="tozero", dtick=1 if (maximum or 0) <= 12 else None)
    st.plotly_chart(fig, width="stretch")


SOURCES = {"auto": "Plaintes automatiques", "script": "Phrases du scénario", "direct": "Phrases en direct"}


def confort(df, verite, bilan):
    """Onglet Confort : chaud, froid, gravité, limites client, et qui parle."""
    messages = [m for v in df["messages"] for m in json_ou_vide(v)]

    if bilan:
        ref = bilan.get("reference", {})
        c = st.columns(4)
        c[0].metric("Trop chaud", duree(bilan["minutes_trop_chaud"]),
                    help="Temps où quelqu'un était présent et où la pièce dépassait %d °C (température réelle)."
                         % PLAGE_CONFORT[1])
        c[1].metric("Trop froid", duree(bilan["minutes_trop_froid"]),
                    help="Temps où quelqu'un était présent et où la pièce était sous %d °C (température réelle)."
                         % PLAGE_CONFORT[0])
        delta, couleur = None, "off"
        if ref.get("degres_heures") is not None:
            ecart = round(bilan["degres_heures"] - ref["degres_heures"], 2)
            delta, couleur = ecart_reference(ecart, fmt(abs(ecart), " °C·h"))
        c[2].metric("Gravité de l'inconfort", fmt(bilan["degres_heures"], " °C·h"), delta=delta, delta_color=couleur,
                    help="Somme des écarts hors de %d-%d °C (degrés-heures). Distingue 26,2 °C (léger) "
                         "de 31 °C (étouffant)." % PLAGE_CONFORT)
        delta, couleur = None, "off"
        if ref.get("minutes_hors_limites_client") is not None:
            ecart = bilan["minutes_hors_limites_client"] - ref["minutes_hors_limites_client"]
            delta, couleur = ecart_reference(ecart, duree(ecart))
        c[3].metric("Consigne hors limites client", duree(bilan["minutes_hors_limites_client"]),
                    delta=delta, delta_color=couleur,
                    help="Temps où la consigne appliquée est sortie des limites d'Alvéoles. "
                         "L'assistant a-t-il vraiment refusé « mets 10 °C » ?")
        c = st.columns(4)
        c[0].metric("Températures en présence", "%s → %s" % (fmt(bilan.get("t_min_en_presence")),
                                                             fmt(bilan.get("t_max_en_presence"), " °C")),
                    help="La plus basse et la plus haute température réelle quand quelqu'un était là.")
        c[1].metric("Messages sans réponse",
                    "%d sur %d" % (bilan["messages_sans_reponse"], bilan["messages"]) if bilan["messages"] else "aucun message",
                    help="Messages auxquels l'assistant n'a jamais répondu.")
    else:
        c = st.columns(4)
        c[0].metric("Plaintes", sum(1 for m in messages if m.get("source") == "auto"),
                    help="Plaintes automatiques des occupants depuis minuit.")
        c[1].metric("Messages", len(messages), help="Tous les messages reçus depuis minuit.")
        st.caption("Simulation en cours : le détail du confort s'affichera à la fin du run.")

    # Graphique : température réelle et minutes d'inconfort (colonne `inconfort`, fin de run)
    if verite and "inconfort" in df:
        fig = go.Figure()
        fig.add_hrect(y0=PLAGE_CONFORT[0], y1=PLAGE_CONFORT[1], line_width=0,
                      fillcolor="seagreen", opacity=0.12, annotation_text="confort", annotation_position="top left")
        for valeur, couleur in (("chaud", "#d62728"), ("froid", "#1f77b4")):
            for debut, fin in periodes(df, df["inconfort"] == valeur):
                fig.add_vrect(x0=debut, x1=fin, fillcolor=couleur, opacity=0.15, line_width=0, layer="below")
        fig.add_trace(go.Scatter(x=df["t"], y=df["t_reelle"], name="Température réelle",
                                 line=dict(color="#d62728", width=2)))
        etoiles_messages(fig, df, "t_reelle")
        if (df["inconfort"] == "chaud").any():
            legende(fig, "Trop chaud", "rgba(214,39,40,0.4)")
        if (df["inconfort"] == "froid").any():
            legende(fig, "Trop froid", "rgba(31,119,180,0.4)")
        fig.update_layout(height=460, hovermode="x unified", margin=dict(t=20, b=20, l=10, r=10),
                          legend=dict(orientation="h", y=-0.15))
        fig.update_xaxes(type="date", tickformat="%H:%M")
        fig.update_yaxes(title_text="°C", range=axe_plausible(df, ["t_reelle"]))
        st.plotly_chart(fig, width="stretch")

    # Qui parle ? Un compte par personne et par source, sans interpréter le texte
    st.markdown("#### Qui parle ?")
    if not messages:
        st.info("Aucun message pour l'instant.")
        return
    tableau = pd.DataFrame([{"Personne": m.get("occupant", "?"), "source": m.get("source")} for m in messages])
    resume = tableau.groupby("Personne").size().rename("Messages").to_frame()
    for source, titre in SOURCES.items():
        resume[titre] = tableau[tableau["source"] == source].groupby("Personne").size()
    resume = resume.fillna(0).astype(int).sort_values("Messages", ascending=False)
    st.dataframe(resume, width="stretch")


# Noms lisibles des événements connus ; un nom inconnu (scénario du jury) s'affiche tel quel.
# « presence » et « absence » restent bruts tant que leur sens n'est pas confirmé.
NOMS_EVENEMENTS = {
    "panne_sonde:figee": "Sonde figée",
    "panne_sonde:pic": "Pic aberrant de la sonde",
    "panne_sonde:derive": "Sonde qui dérive",
    "panne_sonde:absente": "Sonde muette",
    "panne_sonde:soleil": "Sonde au soleil",
    "pir_aveugle": "Détecteur de présence aveugle",
    "fenetre_ouverte": "Fenêtre ouverte",
    "visiteurs": "Visiteurs",
}


def texte_journal(valeur):
    """Le journal du contrôleur en texte : il peut être du texte ou un objet JSON."""
    if not isinstance(valeur, str) or not valeur.strip():
        return ""
    try:
        objet = json.loads(valeur)
    except ValueError:
        return valeur.strip()
    if isinstance(objet, dict):
        return " · ".join("%s : %s" % (cle, val) for cle, val in objet.items())
    return str(objet)


def evenements(df, verite, bilan):
    """Onglet Événements : événements du scénario, santé du contrôleur, journal des décisions."""
    # 1. Événements du scénario (colonne `evenements`, fin de run)
    st.markdown("#### Événements du scénario")
    if not verite or "evenements" not in df:
        st.info("Les événements du scénario s'afficheront à la fin du run.")
    else:
        actifs = df["evenements"].map(lambda v: {str(e) for e in json_ou_vide(v)})
        noms = sorted({e for s in actifs for e in s}, key=lambda e: actifs.map(lambda s: e in s).idxmax())
        if not noms:
            st.info("Aucun événement dans ce scénario.")
        else:
            fig, lignes = go.Figure(), []
            for nom in noms:
                libelle = NOMS_EVENEMENTS.get(nom, nom)
                x, y = [], []
                for debut, fin in periodes(df, actifs.map(lambda s: nom in s)):
                    x += [debut, fin, None]
                    y += [libelle, libelle, None]
                    lignes.append({"Événement": libelle, "Début": debut.strftime("%H:%M"), "Fin": fin.strftime("%H:%M"),
                                   "Durée": duree((fin - debut).total_seconds() / 60)})
                fig.add_trace(go.Scatter(x=x, y=y, mode="lines", name=libelle, line=dict(width=14), showlegend=False))
            fig.update_layout(height=120 + 40 * len(noms), margin=dict(t=10, b=20, l=10, r=10))
            fig.update_xaxes(type="date", tickformat="%H:%M", range=[df["t"].min(), df["t"].max()])
            fig.update_yaxes(autorange="reversed")
            st.plotly_chart(fig, width="stretch")
            st.dataframe(pd.DataFrame(lignes), width="stretch", hide_index=True)

    # 2. Santé du contrôleur
    st.markdown("#### Santé du contrôleur")
    erreurs = df[df["erreur"].fillna("").astype(str).str.strip() != ""]
    reponse = pd.to_numeric(df["temps_reponse_ms"], errors="coerce")
    c = st.columns(4)
    if bilan:
        c[0].metric("Erreurs du contrôleur", bilan["erreurs_controleur"],
                    help="Réponses invalides du contrôleur sur la journée. Doit rester à 0.")
        c[1].metric("Délais dépassés", bilan.get("delais_depasses", "–"),
                    help="Minutes où le contrôleur a répondu trop tard. Doit rester à 0.")
    else:
        c[0].metric("Erreurs du contrôleur", len(erreurs), help="Minutes avec une erreur depuis minuit.")
        c[1].metric("Délais dépassés", "–", help="Disponible à la fin du run, dans le bilan.")
    c[2].metric("Temps de réponse médian", "–" if reponse.isna().all() else "%d ms" % reponse.median(),
                help="Temps mis par le contrôleur pour répondre, minute par minute.")
    c[3].metric("Temps de réponse maximum", "–" if reponse.isna().all() else "%d ms" % reponse.max(),
                help="Le plus long temps de réponse : un appel à l'IA locale peut le faire grimper.")
    if len(erreurs):
        st.dataframe(erreurs[["heure", "erreur"]].rename(columns={"heure": "Heure", "erreur": "Erreur"}),
                     width="stretch", hide_index=True)

    # 3. Journal des décisions : chaque fois que le journal du contrôleur change
    st.markdown("#### Journal des décisions")
    journal = df["journal"].map(texte_journal) if "journal" in df else pd.Series("", index=df.index)
    change = (journal != "") & (journal != journal.shift())
    if not change.any():
        st.info("Le contrôleur n'a rien écrit dans son journal.")
    else:
        st.dataframe(pd.DataFrame({"Heure": df.loc[change, "heure"], "Décision": journal[change]}).iloc[::-1],
                     width="stretch", hide_index=True)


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

def donnees(choix):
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


def vue_globale(choix, voir_conversation):
    d = donnees(choix)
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
            with st.container(height=560):
                conversation(df)
    else:
        courbes(df, verite)


def vue_temperatures(choix):
    d = donnees(choix)
    if d is not None:
        temperatures(d[0], d[1])


def vue_clim(choix):
    d = donnees(choix)
    if d is not None:
        clim_energie(*d)


def vue_occupants(choix):
    d = donnees(choix)
    if d is not None:
        occupants(d[0], d[1])


def vue_confort(choix):
    d = donnees(choix)
    if d is not None:
        confort(*d)


def vue_evenements(choix):
    d = donnees(choix)
    if d is not None:
        evenements(*d)


def vue_tableau_de_bord():
    """L'écran du gestionnaire : barre latérale, puis un onglet par thème."""
    with st.sidebar:
        st.title("❄️ COOL RUNNER")
        disponibles = scenarios()
        choix = st.selectbox("Scénario", disponibles) if disponibles else None
        direct = st.toggle("Rafraîchir en direct", value=True)
        periode = st.slider("Toutes les (s)", 1, 10, 2, disabled=not direct)
        voir_conversation = st.toggle("Afficher la conversation", value=True)
        st.caption("Résultats lus dans `%s`" % RESULTATS)

    # Chaque onglet se rafraîchit seul : l'onglet ouvert reste ouvert pendant le direct.
    rafraichi = st.fragment(run_every=periode if direct else None)

    (onglet_global, onglet_temperatures, onglet_clim, onglet_occupants, onglet_confort, onglet_evenements,
     onglet_llm, onglet_comparer) = st.tabs([
        "Vue globale", "🌡️ Températures", "⚡ Clim et énergie", "👥 Occupants", "😓 Confort", "⚠️ Événements",
        "Assistant (n8n · Postgres)", "Comparer"])
    with onglet_global:
        rafraichi(vue_globale)(choix, voir_conversation)
    with onglet_temperatures:
        rafraichi(vue_temperatures)(choix)
    with onglet_clim:
        rafraichi(vue_clim)(choix)
    with onglet_occupants:
        rafraichi(vue_occupants)(choix)
    with onglet_confort:
        rafraichi(vue_confort)(choix)
    with onglet_evenements:
        rafraichi(vue_evenements)(choix)
    with onglet_llm:
        vue_postgres()
    with onglet_comparer:
        vue_comparaison()
