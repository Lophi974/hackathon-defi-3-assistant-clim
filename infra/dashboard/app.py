"""Point d'entrée du dashboard COOL RUNNER : un menu, un écran par fichier.

  - tableau_de_bord.py : l'écran du gestionnaire (courbes, bilan, conversation)
"""
import streamlit as st

from tableau_de_bord import vue_tableau_de_bord

st.set_page_config(page_title="COOL RUNNER", page_icon="❄️", layout="wide")

page = st.navigation([
    st.Page(vue_tableau_de_bord, title="Tableau de bord", icon="📊", default=True),
])
page.run()
