"""Editor local de Ámbito: solo Recorte rápido y Media Kits, sin claves, base de datos ni el resto de la plataforma.

Lo arranca abrir_editor_local.bat (streamlit run editor_local.py --server.port 8501). Trabaja con los videos de esta
compu: analiza, arma los bloques (a mano o importando los cortes preparados en la web), y saca preview, XML o master.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
os.environ.setdefault("AMBITO_EDITOR_LOCAL", "1")
os.environ.setdefault("AMBITO_CARPETA_VIDEOS", "Videos")

import streamlit as st  # noqa: E402

st.set_page_config(page_title="Ámbito · Editor local", layout="wide")


@st.cache_resource(show_spinner=False)
def _estilos(version: float) -> str:
    return "<style>" + (AQUI / "estilos_ambito.css").read_text(encoding="utf-8") + "</style>"


css = AQUI / "estilos_ambito.css"
if css.exists():
    st.markdown(_estilos(css.stat().st_mtime), unsafe_allow_html=True)

from audiovisual import pagina  # noqa: E402

RECORTE = st.Page(pagina.recorte, title="Recorte rápido", url_path="recorte")


def _inicio() -> None:
    """La raíz lleva a /recorte: así funciona tanto el link «Abrir en mi compu (Local)» como 127.0.0.1:8501 a secas
    (la página por defecto de Streamlit no responde en su propia ruta y mostraba «Page not found»)."""
    st.switch_page(RECORTE)


nav = st.navigation([st.Page(_inicio, title="Inicio", url_path="inicio", default=True, visibility="hidden"), RECORTE,
                     st.Page(pagina.media_kits, title="Media Kits", url_path="media-kits")], position="top")
nav.run()
