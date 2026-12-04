"""
Pestaña Contenidos: un desplegable con las herramientas de piezas para redes.

- General redes: las plantillas de redes (antes en Netlify), con la interfaz de la app.
- Jueves de CEOs: carrusel, portada, placa con cita, historia y portada de YouTube.

Las dos dibujan todo en el navegador (vista previa al instante, descargas y video animado):
no gastan API ni procesan imágenes en el servidor.
"""
from __future__ import annotations

import base64
import mimetypes
import re
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

CARPETA = Path(__file__).resolve().parent
WEB = CARPETA / "web"
ASSETS = CARPETA / "assets"

HERRAMIENTAS = {"General redes (piloto)": "redes.html", "Jueves de CEOs": "jueves.html"}
ALTO = 940


def _data_uri(ruta: Path) -> str:
    tipo = mimetypes.guess_type(ruta.name)[0] or ("font/ttf" if ruta.suffix == ".ttf" else "application/octet-stream")
    return f"data:{tipo};base64,{base64.b64encode(ruta.read_bytes()).decode()}"


@st.cache_resource(show_spinner=False)
def _html(nombre: str, version: float) -> str:  # version = fecha del archivo: si cambia, se relee
    """Lee la herramienta y mete adentro las fuentes ({{F:...}}) y los gráficos ({{G:...}})."""
    texto = (WEB / nombre).read_text(encoding="utf-8")
    carpetas = {"F": ASSETS / "fuentes", "G": ASSETS / "graficos"}
    return re.sub(r"\{\{([FG]):([^}]+)\}\}", lambda m: _data_uri(carpetas[m.group(1)] / m.group(2)), texto)


def mostrar() -> None:
    eleccion = st.selectbox("¿Qué pieza armamos?", list(HERRAMIENTAS), index=0, key="contenidos_herramienta")
    if HERRAMIENTAS[eleccion] == "redes.html":
        st.info("**Piloto.** General redes está en prueba: las piezas todavía pueden cambiar. "
                "Revisá cada una antes de publicar.", icon=":material/science:")
    archivo = HERRAMIENTAS[eleccion]
    components.html(_html(archivo, (WEB / archivo).stat().st_mtime), height=ALTO, scrolling=False)
