"""
Pestaña Comercial · Propuestas: del brief a una presentación 16:9 con la estética de Ámbito.

1. Brief (texto o .docx) + estética + densidad → generador_presentaciones.py (Gemini) arma la estructura.
2. Cada diapositiva se ve y se edita acá (textos, layout, imagen de apoyo, orden, agregar/eliminar).
3. Descarga inmediata en .pptx editable y .pdf 16:9 (comercial/diapositivas.py).
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata

import streamlit as st

import generador_presentaciones as gp
from comercial import diapositivas as dz
from services import ai_client

ESTETICAS = ["comercial", "ambito", "conecta", "impulsa", "enfoques"]
CAMPOS_TEXTO = ("layout", "volanta", "titulo", "texto", "puntos", "col1_titulo", "col1_texto", "col2_titulo",
                "col2_texto", "cifra", "cita", "autor")


def _deck() -> list[dict]:
    return st.session_state.setdefault("pp_deck", [])


def _sin_imagen(d: dict) -> str:
    return json.dumps({k: d.get(k) for k in CAMPOS_TEXTO}, ensure_ascii=False, sort_keys=True)


@st.cache_data(max_entries=300, show_spinner=False)
def _vista(slide_json: str, imagen: bytes | None, tema: str, n: int, total: int, logo: bytes | None,
           etiqueta: bool) -> tuple[bytes, list[str]]:
    d = json.loads(slide_json)
    d["imagen"] = imagen
    els, avisos = dz.construir(d, tema, n, total, logo, etiqueta)
    return dz.a_png(els, 0.5), avisos


def _paginas(deck_json: str, imagenes: tuple, tema: str, logo: bytes | None, etiqueta: bool):
    deck = json.loads(deck_json)
    pags = []
    for i, (d, im) in enumerate(zip(deck, imagenes)):
        d["imagen"] = im
        pags.append(dz.construir(d, tema, i + 1, len(deck), logo, etiqueta)[0])
    return pags


@st.cache_data(max_entries=6, show_spinner=False)
def _pptx(deck_json: str, imagenes: tuple, tema: str, logo: bytes | None, etiqueta: bool, titulo: str) -> bytes:
    return dz.a_pptx(_paginas(deck_json, imagenes, tema, logo, etiqueta), titulo)


@st.cache_data(max_entries=6, show_spinner=False)
def _pdf(deck_json: str, imagenes: tuple, tema: str, logo: bytes | None, etiqueta: bool, titulo: str) -> bytes:
    return dz.a_pdf(_paginas(deck_json, imagenes, tema, logo, etiqueta), titulo)


def _archivo(titulo: str) -> str:
    base = unicodedata.normalize("NFKD", titulo or "propuesta").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").lower()[:60]
    return f"propuesta_{base or 'ambito'}"


# ---------------------------------------------------------------- acciones (callbacks: un solo rerun)

def _mover(i: int, paso: int) -> None:
    deck = _deck()
    j = i + paso
    if 0 <= j < len(deck):
        deck[i], deck[j] = deck[j], deck[i]


def _eliminar(i: int) -> None:
    deck = _deck()
    if len(deck) > 1:
        deck.pop(i)


def _agregar(i: int) -> None:
    _deck().insert(i + 1, gp.nueva_diapositiva("contenido_bullets", titulo="Nueva diapositiva"))


def _quitar_imagen(d: dict) -> None:
    d["imagen"] = None
    d["img_v"] = d.get("img_v", 0) + 1  # vacía el cargador de archivos


# ---------------------------------------------------------------- pantalla

def _formulario() -> None:
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Nueva propuesta</div>', unsafe_allow_html=True)
        if st.session_state.get("pp_estetica") not in ESTETICAS:  # Mr. Ámbito la puede prellenar
            st.session_state["pp_estetica"] = "comercial"
        with st.container(key="pp_esteticas"):
            st.radio("Estética", ESTETICAS, format_func=lambda k: dz.TEMAS[k]["nombre"], key="pp_estetica",
                     horizontal=True)
        st.session_state.setdefault("pp_densidad", "Estándar")  # sin index: Mr. Ámbito también la puede elegir
        st.radio("Densidad", list(gp.DENSIDADES), horizontal=True, key="pp_densidad",
                 help="El modelo decide cuántas diapositivas hacen falta; esto marca cuánto detalle va en cada una.")
        st.text_area("Brief o texto de la propuesta", key="pp_brief", height=180,
                     placeholder="Cliente, objetivo, qué se propone, cifras, plazos, inversión, contacto…")
        c3, c4 = st.columns(2)
        with c3:
            st.file_uploader("…o subí un .docx", type=["docx"], key="pp_docx")
        with c4:
            st.file_uploader("Logo del cliente (opcional)", type=["png", "jpg", "jpeg", "webp"], key="pp_logo",
                             help="Va en la portada y en el cierre, en una tarjeta blanca. Mejor PNG sin fondo.")
        tema = st.session_state.get("pp_estetica", "comercial")
        if dz.TEMAS[tema]["etiqueta"]:
            with st.expander("Opciones avanzadas", expanded=False):
                st.checkbox("Etiqueta «Contenido de marca» (notas patrocinadas, cápsulas y campañas)",
                            key="pp_etiqueta", help="Las propuestas y el media kit no la llevan.")
        b1, b2, _ = st.columns([1, 1, 2])
        generar = b1.button("Generar propuesta", type="primary", width="stretch")
        blanco = b2.button("Empezar en blanco", width="stretch")
    if blanco:
        st.session_state.pp_deck = gp.en_blanco()
    if generar:
        brief = st.session_state.get("pp_brief", "")
        archivo = st.session_state.get("pp_docx")
        if archivo is not None:
            try:
                brief = (brief + "\n\n" + gp.texto_de_docx(archivo.getvalue())).strip()
            except Exception:
                logging.exception("Comercial: no se pudo leer el .docx")
                st.warning("No pudimos leer ese .docx. Probá guardarlo de nuevo en Word o pegá el texto.")
                return
        aviso = None
        with st.status("Armando la estructura de la propuesta…", expanded=False) as estado:
            try:
                st.session_state.pp_deck = gp.generar(
                    brief, st.session_state.get("pp_densidad", "Estándar"), dz.TEMAS[tema]["nombre"],
                    on_espera=lambda: estado.update(label=ai_client.ESPERA_MOTOR))
            except gp.ErrorGenerador as e:  # el brief es muy corto: el mensaje es para la persona
                estado.update(label="No se pudo completar", state="error")
                aviso = str(e)
            except Exception:
                logging.exception("Comercial: no se pudo generar la propuesta")
                estado.update(label="No se pudo completar", state="error")
                aviso = ai_client.MENSAJE_FALLA
            else:
                estado.update(label="Listo", state="complete")
        if aviso:
            st.warning(aviso)


def _editor(i: int, d: dict, total: int, tema: str, logo: bytes | None, etiqueta: bool) -> None:
    k = f"pp_{d['id']}_"
    with st.container(border=True):
        izq, der = st.columns([1.25, 1], gap="medium")
        with der:
            cab = st.columns([2.2, 1, 1, 1, 1])
            cab[0].markdown(f"**Diapositiva {i + 1}**")
            cab[1].button("↑", key=k + "sube", on_click=_mover, args=(i, -1), disabled=i == 0, help="Subir",
                          width="stretch")
            cab[2].button("↓", key=k + "baja", on_click=_mover, args=(i, 1), disabled=i == total - 1, help="Bajar",
                          width="stretch")
            cab[3].button("＋", key=k + "mas", on_click=_agregar, args=(i,), help="Agregar una diapositiva debajo",
                          width="stretch")
            cab[4].button("✕", key=k + "borra", on_click=_eliminar, args=(i,), disabled=total == 1,
                          help="Eliminar esta diapositiva", width="stretch")
            d["layout"] = st.selectbox("Layout", gp.LAYOUTS, index=gp.LAYOUTS.index(d["layout"]),
                                       format_func=gp.NOMBRES_LAYOUT.get, key=k + "layout")
            lay = d["layout"]
            d["volanta"] = st.text_input("Volanta", d.get("volanta", ""), key=k + "volanta")
            if lay != "cita":
                d["titulo"] = st.text_area("Título", d.get("titulo", ""), key=k + "titulo", height=68)
            if lay == "portada":
                d["texto"] = st.text_area("Bajada", d.get("texto", ""), key=k + "texto", height=80)
            elif lay == "contenido_bullets":
                d["texto"] = st.text_area("Introducción (opcional)", d.get("texto", ""), key=k + "texto", height=68)
                puntos = st.text_area("Puntos (uno por renglón)", "\n".join(d.get("puntos") or []), key=k + "puntos",
                                      height=140)
                d["puntos"] = [p.strip() for p in puntos.split("\n") if p.strip()]
            elif lay == "dos_columnas":
                c1, c2 = st.columns(2)
                d["col1_titulo"] = c1.text_input("Columna 1 · título", d.get("col1_titulo", ""), key=k + "c1t")
                d["col1_texto"] = c1.text_area("Columna 1 · texto", d.get("col1_texto", ""), key=k + "c1x", height=120)
                d["col2_titulo"] = c2.text_input("Columna 2 · título", d.get("col2_titulo", ""), key=k + "c2t")
                d["col2_texto"] = c2.text_area("Columna 2 · texto", d.get("col2_texto", ""), key=k + "c2x", height=120)
            elif lay == "dato_destacado":
                d["cifra"] = st.text_input("Cifra", d.get("cifra", ""), key=k + "cifra")
                d["texto"] = st.text_area("Qué significa", d.get("texto", ""), key=k + "texto", height=80)
            elif lay == "cita":
                d["cita"] = st.text_area("Cita (textual)", d.get("cita", ""), key=k + "cita", height=100)
                d["autor"] = st.text_input("Autor (nombre y cargo)", d.get("autor", ""), key=k + "autor")
            elif lay == "cierre":
                d["texto"] = st.text_area("Texto (contacto o próximo paso)", d.get("texto", ""), key=k + "texto",
                                          height=80)
            if lay != "cierre":
                sub = st.file_uploader("Imagen de apoyo (opcional)", type=["png", "jpg", "jpeg", "webp"],
                                       key=k + f"img{d.get('img_v', 0)}")
                if sub is not None:
                    d["imagen"] = sub.getvalue()
                if d.get("imagen"):
                    st.button("Quitar imagen", key=k + "sinimg", on_click=_quitar_imagen, args=(d,))
        with izq:
            png, avisos = _vista(_sin_imagen(d), d.get("imagen") if lay != "cierre" else None, tema, i + 1, total,
                                 logo, etiqueta)
            st.image(png, width="stretch")
            for a in avisos:
                st.caption(f"⚠ {a}")


def mostrar() -> None:
    st.markdown('<div class="amb-bar amb-sola">Comercial · Propuestas<span>Presentaciones 16:9</span></div>',
                unsafe_allow_html=True)
    _formulario()
    deck = _deck()
    if not deck:
        st.markdown(
            '<div class="amb-vacio-bloque"><div class="ico" aria-hidden="true">16:9</div><div>'
            '<h4>Todavía no hay una presentación</h4>'
            '<p>Pegá el brief o subí el .docx y tocá <b>Generar propuesta</b>. También podés armarla a mano con '
            '<b>Empezar en blanco</b>.</p><ol><li>Se decide cuántas diapositivas hacen falta y qué layout lleva cada una.</li>'
            '<li>Revisás y editás cada diapositiva en pantalla.</li><li>Descargás en .pptx editable o en .pdf.</li></ol>'
            '</div></div>', unsafe_allow_html=True)
        return

    tema = st.session_state.get("pp_estetica", "comercial")
    etiqueta = bool(st.session_state.get("pp_etiqueta")) and dz.TEMAS[tema]["etiqueta"]
    archivo_logo = st.session_state.get("pp_logo")
    logo = archivo_logo.getvalue() if archivo_logo is not None else None

    zona_descargas = st.container()
    st.markdown(f'<div class="amb-paso" style="margin-top:6px">{len(deck)} diapositivas · '
                f'{dz.TEMAS[tema]["nombre"]}</div>', unsafe_allow_html=True)
    for i, d in enumerate(list(deck)):
        _editor(i, d, len(deck), tema, logo, etiqueta)

    # descargas: se arman con lo que está en pantalla (las ediciones de arriba ya están aplicadas)
    deck = _deck()
    deck_json = json.dumps([{k: d.get(k) for k in CAMPOS_TEXTO} for d in deck], ensure_ascii=False)
    imagenes = tuple(d.get("imagen") for d in deck)
    titulo = next((d.get("titulo") for d in deck if d.get("layout") == "portada" and d.get("titulo")), "Propuesta")
    nombre = _archivo(titulo)
    with zona_descargas.container(border=True):
        st.markdown('<div class="amb-paso">Exportar</div>', unsafe_allow_html=True)
        c1, c2, _ = st.columns([1, 1, 2])
        with st.spinner("Preparando los archivos…"):
            pptx = _pptx(deck_json, imagenes, tema, logo, etiqueta, titulo)
            pdf = _pdf(deck_json, imagenes, tema, logo, etiqueta, titulo)
        c1.download_button("Descargar .pptx", pptx, f"{nombre}.pptx", type="primary", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        c2.download_button("Descargar .pdf", pdf, f"{nombre}.pdf", width="stretch", mime="application/pdf")
        st.caption("El .pptx se abre y se edita en PowerPoint y Google Slides. Si la computadora no tiene Lato y "
                   "Source Serif 4 instaladas, el programa las reemplaza; el .pdf ya las trae.")
