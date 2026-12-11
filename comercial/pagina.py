"""
Pestaña Comercial · Propuestas: del brief a una presentación 16:9 con la estética de Ámbito.

1. Brief (texto o .docx) + estética + densidad → generador_presentaciones.py (Gemini) arma la estructura.
2. Cada diapositiva se ve y se edita acá (textos, layout, imagen de apoyo, orden, agregar/eliminar).
3. Descarga inmediata en .pptx editable, .pdf 16:9 y .docx (comercial/diapositivas.py).

La propuesta sigue una estructura fija de 10 bloques (más el cierre): cada diapositiva lleva su número de bloque.
El catálogo de activos de Ámbito fija qué se propone y en qué cantidad; la tabla de entregables se calcula con esas
cantidades (generador_presentaciones.entregables) y no la escribe la IA.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
import uuid

import streamlit as st

import generador_presentaciones as gp
from comercial import diapositivas as dz
from services import ai_client

ESTETICAS = ["comercial", "ambito", "conecta", "impulsa", "enfoques"]
CAMPOS_TEXTO = ("layout", "volanta", "titulo", "texto", "puntos", "col1_titulo", "col1_texto", "col2_titulo",
                "col2_texto", "cifra", "cita", "autor", "bloque", "filas", "etapas")
SIN_IMAGEN = ("cierre", "tabla", "cronograma")  # layouts que ocupan todo el ancho
CAT = "pp_cat_"  # catálogo de activos: claves propias de session_state (no van en pp_deck)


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


@st.cache_data(max_entries=6, show_spinner=False)
def _docx(deck_json: str, tema: str, logo: bytes | None, titulo: str) -> bytes:
    return dz.a_docx(json.loads(deck_json), tema, logo)


def _archivo(titulo: str) -> str:
    base = unicodedata.normalize("NFKD", titulo or "propuesta").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").lower()[:60]
    return f"propuesta_{base or 'ambito'}"


# ---------------------------------------------------------------- acciones (callbacks: un solo rerun)

def _mover(i: int, paso: int) -> None:
    st.session_state["pp_conf_borrar"] = None
    deck = _deck()
    j = i + paso
    if 0 <= j < len(deck):
        deck[i], deck[j] = deck[j], deck[i]


def _eliminar(i: int) -> None:
    deck = _deck()
    d = deck[i]
    # las diapositivas de los bloques 0 a 9 son la estructura de la propuesta: el primer toque pide confirmación
    if d.get("bloque") in range(10) and st.session_state.get("pp_conf_borrar") != d["id"]:
        st.session_state["pp_conf_borrar"] = d["id"]
        return
    st.session_state["pp_conf_borrar"] = None
    if len(deck) > 1:
        deck.pop(i)


def _agregar(i: int) -> None:
    st.session_state["pp_conf_borrar"] = None
    _deck().insert(i + 1, gp.nueva_diapositiva("contenido_bullets", titulo="Nueva diapositiva"))


def _quitar_imagen(d: dict) -> None:
    d["imagen"] = None
    d["img_v"] = d.get("img_v", 0) + 1  # vacía el cargador de archivos


def _catalogo() -> dict:
    """El catálogo de activos de la pantalla, con las claves sin prefijo (lo que espera generador_presentaciones)."""
    s = st.session_state
    claves = ("historias", "historias_n", "jueves", "jueves_n", "especial", "redes", "redes_lista", "presencial",
              "presencial_tipo", "etapas")
    return {k: s.get(CAT + k) for k in claves}


def _recalcular() -> None:
    """Recalcula la tabla de entregables con el catálogo actual y corrige los números de la prosa."""
    s = st.session_state
    deck = _deck()
    n_etapas = next((len(d["etapas"]) for d in deck if d.get("layout") == "cronograma" and d.get("etapas")), None)
    filas = gp.entregables_de_catalogo(_catalogo(), n_etapas)
    if not filas:
        s["pp_aviso_calculo"] = "Tildá al menos un activo en el catálogo para recalcular la tabla."
        return
    avisos = gp.recalcular_tabla(deck, filas)
    for d in deck:
        d["id"] = uuid.uuid4().hex[:10]  # los cuadros de edición se dibujan con los textos nuevos
    s["pp_aviso_calculo"] = ("Tabla recalculada desde el catálogo." +
                             (f" Se ajustaron {len(avisos)} número(s) del texto." if avisos else ""))


def _catalogo_activos() -> None:
    """Catálogo opcional de activos de Ámbito: fija qué se propone y cuántos; sin nada tildado el modelo propone."""
    s = st.session_state
    for k, v in (("historias_n", 6), ("jueves_n", 1), ("redes_lista", list(gp.REDES)),
                 ("presencial_tipo", gp.ACCIONES[0]), ("etapas", 2)):
        s.setdefault(CAT + k, v)
    with st.expander("Catálogo de activos Ámbito (opcional)", expanded=False):
        a, b, c = st.columns(3, gap="medium")
        with a:
            st.checkbox("Historias que Inspiran · Branded Content", key=CAT + "historias")
            st.number_input("Cantidad de notas", 1, 60, step=1, key=CAT + "historias_n",
                            disabled=not s.get(CAT + "historias"))
            st.checkbox("Entrevista Jueves de CEOs", key=CAT + "jueves")
            st.number_input("Cantidad de entrevistas", 1, 10, step=1, key=CAT + "jueves_n",
                            disabled=not s.get(CAT + "jueves"))
        with b:
            st.checkbox("Especial Digital en ambito.com", key=CAT + "especial")
            st.checkbox("Amplificación en redes", key=CAT + "redes")
            st.multiselect("Redes", list(gp.REDES), key=CAT + "redes_lista", disabled=not s.get(CAT + "redes"))
        with c:
            st.checkbox("Acción presencial", key=CAT + "presencial")
            st.radio("Tipo de acción", list(gp.ACCIONES), horizontal=True, key=CAT + "presencial_tipo",
                     disabled=not s.get(CAT + "presencial"))
            st.radio("Etapas del cronograma", [1, 2, 3], horizontal=True, key=CAT + "etapas")
        st.caption("Si no marcás nada, la propuesta elige los activos según el brief.")


# ---------------------------------------------------------------- pantalla

ETAPAS = ((10, "Leyendo requerimientos…"), (35, "Redactando propuesta comercial…"),
          (65, "Componiendo diapositivas…"), (89, "Ajustando textos y cifras…"))


def _generar_con_progreso(brief: str, tema: str) -> str | None:
    """Genera la propuesta mostrando una barra 1 % → 100 %. La IA corre en un hilo aparte (sin tocar Streamlit)
    y la barra avanza mientras espera; al volver, arma y deja calientes las vistas previas (etapa real del 90 %).
    Devuelve el aviso para la persona si algo falló."""
    import math
    import threading
    import time

    res: dict = {}
    densidad = st.session_state.get("pp_densidad", "Estándar")
    max_slides = st.session_state.get("pp_max_slides", gp.MAX_SLIDES_DEFECTO)
    catalogo = _catalogo()

    def trabajo() -> None:
        try:
            res["deck"] = gp.generar(brief, densidad, dz.TEMAS[tema]["nombre"], catalogo=catalogo,
                                     max_slides=max_slides, on_espera=lambda: res.__setitem__("espera", True),
                                     on_etapa=lambda e: res.__setitem__("etapa", e))
        except Exception as e:  # se informa abajo, en el hilo de la página
            res["error"] = e

    barra = st.progress(1, text="1% · Leyendo requerimientos…")
    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    t0, pct = time.time(), 1
    while hilo.is_alive():
        hilo.join(0.3)
        t = time.time() - t0
        meta = 89 if res.get("etapa") else 1 + int(86 * (1 - math.exp(-t / 22)))  # nunca llega sola al 90 %
        pct = max(pct, min(meta, 89))
        etapa = next(txt for tope, txt in ETAPAS if pct <= tope)
        if res.get("espera"):
            etapa += " El motor principal está saturado: seguimos con el de respaldo."
        barra.progress(pct, text=f"{pct}% · {etapa}")
    if "error" in res:
        barra.empty()
        e = res["error"]
        if isinstance(e, gp.ErrorGenerador):  # el brief es muy corto: el mensaje es para la persona
            return str(e)
        logging.error("Comercial: no se pudo generar la propuesta", exc_info=e)
        return ai_client.MENSAJE_FALLA
    deck = res["deck"]
    st.session_state.pp_deck = deck
    # 90 % → 99 %: se dibujan ya las vistas previas (quedan en caché y la página aparece de inmediato)
    etiqueta = bool(st.session_state.get("pp_etiqueta")) and dz.TEMAS[tema]["etiqueta"]
    archivo_logo = st.session_state.get("pp_logo")
    logo = archivo_logo.getvalue() if archivo_logo is not None else None
    for i, d in enumerate(deck):
        barra.progress(90 + int(9 * i / max(len(deck), 1)),
                       text=f"{90 + int(9 * i / max(len(deck), 1))}% · Renderizando diapositiva {i + 1} de {len(deck)}…")
        try:
            _vista(_sin_imagen(d), d.get("imagen") if d.get("layout") not in SIN_IMAGEN else None, tema, i + 1,
                   len(deck), logo, etiqueta)
        except Exception:  # la vista se vuelve a intentar al dibujar el editor
            logging.exception("Comercial: no se pudo adelantar la vista previa")
    barra.progress(100, text=f"100% · ¡Listo! {len(deck)} diapositivas en {time.time() - t0:.0f} s.")
    return None


def _formulario() -> None:
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Nueva propuesta</div>', unsafe_allow_html=True)
        if st.session_state.get("pp_estetica") not in ESTETICAS:  # Julito la puede prellenar
            st.session_state["pp_estetica"] = "comercial"
        with st.container(key="pp_esteticas"):
            st.radio("Estética", ESTETICAS, format_func=lambda k: dz.TEMAS[k]["nombre"], key="pp_estetica",
                     horizontal=True)
        st.session_state.setdefault("pp_densidad", "Estándar")  # sin index: Julito también la puede elegir
        st.radio("Densidad", list(gp.DENSIDADES), horizontal=True, key="pp_densidad",
                 help="Esto marca cuánto detalle va en cada diapositiva.")
        st.session_state.setdefault("pp_max_slides", gp.MAX_SLIDES_DEFECTO)
        st.number_input("Máximo de slides", min_value=6, max_value=20, step=1, key="pp_max_slides",
                        help="Contando portada y cierre. Por defecto 6: subilo solo si el cliente pide una propuesta más larga.")
        st.text_area("Brief o texto de la propuesta", key="pp_brief", height=180,
                     placeholder="Cliente, objetivo, qué se propone, cifras, plazos, inversión, contacto…")
        c3, c4 = st.columns(2)
        with c3:
            st.file_uploader("…o subí un .docx", type=["docx"], key="pp_docx")
        with c4:
            st.file_uploader("Logo del cliente (opcional)", type=["png", "jpg", "jpeg", "webp"], key="pp_logo",
                             help="Va en la portada y en el cierre, en una tarjeta blanca. Mejor PNG sin fondo.")
        _catalogo_activos()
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
        aviso = _generar_con_progreso(brief, tema)
        if aviso:
            st.warning(aviso)


def _editor_tabla(d: dict, k: str) -> None:
    """Tabla de entregables: Formato (texto) y Cantidad (entero ≥ 0)."""
    v = d.get("filas_v", 0)
    datos = [{"Formato": str(f[0]), "Cantidad": int(f[1]) if str(f[1]).lstrip("-").isdigit() else 0}
             for f in (d.get("filas") or []) if isinstance(f, (list, tuple)) and len(f) >= 2]
    editado = st.data_editor(
        datos, key=k + f"tabla{v}", num_rows="dynamic", hide_index=True, width="stretch",
        column_config={"Formato": st.column_config.TextColumn("Formato", required=True),
                       "Cantidad": st.column_config.NumberColumn("Cantidad", min_value=0, step=1, format="%d",
                                                                 default=1, required=True)})
    registros = editado.to_dict("records") if hasattr(editado, "to_dict") else list(editado)
    filas = []
    for r in registros:
        formato = str(r.get("Formato") or "").strip()
        cantidad = r.get("Cantidad")
        if formato and formato.lower() != "nan":
            filas.append([formato, int(cantidad) if cantidad == cantidad and cantidad is not None else 0])
    d["filas"] = filas
    st.caption("Calculado desde el catálogo de activos.")
    st.button("Recalcular desde el catálogo", key=k + "recalcula", on_click=_recalcular)
    aviso = st.session_state.pop("pp_aviso_calculo", None)
    if aviso:
        st.caption(aviso)


def _editor_cronograma(d: dict, k: str) -> None:
    """Un bloque de campos por etapa: nombre, período y entregables (uno por renglón)."""
    etapas = [e for e in (d.get("etapas") or []) if isinstance(e, dict)]
    for n, e in enumerate(etapas):
        st.markdown(f"**Etapa {n + 1}**")
        c1, c2 = st.columns(2)
        e["nombre"] = c1.text_input("Nombre", e.get("nombre", ""), key=k + f"e{n}n")
        e["periodo"] = c2.text_input("Período", e.get("periodo", ""), key=k + f"e{n}p")
        ent = st.text_area("Entregables (uno por renglón)", "\n".join(e.get("entregables") or []), key=k + f"e{n}e",
                           height=110)
        e["entregables"] = [x.strip() for x in ent.split("\n") if x.strip()]
    d["etapas"] = etapas


def _editor(i: int, d: dict, total: int, tema: str, logo: bytes | None, etiqueta: bool) -> None:
    k = f"pp_{d['id']}_"
    with st.container(border=True):
        izq, der = st.columns([1.25, 1], gap="medium")
        with der:
            cab = st.columns([2.2, 1, 1, 1, 1])
            cab[0].markdown(f"**Diapositiva {i + 1}**")
            if d.get("bloque") in gp.NOMBRES_BLOQUE:
                st.caption(f"Bloque {d['bloque']} · {gp.NOMBRES_BLOQUE[d['bloque']]}")
            cab[1].button("↑", key=k + "sube", on_click=_mover, args=(i, -1), disabled=i == 0, help="Subir",
                          width="stretch")
            cab[2].button("↓", key=k + "baja", on_click=_mover, args=(i, 1), disabled=i == total - 1, help="Bajar",
                          width="stretch")
            cab[3].button("＋", key=k + "mas", on_click=_agregar, args=(i,), help="Agregar una diapositiva debajo",
                          width="stretch")
            armado = st.session_state.get("pp_conf_borrar") == d["id"]
            cab[4].button("¿Sí?" if armado else "✕", key=k + "borra", on_click=_eliminar, args=(i,),
                          disabled=total == 1, width="stretch",
                          help="Tocá de nuevo para confirmar: es parte de la estructura de la propuesta" if armado
                          else "Eliminar esta diapositiva")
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
            elif lay == "tabla":
                _editor_tabla(d, k)
            elif lay == "cronograma":
                _editor_cronograma(d, k)
            if lay not in SIN_IMAGEN:
                sub = st.file_uploader("Imagen de apoyo (opcional)", type=["png", "jpg", "jpeg", "webp"],
                                       key=k + f"img{d.get('img_v', 0)}")
                if sub is not None:
                    d["imagen"] = sub.getvalue()
                if d.get("imagen"):
                    st.button("Quitar imagen", key=k + "sinimg", on_click=_quitar_imagen, args=(d,))
        with izq:
            png, avisos = _vista(_sin_imagen(d), d.get("imagen") if lay not in SIN_IMAGEN else None, tema, i + 1, total,
                                 logo, etiqueta)
            st.image(png, width="stretch")
            for a in avisos:
                st.caption(f"⚠ {a}")


def mostrar() -> None:
    import iconos

    st.markdown(iconos.barra("Comercial · Propuestas", "Presentaciones 16:9", "comercial"),
                unsafe_allow_html=True)
    _formulario()
    deck = _deck()
    if not deck:
        st.markdown(
            '<div class="amb-vacio-bloque"><div class="ico" aria-hidden="true">16:9</div><div>'
            '<h4>Todavía no hay una presentación</h4>'
            '<p>Pegá el brief o subí el .docx y tocá <b>Generar propuesta</b>. También podés armarla a mano con '
            '<b>Empezar en blanco</b>.</p><ol><li>La propuesta se arma en 10 bloques fijos; el catálogo de activos define las cantidades.</li>'
            '<li>Revisás y editás cada diapositiva en pantalla.</li><li>Descargás en .pptx editable, .pdf o .docx.</li></ol>'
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
        c1, c2, c3, _ = st.columns([1, 1, 1, 1])
        # se arman recién al tocar cada botón (en un hilo aparte): editar ya no rehace los tres archivos cada vez
        pptx = lambda: _pptx(deck_json, imagenes, tema, logo, etiqueta, titulo)  # noqa: E731
        pdf = lambda: _pdf(deck_json, imagenes, tema, logo, etiqueta, titulo)  # noqa: E731
        docx = lambda: _docx(deck_json, tema, logo, titulo)  # noqa: E731
        c1.download_button("Descargar .pptx", pptx, f"{nombre}.pptx", type="primary", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        c2.download_button("Descargar .pdf", pdf, f"{nombre}.pdf", width="stretch", mime="application/pdf")
        c3.download_button("Descargar .docx", docx, f"{nombre}.docx", width="stretch",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        for a in gp.consistencia(json.loads(deck_json), corregir=False)[:3]:  # edición manual que desalineó la prosa
            st.caption(f"⚠ {a}")
        st.caption("El .pptx se abre y se edita en PowerPoint y Google Slides. Si la computadora no tiene Lato y "
                   "Source Serif 4 instaladas, el programa las reemplaza; el .pdf ya las trae.")
