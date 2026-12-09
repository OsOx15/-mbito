"""
Pestaña Contenidos: un desplegable con las herramientas de piezas para redes.

- General redes: las plantillas de redes (antes en Netlify), con la interfaz de la app.
- Jueves de CEOs: carrusel, portada, placa con cita, historia y portada de YouTube.

Las dos dibujan todo en el navegador (vista previa al instante, descargas y video animado):
no gastan API ni procesan imágenes en el servidor.
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from urllib.parse import quote

import streamlit as st
import streamlit.components.v1 as components

CARPETA = Path(__file__).resolve().parent
WEB = CARPETA / "web"
ASSETS = CARPETA / "assets"

HERRAMIENTAS = {"General redes (piloto)": "redes.html", "Jueves de CEOs": "jueves.html"}
PLANTILLA_A_HERRAMIENTA = {"redes": "General redes (piloto)", "jueves": "Jueves de CEOs"}
ALTO = 940


CARPETAS_ASSETS = {"F": ASSETS / "fuentes", "G": ASSETS / "graficos"}  # también las sirve servidor.py (/ambito/a/F|G/...)


TEMA = ("<script>(function(){var r=document.documentElement,K='ambito-tema';"
        "function f(){try{r.dataset.modo=localStorage.getItem(K)==='dark'?'dark':'light'}catch(e){}}"
        "f();addEventListener('storage',function(e){if(e.key===K)f()})})()</script>")  # sigue el botón claro/oscuro de la app


# el cuadro toma el alto de la herramienta (se baja con la página) y la vista previa acompaña al bajar
DESPLIEGUE = ("<script>(function(){var f=window.frameElement;if(!f)return;var P=window.parent,D=document,U=0,R=0;"
              "function w(){return D.querySelector('.wrap')}"
              "function seguir(){if(!f.isConnected){P.document.removeEventListener('scroll',pedir,true);return}"
              "var m=D.querySelector('.mid'),W=w();if(!m||!W)return;"
              "if(P.innerWidth<=960){m.style.transform='';m.dataset.d=0;return}"
              "var d0=parseFloat(m.dataset.d)||0,libre=W.getBoundingClientRect().bottom-(m.getBoundingClientRect().top-d0)-m.offsetHeight;"
              "var d=Math.max(0,Math.min(libre,12-f.getBoundingClientRect().top));"
              "m.dataset.d=d;m.style.transform=d?'translateY('+d+'px)':''}"
              "function alto(){D.documentElement.style.setProperty('--alto-vista',P.innerHeight+'px');var W=w();if(!W)return;"
              "var h=Math.ceil(W.getBoundingClientRect().bottom+scrollY)+6;"
              "if(Math.abs(h-U)>1){U=h;f.style.setProperty('height',h+'px','important')}seguir()}"
              "function pedir(){if(R)return;R=P.requestAnimationFrame(function(){R=0;seguir()})}"
              "addEventListener('load',function(){var W=w();if(W)new ResizeObserver(alto).observe(W);alto()});"
              "P.addEventListener('resize',alto);P.document.addEventListener('scroll',pedir,{capture:true,passive:true})})()</script>")


def version_herramienta(nombre: str) -> float:
    """Fecha más nueva entre la herramienta, su estilo y los assets: sirve de clave de caché."""
    archivos = [WEB / nombre, WEB / "estilo_app.css"]
    for carpeta in CARPETAS_ASSETS.values():
        archivos += [a for a in carpeta.iterdir() if a.is_file()]
    return max(a.stat().st_mtime for a in archivos)


def html_herramienta(nombre: str) -> str:
    """Arma la herramienta lista para servirse (sin Streamlit): las fuentes ({{F:...}}) y los gráficos
    ({{G:...}}) quedan como URLs /ambito/a/... que el navegador guarda en caché, en vez de base64."""
    texto = (WEB / nombre).read_text(encoding="utf-8")
    estilo = (WEB / "estilo_app.css").read_text(encoding="utf-8")
    texto = texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}</head>", 1)
    texto = texto.replace("</body>", f"{DESPLIEGUE}</body>", 1)

    def url(m):
        ruta = CARPETAS_ASSETS[m.group(1)] / m.group(2)
        return f"/ambito/a/{m.group(1)}/{quote(m.group(2))}?v={int(ruta.stat().st_mtime)}"

    return re.sub(r"\{\{([FG]):([^}]+)\}\}", url, texto)


def _entregar_precarga(pre: dict) -> None:
    """Deja el pedido del Analista Editorial en localStorage (mismo origen que la herramienta) para que redes.html o
    jueves.html lo apliquen una sola vez. El iframe de la herramienta no se toca: si se recargara, se perdería lo editado.
    La herramienta ya abierta lo recibe por el evento «storage»; la que se monta después lo lee al iniciar."""
    carga = json.dumps(pre, ensure_ascii=True).replace("</", "<\\/")  # JSON válido dentro de un <script>
    with st.container(key="amb_precarga"):  # sin altura: el estilo lo oculta (el script corre igual)
        st.iframe("<script>try{var p=" + carga + ";p.ts=Date.now();"
                  "localStorage.setItem('ambito_precarga',JSON.stringify(p))}catch(e){}</script>", height=1)


def mostrar() -> None:
    pre = st.session_state.pop("contenido_prefill", None)  # una sola vez: al recargar la página no se repite
    if pre and pre.get("plantilla") in PLANTILLA_A_HERRAMIENTA:
        st.session_state["contenidos_herramienta"] = PLANTILLA_A_HERRAMIENTA[pre["plantilla"]]
    else:
        pre = None
    eleccion = st.selectbox("¿Qué pieza armamos?", list(HERRAMIENTAS), index=0, key="contenidos_herramienta")
    aviso = st.session_state.pop("ed_aviso_contenidos", None)
    if aviso and aviso.get("id"):
        st.markdown('<div class="amb-nota">Pieza ' + html.escape(str(aviso["id"])) + ' precargada desde Analista Editorial'
                    ' · En curso en Planilla (En edición)</div>', unsafe_allow_html=True)
        planilla = (st.session_state.get("amb_paginas") or {}).get("planilla")
        if planilla is not None:
            st.page_link(planilla, label="Ver en Planilla")
    if HERRAMIENTAS[eleccion] == "redes.html":
        st.markdown('<div class="amb-nota"><span class="amb-piloto">PILOTO</span>'
                    'General redes está en prueba: las piezas todavía pueden cambiar. Revisá cada una antes de publicar.</div>',
                    unsafe_allow_html=True)
    archivo = HERRAMIENTAS[eleccion]
    version = max((WEB / archivo).stat().st_mtime, (WEB / "estilo_app.css").stat().st_mtime)
    with st.container(key="amb_herramienta"):  # el cuadro toma el alto de la herramienta (ver estilos_ambito.css)
        components.iframe(f"/ambito/h/{archivo}?v={int(version)}", height=ALTO, scrolling=False)
    if pre:
        _entregar_precarga(pre)
