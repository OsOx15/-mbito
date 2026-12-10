"""
Pestaña Planilla: la pauta de piezas del equipo (diseño, edición y publicación).

Es la página de pauta que estaba en Netlify, con la interfaz de la app y el cambio claro/oscuro.
Los cambios se guardan en la base del equipo (planilla/datos.py, ruta /api/planilla de servidor.py):
todos ven lo mismo. Sin conexión, la planilla sigue andando y guarda en ese navegador.
"""
from __future__ import annotations

import json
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


def config_nube() -> str:
    """La clave para guardar en la base va solo en lo que sirve /ambito/h/planilla.html (con sesión válida)."""
    from planilla.datos import clave_planilla

    return f"<script>window.AMB_NUBE={json.dumps({'clave': clave_planilla()})};</script>"


def html_planilla(conf: str) -> str:
    """La planilla lista para servirse (sin Streamlit): html + estilo + nube.js, con la config adentro."""
    texto = (WEB / "planilla.html").read_text(encoding="utf-8")
    estilo = (WEB / "estilo_planilla.css").read_text(encoding="utf-8")
    nube = (WEB / "nube.js").read_text(encoding="utf-8")
    texto = texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}</head>", 1)
    texto = texto.replace("</body>", f"{ALTO}<script>{nube}</script></body>", 1)
    return texto.replace("<body>", f"<body>{conf}", 1)


def pauta_piezas() -> None:
    """La pauta de piezas de siempre (la que alimentan Analista Editorial y Analista de Audio)."""
    version = max((WEB / n).stat().st_mtime for n in ("planilla.html", "estilo_planilla.css", "nube.js"))
    with st.container(key="amb_herramienta"):  # el cuadro toma el alto de la planilla (ver estilos_ambito.css)
        components.iframe(f"/ambito/h/planilla.html?v={int(version)}", height=900, scrolling=False)


PAUTA = "📋 Pauta de piezas"


def mostrar(usuario: dict | None = None) -> None:
    """Cabecera con las planillas habilitadas para esta persona: sus áreas y la pauta de piezas compartida."""
    from planilla import areas_vista
    from services import auth_manager as am

    mias = am.areas_de(usuario) if usuario else list(am.AREAS)
    opciones = [areas_vista.AREAS[a]["titulo"] for a in mias] + [PAUTA]
    elegida = st.segmented_control("Planilla", opciones, default=opciones[0], key="pl_area",
                                   label_visibility="collapsed")
    elegida = elegida or opciones[0]
    if elegida == PAUTA:
        pauta_piezas()
        return
    area = next(a for a in mias if areas_vista.AREAS[a]["titulo"] == elegida)
    areas_vista.mostrar_area(area)
