"""Cerebro Editorial (Marfeel Compass): qué notas empujar en redes, cuáles llevar a video y cuáles frenar.

Fuente online (API de Marfeel, configurada en el Panel Admin) o respaldo (pegar el reporte o subir .csv/.xlsx).
Criterios editables y guardados para todo el equipo. Cada recomendación se manda en un clic a Contenidos (con título
y ángulo precargados) o a la Planilla del área que corresponda, siempre como pieza nueva (no pisa nada).
"""
from __future__ import annotations

import html
import logging
import time
import uuid

import streamlit as st

from services import marfeel

TEMA_POR_RUTA = {"economia": "Economía", "politica": "Política", "mundo": "Mundo", "finanzas": "Tu bolsillo",
                 "negocios": "Economía", "cultura": "Cultura", "espectaculos": "Cultura"}
AREAS = {"redes": ":material/share: Redes", "audiovisual": ":material/movie: Audiovisual", "redaccion": ":material/edit_note: Redacción"}
FORMATO_AREA = {"redes": "CARRUSEL", "audiovisual": "REEL", "redaccion": "WEB"}


@st.cache_data(ttl=300, show_spinner=False)
def _online(_marca: int) -> list[dict]:
    """Sincronización automática: se vuelve a pedir a Marfeel cada 5 minutos como mucho."""
    return marfeel.traer()


def _tema(nota: dict) -> str:
    partes = [p for p in nota["url"].lower().split("/") if p]
    for p in partes[1:3] if len(partes) > 1 else []:
        if p in TEMA_POR_RUTA:
            return TEMA_POR_RUTA[p]
    return "Último momento"


def _a_contenidos(nota: dict, categoria: str) -> None:
    s = st.session_state
    s["contenido_prefill"] = {"nonce": uuid.uuid4().hex, "plantilla": "redes", "tema": _tema(nota),
                              "formato": "CARRUSEL" if categoria == "empujar" else "PLACA", "url": nota["url"],
                              "textos": {"cin2": "", "tit": nota["titulo"], "baj": nota.get("angulo", "")}}
    s["contenidos_herramienta"] = "General redes (piloto)"
    destino = (s.get("amb_paginas") or {}).get("contenidos")
    if destino is None:
        st.warning("No tenés habilitada la sección Contenidos.")
        return
    st.switch_page(destino)


def _a_planilla(nota: dict, area: str, categoria: str) -> None:
    from planilla import datos

    notas = "\n".join(x for x in (f"Cerebro Editorial · {marfeel.CATEGORIAS[categoria][0]}", nota.get("motivo", ""),
                                  f"Ángulo: {nota['angulo']}" if nota.get("angulo") else "", nota["url"]) if x)
    try:
        id_pieza = datos.agregar_pieza(FORMATO_AREA[area], nota["titulo"][:120], notas, estado=1, area=area)
    except Exception as e:
        logging.exception("Cerebro: no se pudo crear la tarea en la Planilla")
        st.error(f"No se pudo crear la tarea: {e}")
        return
    st.toast(f"Tarea {id_pieza} creada en Planillas · {AREAS[area]} (En edición).")


def _tarjeta(nota: dict, categoria: str, i: int, con_contenidos: bool, con_planilla: bool) -> None:
    with st.container(border=True):
        izq, der = st.columns([3, 1.25], vertical_alignment="center")
        with izq:
            titulo = html.escape(nota["titulo"])
            enlace = f'<a href="{html.escape(nota["url"])}" target="_blank" rel="noopener">{titulo}</a>' if nota["url"] else titulo
            datos = [f"{nota['pv']:,.0f} pv".replace(",", ".")]
            if nota["et"] is not None:
                datos.append(f"{nota['et']:.0f} s de lectura")
            if nota["edad_h"] is not None:
                datos.append(f"hace {nota['edad_h']:.1f} h" if nota["edad_h"] < 48 else f"hace {nota['edad_h'] / 24:.0f} días")
            if nota["social"] is not None:
                datos.append(f"{nota['social']:.0f} % desde redes")
            st.markdown(f'<div class="amb-cer-tit">{enlace}</div><div class="amb-cer-met">{" · ".join(datos)}</div>'
                        f'<div class="amb-cer-mot">{html.escape(nota.get("motivo", ""))}</div>', unsafe_allow_html=True)
            if nota.get("angulo"):
                st.caption(f"Ángulo sugerido: {nota['angulo']}")
        with der:
            if categoria == "frenar":
                st.caption("No invertir tiempo de producción en esta nota.")
                return
            k = f"cer_{categoria}_{i}"
            if con_contenidos and st.button("Armar pieza en Contenidos", icon=":material/palette:", key=k + "_c", width="stretch"):
                _a_contenidos(nota, categoria)
            if con_planilla:
                with st.popover("Enviar a Planilla", icon=":material/table_chart:", width="stretch"):
                    defecto = marfeel.CATEGORIAS[categoria][1] or "redes"
                    area = st.radio("Área", list(AREAS), index=list(AREAS).index(defecto), format_func=AREAS.get,
                                    key=k + "_area", horizontal=True)
                    st.caption("Se crea como pieza nueva en «En edición»: no toca ninguna otra.")
                    if st.button("Crear tarea", key=k + "_p", type="primary", width="stretch"):
                        _a_planilla(nota, area, categoria)


def _criterios(usuario: dict | None) -> dict:
    c = marfeel.criterios()
    with st.expander("Criterios de Ámbito (editables, para todo el equipo)", icon=":material/tune:"):
        st.caption("Cambian cómo se clasifican las notas. Se guardan en la base del equipo.")
        a, b, d = st.columns(3)
        with a:
            st.markdown(":material/local_fire_department: **Empujar YA**")
            reciente = st.number_input("Publicada hace menos de (h)", 1.0, 48.0, float(c["reciente_h"]), 0.5, key="cer_rec")
            et_emp = st.number_input("Lectura mayor a (s)", 5.0, 600.0, float(c["et_empujar"]), 1.0, key="cer_etemp")
            prom = st.number_input("Promedio del diario (s)", 5.0, 600.0, float(c["et_promedio"]), 1.0, key="cer_prom")
            soc = st.number_input("Distribución en redes menor a (%)", 0.0, 100.0, float(c["social_bajo"]), 1.0, key="cer_soc")
        with b:
            st.markdown(":material/movie: **Video / Reel**")
            pv_v = st.number_input("Páginas vistas mayores a", 0.0, 10_000_000.0, float(c["pv_video"]), 1000.0, key="cer_pvv")
            et_v = st.number_input("Lectura sostenida mayor a (s)", 5.0, 600.0, float(c["et_video"]), 1.0, key="cer_etv")
            st.markdown(":material/do_not_disturb_on: **Frenar**")
            et_f = st.number_input("Lectura menor a (s)", 1.0, 120.0, float(c["et_frenar"]), 1.0, key="cer_etf")
            caida = st.number_input("Caída de (%)", -100.0, 0.0, float(c["caida_pct"]), 5.0, key="cer_caida")
        with d:
            st.markdown(":material/volume_off: **Ruido**")
            pico = st.number_input("Mostrar igual si supera (pv)", 0.0, 10_000_000.0, float(c["pico_ruido_pv"]), 5000.0,
                                   key="cer_pico")
            ruido = st.text_area("Palabras de ruido (separadas por coma)", c["ruido"], height=120, key="cer_ruido",
                                 help="Notas de servicio que no son decisión editorial: Home, Dólar, Riesgo País…")
        nuevo = {"reciente_h": reciente, "et_empujar": et_emp, "et_promedio": prom, "social_bajo": soc, "pv_video": pv_v,
                 "et_video": et_v, "et_frenar": et_f, "caida_pct": caida, "pico_ruido_pv": pico, "ruido": ruido}
        g, f, _ = st.columns([1, 1, 2])
        if g.button("Guardar criterios", icon=":material/save:", key="cer_guardar", type="primary"):
            marfeel.guardar_criterios(nuevo, str((usuario or {}).get("nombre") or (usuario or {}).get("email") or ""))
            st.toast("Criterios guardados para todo el equipo.")
        if f.button("Volver a los de fábrica", key="cer_fabrica"):
            marfeel.guardar_criterios(dict(marfeel.CRITERIOS_DEFECTO), str((usuario or {}).get("nombre") or ""))
            for k in list(st.session_state):
                if k.startswith("cer_") and k not in ("cer_notas", "cer_fuente"):
                    st.session_state.pop(k, None)
            st.rerun()
        return nuevo  # lo que está en pantalla (guardado o no) es lo que se aplica ahora


def _analizar(fuente: str, cargar) -> None:
    """Corre la carga y la clasificación con una barra 1 % → 100 % por etapas."""
    barra = st.progress(1, text="1% · Conectando con la fuente…")
    t0 = time.time()
    try:
        barra.progress(10, text="10% · Leyendo las notas…")
        notas = cargar()
        barra.progress(60, text=f"60% · {len(notas)} notas leídas · filtrando el ruido…")
        st.session_state["cer_notas"], st.session_state["cer_fuente"] = notas, fuente
        try:  # foto chica del Radar para que el Oráculo calibre con datos reales del diario
            marfeel.guardar_contexto(notas, fuente)
        except Exception:
            logging.warning("Cerebro: no se pudo guardar el contexto para el Oráculo", exc_info=True)
        barra.progress(85, text="85% · Clasificando con los criterios de Ámbito…")
        barra.progress(100, text=f"100% · ¡Listo! {len(notas)} notas analizadas en {time.time() - t0:.1f} s.")
    except marfeel.ErrorMarfeel as e:
        barra.empty()
        st.error(str(e))
    except Exception as e:
        barra.empty()
        logging.exception("Cerebro: no se pudo leer el reporte")
        st.error(f"No se pudo leer el reporte ({type(e).__name__}). Revisá que tenga encabezados como Título, URL, "
                 "Page Views y Engagement Time.")


def mostrar(usuario: dict | None) -> None:
    radar, oraculo = st.tabs([":material/analytics: Radar Marfeel Compass",
                              ":material/auto_awesome: Oráculo de Piezas y Notas (con aprendizaje)"])
    with radar:
        try:
            _radar(usuario)
        except Exception:  # un problema del Radar nunca tumba el resto de la app
            logging.exception("Cerebro: falló el Radar")
            st.error("El Radar tuvo un problema y no pudo mostrarse. Probá de nuevo en un momento.")
    with oraculo:
        from cerebro import oraculo as orac

        try:
            orac.mostrar(usuario)
        except Exception:
            logging.exception("Cerebro: falló el Oráculo")
            st.error("El Oráculo tuvo un problema y no pudo mostrarse. Probá de nuevo en un momento.")


def _radar(usuario: dict | None) -> None:
    from services import auth_manager as am

    st.markdown('<span class="amb-carga-ia" hidden data-btn="Analizar reporte|Traer datos" data-msgs="Conectando con Marfeel…|Leyendo las notas…|'
                'Filtrando el ruido…|Clasificando…"></span>', unsafe_allow_html=True)
    online, respaldo = st.tabs([":material/cable: Marfeel online", ":material/upload_file: Pegar o subir reporte"])
    with online:
        st.markdown(f"**Conexión:** {marfeel.estado()}")
        if marfeel.conexion()["online"]:
            a, b = st.columns([1, 3])
            if a.button("Traer datos ahora", icon=":material/sync:", key="cer_online", type="primary"):
                _online.clear()
                _analizar("Marfeel online", lambda: _online(int(time.time() // 300)))
            elif (st.session_state.get("cer_fuente") in (None, "Marfeel online")
                  and st.session_state.get("cer_marca") != int(time.time() // 300)):  # sincroniza sola cada 5 min
                st.session_state["cer_marca"] = int(time.time() // 300)
                _analizar("Marfeel online", lambda: _online(int(time.time() // 300)))
            b.caption("Se actualiza solo cada 5 minutos al abrir la sección.")
        else:
            st.caption("Un admin carga el token en Panel Admin → «Conexión Marfeel Compass». Mientras tanto, usá la "
                       "pestaña «Pegar o subir reporte» con una exportación de Compass.")
    with respaldo:
        st.caption("Exportá el listado de artículos de Compass (CSV o Excel) o copiá la tabla y pegala acá. Se reconocen "
                   "columnas como Title, URL, Page Type, Publish Time, Page Views, Avg Engaged Time, Social % y Trend.")
        archivo = st.file_uploader("Subí el reporte", type=["csv", "xlsx", "xls", "tsv", "txt"], key="cer_archivo")
        texto = st.text_area("…o pegá la tabla", key="cer_texto", height=120,
                             placeholder="Title,URL,Page Views,Avg Engaged Time,…")
        if st.button("Analizar reporte", icon=":material/neurology:", key="cer_analizar", type="primary"):
            if archivo is None and not texto.strip():
                st.warning("Subí un archivo o pegá la tabla primero.")
            else:
                _analizar("Reporte cargado", lambda: marfeel.leer_reporte(
                    texto, archivo.getvalue() if archivo is not None else None, archivo.name if archivo is not None else ""))

    crit = _criterios(usuario)
    notas = st.session_state.get("cer_notas")
    if not notas:
        st.info("Todavía no hay datos: conectá Marfeel o cargá un reporte para ver las recomendaciones.")
        return
    r = marfeel.clasificar(notas, crit)
    st.markdown(f'<div class="amb-paso">{r["total"]} notas · {st.session_state.get("cer_fuente", "")} · '
                f'{r["ruido"]} de ruido filtradas · {r["sin_accion"]} sin acción</div>', unsafe_allow_html=True)
    con_c, con_p = am.puede(usuario, "contenidos"), am.puede(usuario, "planillas")
    for cat in ("empujar", "video", "frenar"):
        nombre = marfeel.CATEGORIAS[cat][0]
        icono = {"empujar": ":material/local_fire_department:", "video": ":material/movie:", "frenar": ":material/do_not_disturb_on:"}[cat]
        st.markdown(f"### {icono} {nombre} · {len(r[cat])}")
        if not r[cat]:
            st.caption("Ninguna nota cumple estos criterios ahora.")
        for i, n in enumerate(r[cat][:15]):
            _tarjeta(n, cat, i, con_c, con_p)
    if r["picos"]:
        with st.expander(f"Ruido con pico anormal · {len(r['picos'])}", icon=":material/trending_up:"):
            for n in r["picos"]:
                st.markdown(f"- **{html.escape(n['titulo'])}** · {html.escape(n['motivo'])}")
