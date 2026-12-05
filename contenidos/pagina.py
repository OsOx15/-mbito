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


TEMA = ("<script>(function(){var r=document.documentElement,K='ambito-tema';"
        "function f(){try{r.dataset.modo=localStorage.getItem(K)==='dark'?'dark':'light'}catch(e){}}"
        "f();addEventListener('storage',function(e){if(e.key===K)f()})})()</script>")  # sigue el botón claro/oscuro de la app


# el cuadro toma el alto de la herramienta (se baja con la página) y la vista previa acompaña al bajar
DESPLIEGUE = ("<script>(function(){var f=window.frameElement;if(!f)return;var P=window.parent,D=document;"
              "function w(){return D.querySelector('.wrap')}"
              "function seguir(){if(!f.isConnected){P.document.removeEventListener('scroll',seguir,true);return}"
              "var m=D.querySelector('.mid'),W=w();if(!m||!W)return;"
              "if(P.innerWidth<=960){m.style.transform='';m.dataset.d=0;return}"
              "var d0=parseFloat(m.dataset.d)||0,libre=W.getBoundingClientRect().bottom-(m.getBoundingClientRect().top-d0)-m.offsetHeight;"
              "var d=Math.max(0,Math.min(libre,12-f.getBoundingClientRect().top));"
              "m.dataset.d=d;m.style.transform=d?'translateY('+d+'px)':''}"
              "function alto(){D.documentElement.style.setProperty('--alto-vista',P.innerHeight+'px');var W=w();if(!W)return;"
              "var h=Math.ceil(W.getBoundingClientRect().bottom+scrollY)+6;"
              "f.style.setProperty('height',h+'px','important');seguir()}"
              "addEventListener('load',function(){var W=w();if(W)new ResizeObserver(alto).observe(W);alto()});"
              "P.addEventListener('resize',alto);P.document.addEventListener('scroll',seguir,true)})()</script>")


@st.cache_resource(show_spinner=False)
def _html(nombre: str, version: float) -> str:  # version = fecha del archivo: si cambia, se relee
    """Lee la herramienta y mete adentro las fuentes ({{F:...}}) y los gráficos ({{G:...}})."""
    texto = (WEB / nombre).read_text(encoding="utf-8")
    estilo = (WEB / "estilo_app.css").read_text(encoding="utf-8")
    texto = texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}</head>", 1)
    texto = texto.replace("</body>", f"{DESPLIEGUE}</body>", 1)
    carpetas = {"F": ASSETS / "fuentes", "G": ASSETS / "graficos"}
    return re.sub(r"\{\{([FG]):([^}]+)\}\}", lambda m: _data_uri(carpetas[m.group(1)] / m.group(2)), texto)


def mostrar() -> None:
    eleccion = st.selectbox("¿Qué pieza armamos?", list(HERRAMIENTAS), index=0, key="contenidos_herramienta")
    if HERRAMIENTAS[eleccion] == "redes.html":
        st.markdown('<div style="margin:-6px 0 6px;font-size:.85rem;color:#475569">'
                    '<span style="background:#fff4d6;color:#8a5a00;border:1px solid #f3d58a;border-radius:6px;'
                    'padding:1px 8px;font-weight:600;font-size:.75rem;letter-spacing:.04em;margin-right:8px">PILOTO</span>'
                    'General redes está en prueba: las piezas todavía pueden cambiar. Revisá cada una antes de publicar.</div>',
                    unsafe_allow_html=True)
    archivo = HERRAMIENTAS[eleccion]
    # el alto lo pone la propia herramienta (DESPLIEGUE); este es el mínimo mientras carga
    st.markdown('<style>[data-testid="stIFrame"]{min-height:780px;}</style>', unsafe_allow_html=True)
    version = max((WEB / archivo).stat().st_mtime, (WEB / "estilo_app.css").stat().st_mtime)
    components.html(_html(archivo, version), height=ALTO, scrolling=False)
