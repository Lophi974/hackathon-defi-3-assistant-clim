"""Interface utilisateur COOL RUNNER : un seul écran, voir confort.py."""
import streamlit as st

from confort import vue_confort

st.set_page_config(page_title="COOL RUNNER · Confort", layout="centered")
vue_confort()
