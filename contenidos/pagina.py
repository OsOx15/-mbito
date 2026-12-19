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
import uuid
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
              "var d0=parseFloat(m.dataset.d)||0,nt=m.getBoundingClientRect().top-d0,libre=W.getBoundingClientRect().bottom-nt-m.offsetHeight;"
              "var vh=P.innerHeight,mh=m.offsetHeight,meta=mh<=vh-24?12:vh-96-mh;"  # alta: queda pegada abajo, sobre los botones fijos
              "var d=Math.max(0,Math.min(libre,meta-f.getBoundingClientRect().top-nt));"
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
    import iconos

    texto = texto.replace("</head>", f"<style>\n{estilo}\n</style>{TEMA}{iconos.script_js()}</head>", 1)
    texto = iconos.marcas(texto.replace("</body>", f"{DESPLIEGUE}</body>", 1))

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


def _temas_redes() -> list[str]:
    """Secciones de General redes que arman carrusel de noticia (sin Textuales ni Efemérides), en el orden del editor."""
    texto = (WEB / "redes.html").read_text(encoding="utf-8")
    bloque = texto[texto.index("const SEC={"):texto.index("};", texto.index("const SEC={"))]
    return [m.group(2) for m in re.finditer(r"^ (\w+):\{n:'([^']+)'(.*)$", bloque, re.M)
            if "quote:" not in m.group(3) and "efe:" not in m.group(3)]


def _distribuir(archivo: str) -> None:
    """Botón «Distribuir en Placas»: arma las placas con Gemini y las manda al editor abierto."""
    from services import armado_placas

    texto = st.session_state.get("asis_texto", "").strip()
    if len(texto) < 40:
        st.session_state["asis_err"] = "Pegá primero el texto en bruto (al menos un párrafo)."
        return
    n = int(st.session_state.get("asis_n", 5))
    orden = st.session_state.get("asis_logica", "").strip()
    literal = st.session_state.get("asis_modo", "Optimizado") == "Literal"
    pedido = (f"Cantidad EXACTA de placas: {n} en total, contando portada y cierre. "
              + (f"Orden de autor (cumplilo a rajatabla, placa por placa): {orden}. " if orden
                 else "Sin orden de autor: gancho, claves y cierre. ")
              + ("MODO LITERAL: usá las frases del texto tal cual, sin reescribirlas." if literal
                 else "MODO OPTIMIZADO: podés sintetizar y reescribir para diseño, sin inventar."))
    jueves = archivo == "jueves.html"
    tema = "" if jueves else st.session_state.get("asis_tema", "")
    try:
        r = armado_placas.armar("Jueves de CEOs" if jueves else "General redes", texto, pedido, seccion=tema,
                                cantidad=n)
    except Exception as error:
        print(f"asistente de contenido: {type(error).__name__}: {error}")
        st.session_state["asis_err"] = ("La IA no respondió después de dos intentos (puede estar saturada). "
                                        "Esperá un minuto y tocá «Distribuir en Placas» de nuevo; el texto queda "
                                        "cargado.")
        return
    if jueves:
        placas = [p for p in r.get("placas", []) if isinstance(p, dict)]
        textos = {"placas": placas, "ficha": r.get("ficha") or {}}
        resumen = [f"{i + 1}. {p.get('tipo', '').capitalize()}: {(p.get('cita') or p.get('texto') or '')[:70]}"
                   for i, p in enumerate(placas)]
        pre = {"plantilla": "jueves", "pieza": "carrusel", "textos": textos}
    else:
        paginas = [{"a": x.get("a", ""), "c": x.get("c", "")} for x in r.get("paginas", []) if isinstance(x, dict)]
        cierre = r.get("cierre") or {}
        textos = {"tit": r.get("titular", ""), "baj": r.get("bajada", ""), "paginas": paginas,
                  "cierre": {"t": cierre.get("t", ""), "b": cierre.get("b", "")}}
        resumen = ([f"1. Portada: {textos['tit'].replace('//', '')[:70]}"]
                   + [f"{i + 2}. {x['a']}" for i, x in enumerate(paginas)]
                   + [f"{len(paginas) + 2}. Cierre: {cierre.get('t', '')}"])
        pre = {"plantilla": "redes", "formato": "CARRUSEL", "tema": tema, "textos": textos}
    pre["nonce"] = uuid.uuid4().hex
    st.session_state["asis_envio"] = pre
    st.session_state["asis_hecho"] = {"respuesta": r.get("respuesta", ""), "resumen": resumen, "archivo": archivo}


def asistente(archivo: str) -> None:
    """Panel derecho «Asistente de Contenido»: texto en bruto -> placas del carrusel del editor abierto."""
    with st.container(border=True, key="amb_asistente"):
        st.markdown("#### :material/chat: Asistente de Contenido - IA Editorial")
        st.markdown('<span class="amb-carga-ia" hidden data-btn="Distribuir en Placas" data-msgs="Leyendo el texto…|Buscando el gancho y las claves…|'
                    'Repartiendo en placas…|Respetando el orden de autor…|Revisando las placas…"></span>',
                    unsafe_allow_html=True)  # etapas para la ruedita de carga mientras la IA arma las placas
        st.caption("Pegá una nota, gacetilla o desgrabación y elegí cuántas placas querés. Las placas del carrusel "
                   "se completan solas en el editor; las fotos que ya subiste se conservan.")
        with st.form("asis_form", border=False):  # todo viaja junto al tocar el botón (sin recargas al escribir)
            st.text_area("Pegá tu texto en bruto aquí", key="asis_texto", height=240,
                         placeholder="Pegá el texto completo…")
            c1, c2 = st.columns([1, 1.4])
            c1.number_input("Cantidad de slides que querés (ej. 5)", min_value=3, max_value=10, value=5, step=1,
                            key="asis_n")
            if archivo == "redes.html":
                temas = _temas_redes()
                c2.selectbox("Temática", temas, index=temas.index("Economía") if "Economía" in temas else 0,
                             key="asis_tema")
            st.text_area("Orden de autor", key="asis_logica", height=80,
                         placeholder="Ej.: 1 gancho con la cifra, 2 contexto, 3 y 4 citas del CEO, 5 cierre",
                         help="Se cumple a rajatabla: el mismo orden y exactamente la cantidad de slides elegida.")
            st.radio("Modo", ["Optimizado", "Literal"], key="asis_modo", horizontal=True,
                     help="Literal: usa las frases del texto tal cual. Optimizado: las sintetiza para diseño, "
                          "sin inventar.")
            st.form_submit_button("Distribuir en Placas", icon=":material/send:", type="primary", use_container_width=True,
                                  on_click=_distribuir, args=(archivo,))
        if err := st.session_state.pop("asis_err", None):
            st.error(err)
        hecho = st.session_state.get("asis_hecho")
        if hecho and hecho.get("archivo") == archivo:
            st.success("Listo: las placas ya están en el editor." if not hecho["respuesta"] else hecho["respuesta"])
            st.markdown("\n".join(f"- {html.escape(x)}" for x in hecho["resumen"]))
            st.caption("Revisá cada placa antes de publicar. Para cambiar algo, ajustá el orden de autor o la cantidad y "
                       "volvé a distribuir.")


def mostrar() -> None:
    pre = st.session_state.pop("contenido_prefill", None)  # una sola vez: al recargar la página no se repite
    if pre and pre.get("plantilla") in PLANTILLA_A_HERRAMIENTA:
        st.session_state["contenidos_herramienta"] = PLANTILLA_A_HERRAMIENTA[pre["plantilla"]]
    else:
        pre = None
    eleccion = st.selectbox("¿Qué pieza armamos?", list(HERRAMIENTAS), index=0, key="contenidos_herramienta")
    import mr_ambito  # solo la Diseñadora y los admins ven estos ajustes

    mr_ambito.ajustes_julito(st.session_state.get("usuario"))
    aviso = st.session_state.pop("ed_aviso_contenidos", None)
    if aviso and aviso.get("id"):
        st.markdown('<div class="amb-nota">Pieza ' + html.escape(str(aviso["id"])) + ' precargada desde '
                    + html.escape(str(aviso.get("origen") or "Analista Editorial"))
                    + ' · En curso en Planilla (En edición)</div>', unsafe_allow_html=True)
        planilla = (st.session_state.get("amb_paginas") or {}).get("planilla")
        if planilla is not None:
            st.page_link(planilla, label="Ver en Planilla")
    if HERRAMIENTAS[eleccion] == "redes.html":
        st.markdown('<div class="amb-nota"><span class="amb-piloto">PILOTO</span>'
                    'General redes está en prueba: las piezas todavía pueden cambiar. Revisá cada una antes de publicar.</div>',
                    unsafe_allow_html=True)
    archivo = HERRAMIENTAS[eleccion]
    version = max((WEB / archivo).stat().st_mtime, (WEB / "estilo_app.css").stat().st_mtime)
    col_principal, col_chat = st.columns([2, 1], gap="medium")
    with col_chat:
        asistente(archivo)
    with col_principal, st.container(key="amb_herramienta"):  # el cuadro toma el alto de la herramienta
        components.iframe(f"/ambito/h/{archivo}?v={int(version)}", height=ALTO, scrolling=False)
    envio = st.session_state.pop("asis_envio", None)  # lo que armó el asistente: una sola vez
    if envio and envio.get("plantilla") == {"redes.html": "redes", "jueves.html": "jueves"}[archivo]:
        _entregar_precarga(envio)
    if pre:
        _entregar_precarga(pre)
