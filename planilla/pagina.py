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
    import iconos

    texto = texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}{iconos.script_js()}</head>", 1)
    texto = iconos.marcas(texto.replace("</body>", f"{ALTO}<script>{nube}</script></body>", 1))
    return texto.replace("<body>", f"<body>{conf}", 1)


def html_agenda() -> str:
    """Agenda de Audiovisual (Reuniones y Eventos): su propia página, guarda en /ambito/api/agenda."""
    import iconos

    texto = (WEB / "agenda.html").read_text(encoding="utf-8")
    return iconos.marcas(texto.replace("</head>", f"{iconos.script_js()}</head>", 1))


AREAS = {"audiovisual": ":material/movie: Audiovisual", "redes": ":material/share: Redes", "redaccion": ":material/edit_note: Redacción"}
SUB_AV = {"piezas": ":material/video_library: Piezas", "reunion": ":material/groups: Reuniones", "evento": ":material/event: Eventos"}


def mostrar(usuario: dict | None = None) -> None:
    """La planilla de siempre, con un selector de área arriba. Cada área ve sus piezas y las que no tienen área
    (las de antes y las que mandan Analista Editorial y Analista de Audio); las piezas nuevas quedan en el área elegida."""
    from services import auth_manager as am

    mias = am.areas_de(usuario) if usuario else list(AREAS)
    opciones = [AREAS[a] for a in mias if a in AREAS] or list(AREAS.values())
    elegida = st.segmented_control("Área", opciones, default=opciones[0], key="pl_area",
                                   label_visibility="collapsed") or opciones[0]
    area = next(a for a, t in AREAS.items() if t == elegida)
    if area == "audiovisual":  # Audiovisual suma su agenda: Reuniones y Eventos (calendario + lista, sin estados)
        sub_t = st.segmented_control("Audiovisual", list(SUB_AV.values()), default=SUB_AV["piezas"], key="pl_sub_av",
                                     label_visibility="collapsed") or SUB_AV["piezas"]
        sub = next(k for k, t in SUB_AV.items() if t == sub_t)
        if sub != "piezas":
            version = int((WEB / "agenda.html").stat().st_mtime)
            with st.container(key="amb_herramienta"):
                components.iframe(f"/ambito/h/agenda.html?v={version}&tipo={sub}", height=900, scrolling=False)
            return
    version = max((WEB / n).stat().st_mtime for n in ("planilla.html", "estilo_planilla.css", "nube.js"))
    with st.container(key="amb_herramienta"):  # el cuadro toma el alto de la planilla (ver estilos_ambito.css)
        components.iframe(f"/ambito/h/planilla.html?v={int(version)}&area={area}", height=900, scrolling=False)
