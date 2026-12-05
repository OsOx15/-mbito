"""
Pestaña Planilla: la pauta de piezas del equipo (diseño, edición y publicación).

Es la página de pauta que estaba en Netlify, con la interfaz de la app y el cambio claro/oscuro.
Funciona entera en el navegador: los cambios se guardan en ese navegador (piloto).
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

WEB = Path(__file__).resolve().parent / "web"


TEMA = ("<script>(function(){var r=document.documentElement,K='ambito-tema';"
        "function f(){try{r.dataset.modo=localStorage.getItem(K)==='dark'?'dark':'light'}catch(e){}}"
        "f();addEventListener('storage',function(e){if(e.key===K)f()})})()</script>")  # sigue el botón claro/oscuro de la app


@st.cache_resource(show_spinner=False)
def _html(version: float) -> str:  # version = fecha de los archivos: si cambian, se relee
    texto = (WEB / "planilla.html").read_text(encoding="utf-8")
    estilo = (WEB / "estilo_planilla.css").read_text(encoding="utf-8")
    return texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}</head>", 1)


def mostrar() -> None:
    # la planilla toma el resto de la ventana y scrollea adentro
    st.markdown('<style>[data-testid="stIFrame"]{height:calc(100vh - 245px)!important;min-height:420px;}</style>',
                unsafe_allow_html=True)
    version = max((WEB / n).stat().st_mtime for n in ("planilla.html", "estilo_planilla.css"))
    components.html(_html(version), height=900, scrolling=True)
