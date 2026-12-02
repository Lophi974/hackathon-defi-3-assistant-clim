"""Tableau de bord de la pièce : courbes de la journée, bilan face à la référence, conversation.

Sources :
  - RESULTATS_DIR/<scenario>/direct.csv   écrit minute par minute pendant la simulation
  - RESULTATS_DIR/<scenario>/journee.csv  écrit à la fin, avec la vérité (t_reelle, presence_reelle…)
  - RESULTATS_DIR/<scenario>/bilan.json   écrit à la fin, avec la référence à 18 °C
"""
import json
import os
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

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


def temperature_actuelle(df, colonne):
    """Dernière température plausible (entre 0 et 50 °C) de la colonne, et son heure."""
    serie = pd.to_numeric(df[colonne], errors="coerce")
    serie = serie[(serie >= 0) & (serie <= 50)]
    if serie.empty:
        return None, None
    return serie.iloc[-1], df.loc[serie.index[-1], "heure"]


def indicateurs(df, bilan):
    derniere = df.iloc[-1]
    if bilan:
        ref = bilan.get("reference", {})
        budget = bilan["budget_confort"]
        valeur, heure = temperature_actuelle(df, "t_reelle")
        c = st.columns(5)
        c[0].metric("Température actuelle", fmt(valeur, " °C"),
                    help="Température de la pièce à %s." % heure if heure else None)
        c = c[1:]

        # Électricité : gain_kwh_pct = (référence - assistant) / référence, positif = économie
        gain = bilan.get("gain_kwh_pct") or 0
        delta, couleur = None, "off"
        if ref.get("kwh") is not None:
            ecart_kwh = round(bilan["kwh"] - ref["kwh"], 2)
            delta, couleur = ecart_reference(ecart_kwh, "%s kWh (%s %% %s)" % (
                fmt(abs(ecart_kwh), decimales=2), fmt(abs(gain), decimales=0), "d'économie" if gain > 0 else "de plus"))
        c[0].metric("Électricité consommée", fmt(bilan["kwh"], " kWh", 2), delta=delta, delta_color=couleur,
                    help="Clim réglée à 18 °C de 7 h à 19 h, sur la même journée : %s." % fmt(ref.get("kwh"), " kWh", 2))

        # Confort de la journée : budget de confort respecté ou non, sans le chiffre
        c[1].metric("Confort de la journée", "Tenu" if budget["respecte"] else "Insuffisant",
                    help="Le confort est tenu si chaque personne prévue a subi en moyenne moins de "
                         "7,5 minutes d'inconfort sur la journée.")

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
        valeur, heure = temperature_actuelle(df, "t_piece")
        c = st.columns(4)
        c[0].metric("Température actuelle", fmt(valeur, " °C"),
                    help="Dernière mesure de la pièce, à %s." % heure if heure else "Aucune mesure pour l'instant.")
        c[1].metric("Heure", derniere["heure"])
        c[2].metric("Clim", "réglée à %s" % fmt(derniere["consigne"], " °C") if derniere["marche"] else "arrêtée")
        c[3].metric("Électricité consommée", fmt(derniere["kwh_cumules"], " kWh", 2), help="Depuis minuit.")
        st.caption("Journée en cours : le bilan s'affichera à la fin de la journée.")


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
    legende(fig, "Quelqu'un dans la pièce", "rgba(128,128,128,0.35)")

    # Clim en marche : fine bande bleue en bas du graphique
    for debut, fin in periodes(df, df["marche"] == 1):
        fig.add_vrect(x0=debut, x1=fin, y0=0, y1=0.03, fillcolor="#1f77b4", opacity=0.7, line_width=0)
    legende(fig, "Clim en marche", "#1f77b4")

    # Température de la pièce : réelle à la fin du run, sonde pendant.
    # Le nombre de personnes s'affiche au survol, sans courbe en plus.
    principale = "t_reelle" if verite else "t_piece"
    nombre = pd.to_numeric(df["presence_reelle" if verite else "occupants_detectes"], errors="coerce")
    personnes = ["?" if pd.isna(n) else "pièce vide" if n == 0 else "%d personne%s" % (n, "s" if n > 1 else "")
                 for n in nombre]
    fig.add_trace(go.Scatter(x=df["t"], y=df[principale], name="Température de la pièce", customdata=personnes,
                             hovertemplate="%{y:.1f} °C · %{customdata}",
                             line=dict(color="#d62728", width=2)))
    # À la fin du run, la mesure du capteur reste visible en pointillé fin (elle peut se tromper)
    if verite:
        fig.add_trace(go.Scatter(x=df["t"], y=df["t_piece"], name="Mesure du capteur",
                                 line=dict(color="#1f77b4", width=1, dash="dot")))
    fig.add_trace(go.Scatter(x=df["t"], y=df["consigne"].where(df["marche"] == 1),
                             name="Température demandée à la clim",
                             line=dict(color="#ff7f0e", shape="hv", width=2)))

    etoiles_messages(fig, df, principale)

    fig.update_yaxes(title_text="°C", range=axe_plausible(df, ("t_piece", "t_reelle", "consigne")))

    fig.update_layout(height=560, hovermode="x unified", margin=dict(t=20, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.12))
    # Axe des heures forcé : sinon Plotly le devine à partir des entrées de légende vides et le croit numérique
    fig.update_xaxes(type="date", tickformat="%H:%M")
    st.plotly_chart(fig, width="stretch")


def graphique(fig, hauteur=460):
    """Mise en page commune des graphiques d'onglet : axe des heures, légende en bas."""
    fig.update_layout(height=hauteur, hovermode="x unified", margin=dict(t=20, b=20, l=10, r=10),
                      legend=dict(orientation="h", y=-0.15))
    fig.update_xaxes(type="date", tickformat="%H:%M")
    st.plotly_chart(fig, width="stretch")


def bande_confort(fig):
    fig.add_hrect(y0=PLAGE_CONFORT[0], y1=PLAGE_CONFORT[1], line_width=0,
                  fillcolor="seagreen", opacity=0.12, annotation_text="confort", annotation_position="top left")


def temperatures(df, verite):
    """Onglet Températures : la pièce et dehors."""
    piece = "t_reelle" if verite else "t_piece"
    c = st.columns(2)
    valeur, heure = temperature_actuelle(df, piece)
    c[0].metric("Dans la pièce", fmt(valeur, " °C"), help="À %s." % heure if heure else None)
    valeur, heure = temperature_actuelle(df, "t_ext")
    c[1].metric("Dehors", fmt(valeur, " °C"), help="À %s." % heure if heure else None)

    fig = go.Figure()
    bande_confort(fig)
    fig.add_trace(go.Scatter(x=df["t"], y=df[piece], name="Dans la pièce", line=dict(color="#d62728", width=2)))
    fig.add_trace(go.Scatter(x=df["t"], y=df["t_ext"], name="Dehors", line=dict(color="#7f7f7f", dash="dot")))
    fig.update_yaxes(title_text="°C", range=axe_plausible(df, [piece, "t_ext"]))
    graphique(fig, 520)


def energie(df, verite, bilan):
    """Onglet Énergie : la consommation qui monte au fil de la journée, face à la clim à 18 °C."""
    ref = (bilan or {}).get("reference", {})
    c = st.columns(2)
    c[0].metric("Électricité consommée", fmt(df["kwh_cumules"].iloc[-1], " kWh", 2),
                help="Depuis minuit." if not bilan else
                     "Sur la journée. Une clim réglée à 18 °C de 7 h à 19 h consomme %s." % fmt(ref.get("kwh"), " kWh", 2))
    c[1].metric("Temps de marche de la clim", duree((df["marche"] == 1).sum()))

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["t"], y=df["kwh_cumules"], name="Électricité consommée depuis minuit",
                             fill="tozeroy", line=dict(color="#1f77b4", width=2)))
    haut = df["kwh_cumules"].max()
    if ref.get("kwh") is not None:
        fig.add_hline(y=ref["kwh"], line=dict(color="#7f7f7f", dash="dash"),
                      annotation_text="clim classique réglée à 18 °C : %s" % fmt(ref["kwh"], " kWh", 2),
                      annotation_position="top left")
        haut = max(haut, ref["kwh"])
    fig.update_yaxes(title_text="kWh", range=[0, (haut or 1) * 1.15])
    graphique(fig, 520)


def occupants(df, verite):
    """Onglet Occupants : combien de personnes dans la pièce au fil de la journée."""
    colonne = "presence_reelle" if verite and "presence_reelle" in df else "occupants_detectes"
    personnes = pd.to_numeric(df[colonne], errors="coerce")
    c = st.columns(2)
    c[0].metric("Temps avec du monde", duree((personnes.fillna(0) > 0).sum()),
                help="Temps où au moins une personne était dans la pièce.")
    maximum = personnes.max()
    c[1].metric("Maximum de personnes", "–" if pd.isna(maximum) else "%d" % maximum,
                help="Nombre maximum de personnes en même temps.")

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=df["t"], y=personnes, name="Personnes dans la pièce",
                             line=dict(color="#2ca02c", shape="hv", width=2), fill="tozeroy"))
    fig.update_yaxes(title_text="personnes", rangemode="tozero", dtick=1 if (maximum or 0) <= 12 else None)
    graphique(fig)


def confort(df, verite, bilan):
    """Onglet Confort : trop chaud, trop froid, et qui se plaint."""
    messages = [m for v in df["messages"] for m in json_ou_vide(v)]

    if bilan:
        c = st.columns(4)
        c[0].metric("Trop chaud", duree(bilan["minutes_trop_chaud"]),
                    help="Temps où quelqu'un était là et où la pièce dépassait %d °C." % PLAGE_CONFORT[1])
        c[1].metric("Trop froid", duree(bilan["minutes_trop_froid"]),
                    help="Temps où quelqu'un était là et où la pièce était sous %d °C." % PLAGE_CONFORT[0])
        c[2].metric("Températures avec du monde", "%s → %s" % (fmt(bilan.get("t_min_en_presence")),
                                                               fmt(bilan.get("t_max_en_presence"), " °C")),
                    help="La plus basse et la plus haute température quand quelqu'un était là.")
        c[3].metric("Messages sans réponse",
                    "%d sur %d" % (bilan["messages_sans_reponse"], bilan["messages"]) if bilan["messages"] else "aucun message",
                    help="Messages auxquels l'assistant n'a jamais répondu.")
    else:
        c = st.columns(4)
        c[0].metric("Plaintes", sum(1 for m in messages if m.get("source") == "auto"), help="Depuis minuit.")
        c[1].metric("Messages", len(messages), help="Depuis minuit.")
        st.caption("Journée en cours : le détail du confort s'affichera à la fin de la journée.")

    # Graphique : minutes d'inconfort (colonne `inconfort`, fin de run)
    if verite and "inconfort" in df:
        fig = go.Figure()
        bande_confort(fig)
        for valeur, couleur in (("chaud", "#d62728"), ("froid", "#1f77b4")):
            for debut, fin in periodes(df, df["inconfort"] == valeur):
                fig.add_vrect(x0=debut, x1=fin, fillcolor=couleur, opacity=0.15, line_width=0, layer="below")
        fig.add_trace(go.Scatter(x=df["t"], y=df["t_reelle"], name="Température de la pièce",
                                 line=dict(color="#d62728", width=2)))
        etoiles_messages(fig, df, "t_reelle")
        if (df["inconfort"] == "chaud").any():
            legende(fig, "Trop chaud", "rgba(214,39,40,0.4)")
        if (df["inconfort"] == "froid").any():
            legende(fig, "Trop froid", "rgba(31,119,180,0.4)")
        fig.update_yaxes(title_text="°C", range=axe_plausible(df, ["t_reelle"]))
        graphique(fig)

    # Qui parle ? Messages par personne, dont plaintes (source « auto »), sans interpréter le texte
    st.markdown("#### Qui parle ?")
    if not messages:
        st.info("Aucun message pour l'instant.")
        return
    tableau = pd.DataFrame([{"Personne": m.get("occupant", "?"), "plainte": m.get("source") == "auto"} for m in messages])
    resume = tableau.groupby("Personne").agg(Messages=("plainte", "size"), **{"dont plaintes": ("plainte", "sum")})
    st.dataframe(resume.astype(int).sort_values("Messages", ascending=False), width="stretch")


# Noms lisibles des événements connus ; un nom inconnu (nouveau scénario) s'affiche tel quel.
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
    """Onglet Événements : ce qui s'est passé dans la journée, et les décisions de l'assistant."""
    st.markdown("#### Ce qui s'est passé")
    if not verite or "evenements" not in df:
        st.info("Les événements de la journée s'afficheront à la fin de la journée.")
    else:
        actifs = df["evenements"].map(lambda v: {str(e) for e in json_ou_vide(v)})
        noms = sorted({e for s in actifs for e in s}, key=lambda e: actifs.map(lambda s: e in s).idxmax())
        if not noms:
            st.info("Rien de particulier pendant cette journée.")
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

    # Journal des décisions : chaque fois que le journal du contrôleur change
    st.markdown("#### Décisions de l'assistant")
    journal = df["journal"].map(texte_journal) if "journal" in df else pd.Series("", index=df.index)
    change = (journal != "") & (journal != journal.shift())
    if not change.any():
        st.info("L'assistant n'a expliqué aucune décision pour l'instant.")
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
        with st.chat_message("user"):
            st.markdown("**%s** · %s · _%s_  \n%s" % (message["occupant"], heure, source, message["texte"]))
        with st.chat_message("assistant"):
            if reponse:
                st.markdown(reponse)
            else:
                st.markdown(":red[pas de réponse]")
            if isinstance(journal, str) and journal:
                st.caption(journal)


# ---------------------------------------------------------------- page

def donnees(choix):
    """Renvoie (df, verite, bilan) pour le scénario choisi, ou None si rien à afficher (message déjà affiché)."""
    if not choix:
        st.info("Aucune journée à afficher pour l'instant.")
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
    st.subheader("%s · %s" % (choix.replace("_", " ").capitalize(),
                              "journée terminée" if bilan else "en cours, %s" % df.iloc[-1]["heure"]))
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


def vue_energie(choix):
    d = donnees(choix)
    if d is not None:
        energie(*d)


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
        st.title("COOL RUNNER")
        disponibles = scenarios()
        choix = st.selectbox("Journée", disponibles,
                             format_func=lambda nom: nom.replace("_", " ").capitalize()) if disponibles else None
        voir_conversation = st.toggle("Afficher la conversation", value=True)

    # Chaque onglet se rafraîchit seul toutes les 2 s : l'onglet ouvert reste ouvert pendant le direct.
    rafraichi = st.fragment(run_every=2)

    (onglet_global, onglet_temperatures, onglet_energie, onglet_occupants, onglet_confort,
     onglet_evenements) = st.tabs([
        "Vue globale", "Températures", "Énergie", "Occupants", "Confort", "Événements"])
    with onglet_global:
        rafraichi(vue_globale)(choix, voir_conversation)
    with onglet_temperatures:
        rafraichi(vue_temperatures)(choix)
    with onglet_energie:
        rafraichi(vue_energie)(choix)
    with onglet_occupants:
        rafraichi(vue_occupants)(choix)
    with onglet_confort:
        rafraichi(vue_confort)(choix)
    with onglet_evenements:
        rafraichi(vue_evenements)(choix)
