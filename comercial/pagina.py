"""
Pestaña Comercial · Presentaciones: del texto en bruto a una presentación 16:9 con la identidad aprobada (brand_kit/).

Pensada para gente sin experiencia técnica, en tres pasos:
1. Pegar el texto (o subir un .docx), elegir cuántas diapositivas (5, 8, 10 o 12) y una de las tres plantillas
   (Editorial Institucional, Impacto Visual, Ejecutivo / Lectura Rápida), con vista previa real en cada tarjeta.
2. «Generar Presentación»: generador_presentaciones.generar_libre (IA por services/ai_client.py, perfil «comercial»)
   reparte el texto en exactamente esa cantidad de láminas; si ningún motor responde, arma un reparto local en orden.
3. Revisar cada lámina (vista previa y edición opcional) y descargar el PDF apaisado de 297 × 167 mm, el .pptx
   editable o el .docx (comercial/diapositivas.py).

La propuesta integral de 10 bloques con el catálogo de activos sigue disponible en «Opciones avanzadas».
"""
from __future__ import annotations

import base64
import json
import logging
import re
import unicodedata
import uuid

import streamlit as st

import generador_presentaciones as gp
from comercial import diapositivas as dz
from comercial import fondos
from services import ai_client

ESTETICAS = list(dz.TEMAS)  # editorial, impacto, ejecutivo
CAMPOS_TEXTO = ("layout", "volanta", "titulo", "enfasis", "texto", "puntos", "col1_titulo", "col1_texto",
                "col2_titulo", "col2_texto", "cifra", "kpis", "cita", "autor", "bloque", "filas", "encabezados",
                "etapas", "imagen_fondo")
SIN_IMAGEN = dz.SIN_FOTO  # layouts que ocupan todo el ancho
CAT = "pp_cat_"  # catálogo de activos: claves propias de session_state (no van en pp_deck)
N_DEFECTO = 8


def _deck() -> list[dict]:
    return st.session_state.setdefault("pp_deck", [])


def _sin_imagen(d: dict) -> str:
    return json.dumps({k: d.get(k) for k in CAMPOS_TEXTO}, ensure_ascii=False, sort_keys=True)


@st.cache_data(max_entries=300, show_spinner=False)
def _vista(slide_json: str, imagen: bytes | None, tema: str, n: int, total: int, logo: bytes | None,
           enfoques: bool) -> tuple[bytes, list[str]]:
    d = json.loads(slide_json)
    d["imagen"] = imagen
    els, avisos = dz.construir(d, tema, n, total, logo, False, enfoques)
    return dz.a_png(els, 0.5), avisos


def _paginas(deck_json: str, imagenes: tuple, tema: str, logo: bytes | None, enfoques: bool):
    deck = json.loads(deck_json)
    pags = []
    for i, (d, im) in enumerate(zip(deck, imagenes)):
        d["imagen"] = im
        pags.append(dz.construir(d, tema, i + 1, len(deck), logo, False, enfoques)[0])
    return pags


@st.cache_data(max_entries=6, show_spinner=False)
def _pptx(deck_json: str, imagenes: tuple, tema: str, logo: bytes | None, enfoques: bool, titulo: str) -> bytes:
    return dz.a_pptx(_paginas(deck_json, imagenes, tema, logo, enfoques), titulo)


@st.cache_data(max_entries=6, show_spinner=False)
def _pdf(deck_json: str, imagenes: tuple, tema: str, logo: bytes | None, enfoques: bool, titulo: str) -> bytes:
    return dz.a_pdf(_paginas(deck_json, imagenes, tema, logo, enfoques), titulo)


@st.cache_data(max_entries=6, show_spinner=False)
def _docx(deck_json: str, tema: str, logo: bytes | None, titulo: str) -> bytes:
    return dz.a_docx(json.loads(deck_json), tema, logo)


def _archivo(titulo: str) -> str:
    base = unicodedata.normalize("NFKD", titulo or "presentacion").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").lower()[:60]
    return f"presentacion_{base or 'ambito'}"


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
    d["imagen"], d["imagen_fondo"] = None, ""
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
    st.markdown("**Catálogo de activos Ámbito (opcional)**")
    if True:  # va dentro de «Opciones avanzadas»: sin otro desplegable adentro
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


# ---------------------------------------------------------------- tarjetas de plantilla (vista previa real)

_MUESTRA = {
    "portada": dict(layout="portada", volanta="Propuesta comercial", titulo="Una conversación", enfasis="que llega lejos."),
    "editorial": dict(layout="contenido_bullets", volanta="Objetivo", titulo="Posicionar la marca",
                      enfasis="frente a quienes deciden.", puntos=["Contenido de valor para decisores",
                                                                    "Presencia en la agenda económica",
                                                                    "Informes mensuales de resultados"]),
    "impacto": dict(layout="datos", volanta="Audiencia", titulo="La comunidad", enfasis="en números.",
                    kpis=[{"cifra": "8,4 M", "texto": "usuarios únicos"}, {"cifra": "73 M", "texto": "páginas vistas"}]),
    "ejecutivo": dict(layout="contenido_bullets", volanta="Resumen", titulo="En 30 segundos",
                      puntos=["Objetivo claro", "Formatos y alcance", "Cronograma", "Inversión"]),
    "cierre": dict(layout="cierre", titulo="Gracias.", enfasis="Conversemos."),
}


@st.cache_data(show_spinner=False, max_entries=8)
def _miniaturas(tema: str) -> tuple[str, str, str]:
    """Tres láminas de muestra dibujadas con el mismo motor que la descarga (logos y tramas reales del kit), en JPEG
    livianos para la tarjeta."""
    import io

    from PIL import Image

    sal = []
    for clave, escala in (("portada", 0.17), (tema, 0.1), ("cierre", 0.1)):
        els, _ = dz.construir(dict(_MUESTRA[clave]), tema, 1, 3)
        im = Image.open(io.BytesIO(dz.a_png(els, escala))).convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=84, optimize=True)
        sal.append("data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode())
    return tuple(sal)


def _elegir_tema(clave: str) -> None:
    st.session_state["pp_estetica"] = clave


def _tarjetas() -> str:
    s = st.session_state
    s["pp_estetica"] = dz.clave_tema(s.get("pp_estetica"))  # pedidos viejos o de Julito con otra estética
    elegido = s["pp_estetica"]
    st.markdown('<div class="amb-pp-paso"><span>2</span>Elegí el estilo</div>', unsafe_allow_html=True)
    for col, (clave, T) in zip(st.columns(3, gap="medium"), dz.TEMAS.items()):
        a, b, c = _miniaturas(clave)
        activo = clave == elegido
        with col.container(key=f"pp_tpl_{clave}"):
            st.markdown(
                f'<div class="amb-pp-tpl{" on" if activo else ""}">'
                f'<div class="amb-pp-tiras"><img src="{a}" alt=""><img src="{b}" alt=""><img src="{c}" alt=""></div>'
                f'<div class="amb-pp-tpl-cab"><b>{T["nombre"]}</b><span class="amb-pp-check">'
                f'{"Elegida" if activo else "Elegir"}</span></div>'
                f'<p>{T["desc"]}</p><span class="amb-pp-para">Ideal para: {T["para"].lower()}</span></div>',
                unsafe_allow_html=True)
            st.button(T["nombre"], key=f"pp_tpl_btn_{clave}", on_click=_elegir_tema, args=(clave,), width="stretch")
    return elegido


# ---------------------------------------------------------------- pantalla

ETAPAS = ((10, "Leyendo el texto…"), (35, "Ordenando las ideas…"), (65, "Repartiendo en diapositivas…"),
          (89, "Aplicando la plantilla…"))


def _generar_con_progreso(brief: str, tema: str, n: int, integral: bool) -> str | None:
    """Genera la presentación mostrando una barra 1 % → 100 %. La IA corre en un hilo aparte (sin tocar Streamlit)
    y la barra avanza mientras espera; al volver, deja calientes las vistas previas (etapa real del 90 %).
    Devuelve el aviso para la persona si algo falló o salió distinto de lo pedido."""
    import math
    import threading
    import time

    res: dict = {}
    densidad = st.session_state.get("pp_densidad", "Estándar")
    fondos_ia = bool(st.session_state.get("pp_fondos_ia"))
    catalogo = _catalogo()

    def trabajo() -> None:
        espera = lambda: res.__setitem__("espera", True)  # noqa: E731
        etapa = lambda e: res.__setitem__("etapa", e)  # noqa: E731
        try:
            if integral:
                res["deck"] = gp.generar(brief, densidad, dz.TEMAS[tema]["nombre"], catalogo=catalogo,
                                         max_slides=n, on_espera=espera, on_etapa=etapa)
            else:
                res["deck"], res["aviso"] = gp.generar_libre(brief, n, tema, on_espera=espera, on_etapa=etapa)
            if fondos_ia:
                res["fase"] = "fondos"
                res["aviso_fondos"] = fondos.sumar(res["deck"], brief)
        except Exception as e:  # se informa abajo, en el hilo de la página
            res["error"] = e

    barra = st.progress(1, text="1% · Leyendo el texto…")
    hilo = threading.Thread(target=trabajo, daemon=True)
    hilo.start()
    t0, pct = time.time(), 1
    while hilo.is_alive():
        hilo.join(0.3)
        t = time.time() - t0
        meta = 89 if res.get("etapa") else 1 + int(86 * (1 - math.exp(-t / 22)))  # nunca llega sola al 90 %
        pct = max(pct, min(meta, 89))
        etapa = next(txt for tope, txt in ETAPAS if pct <= tope)
        if res.get("fase") == "fondos":
            etapa = "Creando los fondos editoriales…"
        if res.get("espera"):
            etapa += " El motor principal está saturado: seguimos con el de respaldo."
        barra.progress(pct, text=f"{pct}% · {etapa}")
    if "error" in res:
        barra.empty()
        e = res["error"]
        if isinstance(e, gp.ErrorGenerador):  # el texto es muy corto: el mensaje es para la persona
            return str(e)
        logging.error("Comercial: no se pudo generar la presentación", exc_info=e)
        return ai_client.MENSAJE_FALLA
    deck = res["deck"]
    st.session_state.pp_deck = deck
    archivo_logo = st.session_state.get("pp_logo")
    logo = archivo_logo.getvalue() if archivo_logo is not None else None
    for i, d in enumerate(deck):  # 90 % → 99 %: las vistas previas quedan en caché y la página aparece de inmediato
        pct = 90 + int(9 * i / max(len(deck), 1))
        barra.progress(pct, text=f"{pct}% · Dibujando la diapositiva {i + 1} de {len(deck)}…")
        try:
            _vista(_sin_imagen(d), d.get("imagen") if d.get("layout") not in SIN_IMAGEN else None, tema, i + 1,
                   len(deck), logo, bool(st.session_state.get("pp_enfoques")))
        except Exception:  # la vista se vuelve a intentar al dibujar el editor
            logging.exception("Comercial: no se pudo adelantar la vista previa")
    barra.progress(100, text=f"100% · ¡Listo! {len(deck)} diapositivas en {time.time() - t0:.0f} s.")
    st.session_state["pp_aviso_fondos"] = res.get("aviso_fondos")
    return res.get("aviso") or None


def _cambio_fondos() -> None:
    """Al apagar: saca los fondos ya puestos. Al prender con una presentación armada: los pide en la próxima pasada
    (con su barra de espera), sin volver a generar el texto."""
    s = st.session_state
    if s.get("pp_fondos_ia"):
        s["pp_fondos_pend"] = bool(_deck())
    else:
        fondos.quitar(_deck())
        s["pp_fondos_pend"] = False
        s["pp_aviso_fondos"] = None


def _interruptores() -> None:
    s = st.session_state
    s.setdefault("pp_enfoques", False)
    s.setdefault("pp_fondos_ia", False)
    with st.container(key="pp_switches"):
        c1, c2 = st.columns(2, gap="medium")
        with c1, st.container(border=True, key="pp_sw_enf"):
            st.toggle("¿Incluir logo de Enfoques?", key="pp_enfoques")
            st.caption("Sí: va junto a «ámbito» en la portada, el cierre y el pie de cada diapositiva. "
                       "No: solo la marca Ámbito, para presentaciones generales.")
        with c2, st.container(border=True, key="pp_sw_ia"):
            st.toggle("Sumar fondos/imágenes editoriales sutiles (IA)", key="pp_fondos_ia", on_change=_cambio_fondos)
            st.caption("Dos fondos abstractos acordes al tema (portada y una diapositiva clave), en duotono cobalto "
                       "con velo: el texto se sigue leyendo perfecto.")
            if s.get("pp_aviso_fondos") and s.get("pp_fondos_ia"):
                st.caption(f":material/info: {s['pp_aviso_fondos']}")


def _formulario() -> None:
    s = st.session_state
    with st.container(border=True, key="pp_form"):
        st.markdown('<div class="amb-pp-paso"><span>1</span>Pegá el texto</div>', unsafe_allow_html=True)
        st.text_area("Pegá acá el texto en bruto o la info de la propuesta/reporte", key="pp_brief", height=240,
                     placeholder="Por ejemplo: cliente, objetivo, qué se propone, cifras, plazos, inversión y "
                                 "contacto. No hace falta ordenarlo: la presentación lo reparte sola.")
        c1, c2 = st.columns([1.1, 1], gap="large")
        with c1:
            if s.get("pp_n_slides") not in gp.CANTIDADES:
                s["pp_n_slides"] = N_DEFECTO
            st.segmented_control("¿Cuántas diapositivas?", list(gp.CANTIDADES), key="pp_n_slides",
                                 format_func=lambda n: f"{n} diapositivas",
                                 help="Cuenta la portada y el cierre. El texto se reparte justo en esa cantidad.")
        with c2:
            st.file_uploader("…o subí un .docx", type=["docx"], key="pp_docx")
        tema = _tarjetas()
        _interruptores()
        with st.expander("Opciones avanzadas (opcional)", expanded=False):
            st.file_uploader("Logo del cliente", type=["png", "jpg", "jpeg", "webp"], key="pp_logo",
                             help="Va en la portada y en el cierre, sobre una tarjeta blanca. Mejor PNG sin fondo.")
            st.checkbox("Armar como propuesta integral de Ámbito (10 bloques con el catálogo de activos)",
                        key="pp_integral", help="Objetivo, concepto, contenidos, público, cronograma, roles, medición, "
                                                "valor y tabla de entregables calculada con el catálogo. Mínimo 6 "
                                                "diapositivas.")
            if s.get("pp_integral"):
                s.setdefault("pp_densidad", "Estándar")
                st.radio("Densidad", list(gp.DENSIDADES), horizontal=True, key="pp_densidad")
                _catalogo_activos()
        b1, b2, _ = st.columns([1.3, 1, 2])
        generar = b1.button("Generar Presentación", type="primary", width="stretch", key="pp_generar",
                            icon=":material/auto_awesome:")
        blanco = b2.button("Empezar en blanco", width="stretch", key="pp_blanco")
    if blanco:
        s.pp_deck = gp.en_blanco()
    if s.get("pp_fondos_pend") and _deck() and not generar:
        s["pp_fondos_pend"] = False
        with st.spinner("Creando los fondos editoriales…"):
            s["pp_aviso_fondos"] = fondos.sumar(_deck(), s.get("pp_brief", ""))
        st.rerun()
    if generar:
        brief = s.get("pp_brief", "")
        archivo = s.get("pp_docx")
        if archivo is not None:
            try:
                brief = (brief + "\n\n" + gp.texto_de_docx(archivo.getvalue())).strip()
            except Exception:
                logging.exception("Comercial: no se pudo leer el .docx")
                st.warning("No pudimos leer ese .docx. Probá guardarlo de nuevo en Word o pegá el texto.")
                return
        n = s.get("pp_n_slides") if s.get("pp_n_slides") in gp.CANTIDADES else N_DEFECTO
        aviso = _generar_con_progreso(brief, tema, n, bool(s.get("pp_integral")))
        if aviso:
            st.warning(aviso)


def _editor_tabla(d: dict, k: str) -> None:
    """Tabla de dos columnas: encabezados y filas editables (texto libre en las dos)."""
    enc = list(d.get("encabezados") or []) + ["", ""]
    c1, c2 = st.columns(2)
    e1 = c1.text_input("Encabezado 1", enc[0] or "Formato", key=k + "enc1")
    e2 = c2.text_input("Encabezado 2", enc[1] or "Cantidad", key=k + "enc2")
    d["encabezados"] = [e1.strip(), e2.strip()]
    v = d.get("filas_v", 0)
    datos = [{"Columna 1": str(f[0]), "Columna 2": str(f[1])}
             for f in (d.get("filas") or []) if isinstance(f, (list, tuple)) and len(f) >= 2]
    editado = st.data_editor(datos, key=k + f"tabla{v}", num_rows="dynamic", hide_index=True, width="stretch",
                             column_config={"Columna 1": st.column_config.TextColumn(e1 or "Columna 1", required=True),
                                            "Columna 2": st.column_config.TextColumn(e2 or "Columna 2")})
    registros = editado.to_dict("records") if hasattr(editado, "to_dict") else list(editado)
    filas = []
    for r in registros:
        a, b = str(r.get("Columna 1") or "").strip(), str(r.get("Columna 2") or "").strip()
        if a and a.lower() != "nan":
            filas.append([a, "" if b.lower() == "nan" else b])
    d["filas"] = filas
    if d.get("bloque") == 9:  # tabla de entregables de la propuesta integral
        st.button("Recalcular desde el catálogo", key=k + "recalcula", on_click=_recalcular)
        aviso = st.session_state.pop("pp_aviso_calculo", None)
        if aviso:
            st.caption(aviso)


def _editor_kpis(d: dict, k: str) -> None:
    actual = "\n".join(f"{x.get('cifra', '')} | {x.get('texto', '')}" for x in d.get("kpis") or [] if isinstance(x, dict))
    txt = st.text_area("Cifras (una por renglón: cifra | qué significa)", actual, key=k + "kpis", height=120,
                       help="Hasta 4. Ejemplo: 8,4 M | usuarios únicos por mes")
    kpis = []
    for linea in txt.split("\n"):
        if linea.strip():
            cifra, _, lectura = linea.partition("|")
            kpis.append({"cifra": cifra.strip(), "texto": lectura.strip()})
    d["kpis"] = kpis[:4]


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


def _editor(i: int, d: dict, total: int, tema: str, logo: bytes | None) -> None:
    k = f"pp_{d['id']}_"
    with st.container(border=True, key=f"pp_lam_{d['id']}"):
        izq, der = st.columns([1.5, 1], gap="medium")
        with der:
            cab = st.columns([2.4, 1, 1, 1, 1])
            cab[0].markdown(f'<div class="amb-pp-num">Diapositiva {i + 1} de {total}</div>', unsafe_allow_html=True)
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
            if d.get("bloque") in gp.NOMBRES_BLOQUE:
                st.caption(f"Bloque {d['bloque']} · {gp.NOMBRES_BLOQUE[d['bloque']]}")
            st.caption(gp.NOMBRES_LAYOUT.get(d.get("layout"), ""))
            with st.expander("Editar esta diapositiva", expanded=False):
                lay = d["layout"] if d.get("layout") in gp.LAYOUTS else "contenido_bullets"
                d["layout"] = st.selectbox("Diseño", gp.LAYOUTS, index=gp.LAYOUTS.index(lay),
                                           format_func=gp.NOMBRES_LAYOUT.get, key=k + "layout")
                lay = d["layout"]
                d["volanta"] = st.text_input("Volanta", d.get("volanta", ""), key=k + "volanta")
                if lay != "cita":
                    d["titulo"] = st.text_area("Título", d.get("titulo", ""), key=k + "titulo", height=68)
                    d["enfasis"] = st.text_input("Segunda parte del título (en cursiva)", d.get("enfasis", ""),
                                                 key=k + "enfasis")
                if lay == "portada":
                    d["texto"] = st.text_area("Bajada", d.get("texto", ""), key=k + "texto", height=80)
                elif lay == "contenido_bullets":
                    d["texto"] = st.text_area("Introducción (opcional)", d.get("texto", ""), key=k + "texto",
                                              height=68)
                    puntos = st.text_area("Puntos (uno por renglón)", "\n".join(d.get("puntos") or []),
                                          key=k + "puntos", height=140)
                    d["puntos"] = [p.strip() for p in puntos.split("\n") if p.strip()]
                elif lay == "dos_columnas":
                    c1, c2 = st.columns(2)
                    d["col1_titulo"] = c1.text_input("Columna 1 · título", d.get("col1_titulo", ""), key=k + "c1t")
                    d["col1_texto"] = c1.text_area("Columna 1 · texto", d.get("col1_texto", ""), key=k + "c1x",
                                                   height=120)
                    d["col2_titulo"] = c2.text_input("Columna 2 · título", d.get("col2_titulo", ""), key=k + "c2t")
                    d["col2_texto"] = c2.text_area("Columna 2 · texto", d.get("col2_texto", ""), key=k + "c2x",
                                                   height=120)
                elif lay == "dato_destacado":
                    d["cifra"] = st.text_input("Cifra", d.get("cifra", ""), key=k + "cifra")
                    d["texto"] = st.text_area("Qué significa", d.get("texto", ""), key=k + "texto", height=80)
                elif lay == "datos":
                    d["texto"] = st.text_area("Introducción (opcional)", d.get("texto", ""), key=k + "texto",
                                              height=68)
                    _editor_kpis(d, k)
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
                    sub = st.file_uploader("Imagen de apoyo (opcional, va en blanco y negro o duotono)",
                                           type=["png", "jpg", "jpeg", "webp"], key=k + f"img{d.get('img_v', 0)}")
                    if sub is not None:
                        d["imagen"], d["imagen_fondo"] = sub.getvalue(), ""  # la propia pisa el fondo
                    if d.get("imagen"):
                        st.button("Quitar imagen", key=k + "sinimg", on_click=_quitar_imagen, args=(d,))
        with izq:
            png, avisos = _vista(_sin_imagen(d), d.get("imagen") if d.get("layout") not in SIN_IMAGEN else None, tema,
                                 i + 1, total, logo, bool(st.session_state.get("pp_enfoques")))
            st.image(png, width="stretch")
            for a in avisos:
                st.caption(f"⚠ {a}")


LANDING_RUTA = "/ambito/enfoques-2027"
PILOTO_RUTA = "/ambito/enfoques-piloto/"

# copiar el link desde la tarjeta: un solo manejador en la página (la tarjeta va en el DOM de la app, sin iframe)
COPIAR_JS = """<script>(function(){const P=window.parent,D=P.document;if(D.getElementById('amb-copiar-js'))return;
const m=D.createElement('meta');m.id='amb-copiar-js';D.head.appendChild(m);
function aviso(t){let e=D.getElementById('amb-toast-copia');if(!e){e=D.createElement('div');e.id='amb-toast-copia';
e.setAttribute('role','status');e.setAttribute('aria-live','polite');D.body.appendChild(e)}e.textContent=t;e.classList.add('on');
clearTimeout(P.ambToastT);P.ambToastT=setTimeout(function(){e.classList.remove('on')},2400)}
function viejo(u){const t=D.createElement('textarea');t.value=u;t.style.position='fixed';t.style.opacity='0';D.body.appendChild(t);
t.select();try{D.execCommand('copy');aviso('Link copiado')}catch(x){aviso('No se pudo copiar: '+u)}t.remove()}
D.addEventListener('click',function(ev){const b=ev.target.closest('[data-amb-copiar]');if(!b)return;ev.preventDefault();
const u=b.getAttribute('data-amb-copiar');if(P.navigator.clipboard&&P.isSecureContext){P.navigator.clipboard.writeText(u)
.then(function(){aviso('Link copiado')},function(){viejo(u)})}else viejo(u)})})();</script>"""


def _landing_enfoques() -> None:
    """Acceso a la landing pública de Enfoques 2027 (servidor.py la sirve en /ambito/enfoques-2027, sin login):
    una tarjeta protagonista que la abre en otra pestaña y copia el link para compartir."""
    import html as h

    import streamlit.components.v1 as components
    from agenda_editorial.pagina import _base_url

    url = f"{_base_url()}{LANDING_RUTA}"
    a = h.escape(url, quote=True)
    st.html(f"""<div class="amb-lp">
  <div class="amb-lp-curvas" aria-hidden="true"><i class="c1"></i><i class="c2"></i><i class="pt"></i></div>
  <div class="amb-lp-grid">
    <div class="amb-lp-texto">
      <a class="amb-lp-marca" href="{a}" target="_blank" rel="noopener" title="Abrir Enfoques 2027 en una pestaña nueva">
        <img class="logo" src="{LANDING_RUTA}/logo_enfoques_blanco.png" alt="Enfoques" width="208" height="24">
        <span class="anio">2027</span>
      </a>
      <p class="amb-lp-tit">El futuro no tiene un solo <span class="brand-enfoque">enfoque</span>. <em>Por eso, los reunimos.</em></p>
      <ul class="amb-lp-chips"><li>10 encuentros 2027</li><li>Recorrido Antes / Durante / Después</li><li>Propuesta comercial interactiva</li></ul>
    </div>
    <div class="amb-lp-acciones">
      <a class="amb-lp-btn pri" href="{a}" target="_blank" rel="noopener">Abrir experiencia completa <span aria-hidden="true">↗</span></a>
      <button type="button" class="amb-lp-btn sec" data-amb-copiar="{a}"
        title="Las consultas todavía no tienen formulario: el botón «Consultar» de la landing le arma al empresario un mensaje para su ejecutivo de cuenta.">Copiar link para compartir</button>
      <span class="amb-lp-nota">Se abre sin iniciar sesión, en celular o notebook.</span>
    </div>
  </div>
</div>""")
    # tarjeta hermana: el piloto periodístico (CMS y publicidad) para revisar con Sistemas
    pu = h.escape(f"{_base_url()}{PILOTO_RUTA}", quote=True)
    feed = h.escape(f"{_base_url()}{PILOTO_RUTA}enfoques_cms_mock.json", quote=True)
    st.html(f"""<div class="amb-lp amb-lp-piloto">
  <div class="amb-lp-wire" aria-hidden="true"><i class="cab"></i><i class="nota"></i><i class="lat"></i><i class="ad"></i><i class="ad2"></i></div>
  <div class="amb-lp-grid">
    <div class="amb-lp-texto">
      <span class="amb-lp-volanta">Piloto editorial · Sistemas &amp; CMS</span>
      <p class="amb-lp-tit">La sección <span class="brand-enfoque">Enfoques</span> dentro de ambito.com</p>
      <p class="amb-lp-bajada">Vista previa periodística con los espacios de publicidad y los campos del CMS marcados, para revisar con Sistemas.</p>
    </div>
    <div class="amb-lp-acciones">
      <a class="amb-lp-btn pri" href="{pu}" target="_blank" rel="noopener">Abrir Piloto Editorial <span aria-hidden="true">↗</span></a>
      <div class="amb-lp-par">
        <button type="button" class="amb-lp-btn sec" data-amb-copiar="{pu}">Copiar link del piloto</button>
        <a class="amb-lp-btn sec" href="{feed}" target="_blank" rel="noopener">Ver feed JSON (CMS)</a>
      </div>
    </div>
  </div>
</div>""")
    with st.container(key="amb_scripts_comercial"):
        components.html(COPIAR_JS, height=0)


def mostrar() -> None:
    import iconos

    modos = ["Presentación", "Documento Oficial (Word)", "Landing Enfoques 2027"]
    if st.session_state.get("com_modo") not in modos:
        st.session_state["com_modo"] = modos[0]
    doc = st.session_state["com_modo"] == modos[1]
    landing = st.session_state["com_modo"] == modos[2]
    titulo, ayuda = (("Landing Enfoques 2027", "Mostrala en una reunión o compartí el link con la empresa") if landing
                     else ("Documento oficial", "Pegá el texto y descargá el Word membretado") if doc
                     else ("Presentaciones", "Pegá el texto, elegí el estilo y descargá el PDF"))
    st.markdown(iconos.barra("Comercial · " + titulo, ayuda, "comercial"), unsafe_allow_html=True)
    st.segmented_control("¿Qué querés armar?", modos, key="com_modo", label_visibility="collapsed",
                         format_func=lambda m: {"Presentación": ":material/slideshow: Presentación",
                                                "Documento Oficial (Word)": ":material/description: Documento Oficial (Word)",
                                                "Landing Enfoques 2027": ":material/language: Landing Enfoques 2027"}[m])
    if landing:
        _landing_enfoques()
        return
    if doc:
        from comercial import documento

        documento.mostrar()
        return
    _formulario()
    deck = _deck()
    if not deck:
        st.markdown(
            '<div class="amb-vacio-bloque"><div class="ico" aria-hidden="true">16:9</div><div>'
            '<h4>Todavía no hay una presentación</h4>'
            '<p>Pegá el texto, elegí cuántas diapositivas y el estilo, y tocá <b>Generar Presentación</b>.</p>'
            '<ol><li>El texto se reparte solo en la cantidad elegida, sin cortes ni desbordes.</li>'
            '<li>Revisás cada diapositiva en pantalla y, si querés, la editás.</li>'
            '<li>Descargás el PDF listo para imprimir o mandar por mail.</li></ol></div></div>',
            unsafe_allow_html=True)
        return

    tema = dz.clave_tema(st.session_state.get("pp_estetica"))
    archivo_logo = st.session_state.get("pp_logo")
    logo = archivo_logo.getvalue() if archivo_logo is not None else None

    zona_descargas = st.container()
    st.markdown(f'<div class="amb-pp-paso"><span>3</span>Revisá la presentación · {len(deck)} diapositivas · '
                f'{dz.TEMAS[tema]["nombre"]}</div>', unsafe_allow_html=True)
    for i, d in enumerate(list(deck)):
        _editor(i, d, len(deck), tema, logo)

    # descargas: se arman con lo que está en pantalla (las ediciones de arriba ya están aplicadas)
    deck = _deck()
    deck_json = json.dumps([{k: d.get(k) for k in CAMPOS_TEXTO} for d in deck], ensure_ascii=False)
    enf = bool(st.session_state.get("pp_enfoques"))
    imagenes = tuple(d.get("imagen") for d in deck)
    titulo = next((d.get("titulo") for d in deck if d.get("layout") == "portada" and d.get("titulo")), "Presentación")
    nombre = _archivo(titulo)
    with zona_descargas.container(border=True, key="pp_descargas"):
        st.markdown('<div class="amb-pp-listo"><b>Tu presentación está lista</b><span>PDF apaisado 16:9 de 297 × 167 mm, '
                    'con fondos y links clicables. También en PowerPoint editable o Word.</span></div>',
                    unsafe_allow_html=True)
        c1, c2, c3, _ = st.columns([1.3, 1, 1, 1])
        # se arman recién al tocar cada botón (en un hilo aparte): editar no rehace los tres archivos cada vez
        pdf = lambda: _pdf(deck_json, imagenes, tema, logo, enf, titulo)  # noqa: E731
        pptx = lambda: _pptx(deck_json, imagenes, tema, logo, enf, titulo)  # noqa: E731
        docx = lambda: _docx(deck_json, tema, logo, titulo)  # noqa: E731
        c1.download_button("Descargar PDF", pdf, f"{nombre}.pdf", type="primary", width="stretch",
                           mime="application/pdf", icon=":material/picture_as_pdf:", key="pp_dl_pdf")
        c2.download_button("PowerPoint (.pptx)", pptx, f"{nombre}.pptx", width="stretch", key="pp_dl_pptx",
                           mime="application/vnd.openxmlformats-officedocument.presentationml.presentation")
        c3.download_button("Word (.docx)", docx, f"{nombre}.docx", width="stretch", key="pp_dl_docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        if any(d.get("bloque") is not None for d in deck):  # propuesta integral: números de la prosa vs. tabla
            for a in gp.consistencia(json.loads(deck_json), corregir=False)[:3]:
                st.caption(f"⚠ {a}")
