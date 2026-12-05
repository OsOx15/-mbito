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

# el cuadro toma el alto de la planilla: se despliega a lo largo de la página, sin scroll propio
ALTO = ("<script>(function(){var f=window.frameElement;if(!f)return;"
        "function a(){var h=Math.ceil(document.body.getBoundingClientRect().height)+24;"
        "f.style.setProperty('height',h+'px','important')}"
        "new ResizeObserver(a).observe(document.body);addEventListener('load',a);a()})()</script>")


@st.cache_resource(show_spinner=False)
def _html(version: float) -> str:  # version = fecha de los archivos: si cambian, se relee
    texto = (WEB / "planilla.html").read_text(encoding="utf-8")
    estilo = (WEB / "estilo_planilla.css").read_text(encoding="utf-8")
    texto = texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}</head>", 1)
    return texto.replace("</body>", f"{ALTO}</body>", 1)


def mostrar() -> None:
    version = max((WEB / n).stat().st_mtime for n in ("planilla.html", "estilo_planilla.css"))
    components.html(_html(version), height=900, scrolling=False)
