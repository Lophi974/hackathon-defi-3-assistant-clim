"""Écran « Confort » : température moyenne, boutons chaud / froid et chat.

Comportement fictif en attendant le chatbot n8n : seule `repondre_fictif` est à remplacer.
"""
import streamlit as st

TEMPERATURE_FICTIVE = "24,5 °C"  # shortcut: valeur codée en dur, à remplacer par la température réelle de la pièce
REPONSES = {
    "chaud": "Compris, je fais baisser la température.",
    "froid": "Compris, je fais monter la température.",
}
STYLE = """<style>
header[data-testid="stHeader"], footer {display: none;}
.block-container {padding-top: 2rem; max-width: 760px;}

.st-key-btn_chaud button, .st-key-btn_chaud button p,
.st-key-btn_froid button, .st-key-btn_froid button p {color: white;}
.st-key-btn_chaud button, .st-key-btn_froid button {
    height: 7rem; font-size: 1.4rem; font-weight: 600; letter-spacing: .02em;
    border: 0; border-radius: 1rem; box-shadow: 0 4px 12px rgba(0, 0, 0, .15);
    transition: transform .15s ease, box-shadow .15s ease;
}
.st-key-btn_chaud button {background: linear-gradient(135deg, #f97316, #e5484d);}
.st-key-btn_froid button {background: linear-gradient(135deg, #38bdf8, #3b82f6);}
.st-key-btn_chaud button:hover, .st-key-btn_froid button:hover {
    transform: translateY(-3px); box-shadow: 0 8px 20px rgba(0, 0, 0, .22); border: 0;
}
.st-key-btn_chaud button:active, .st-key-btn_froid button:active {transform: scale(.97);}

.st-key-moyenne {
    height: 7rem; justify-content: center; align-items: center; text-align: center;
    border-radius: 1rem; background: rgba(128, 128, 128, .08); border: 1px solid rgba(128, 128, 128, .2);
}
[data-testid="stMetric"] {align-items: center;}
[data-testid="stMetricLabel"] {justify-content: center;}

/* column-reverse : le défilement démarre en bas, le dernier message reste visible */
.st-key-conversation {
    height: min(50vh, 26rem); overflow-y: auto; flex-direction: column-reverse; padding: .75rem;
    border-radius: 1rem; border: 1px solid rgba(128, 128, 128, .25);
}
[data-testid="stChatMessage"] {border-radius: .9rem; animation: apparition .3s ease;}
@keyframes apparition {from {opacity: 0; transform: translateY(8px);} to {opacity: 1; transform: none;}}
</style>"""


def repondre_fictif(bouton=None):
    """Réponse bidon. C'est ici qu'on branchera n8n."""
    return REPONSES.get(bouton, "Message reçu, je m'en occupe.")


def vue_confort():
    st.markdown(STYLE, unsafe_allow_html=True)
    historique = st.session_state.setdefault("confort_historique", [])

    def dire(texte, bouton=None):
        historique.append(("user", texte))
        historique.append(("assistant", repondre_fictif(bouton)))

    st.title("Confort")
    st.caption("Dites-nous comment vous vous sentez, ou écrivez-nous.")

    moyenne, chaud, froid = st.columns(3)
    with moyenne, st.container(key="moyenne"):
        st.metric("Température moyenne", TEMPERATURE_FICTIVE)
    if chaud.button("Chaud", key="btn_chaud", width="stretch"):
        dire("J'ai chaud", "chaud")
    if froid.button("Froid", key="btn_froid", width="stretch"):
        dire("J'ai froid", "froid")

    zone = st.container(key="conversation")
    if texte := st.chat_input("Entrez votre message"):
        dire(texte)
    with zone:
        if not historique:
            st.caption("Aucun message pour l'instant.")
        for role, texte in reversed(historique):  # inversé : voir column-reverse dans STYLE
            with st.chat_message(role):
                st.markdown(texte)
