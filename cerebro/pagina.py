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


def _miles(v) -> str:
    return f"{float(v or 0):,.0f}".replace(",", ".")


def _al_oraculo(url: str) -> None:
    """Lleva la nota a «Evaluar y mejorar una pieza» con el link ya pegado."""
    from cerebro import oraculo as orac

    s = st.session_state
    s["cer_vista"] = "oraculo"
    s["orc_modo"] = orac.MODOS[0]
    s["orc_url"] = url
    s["orc_canal"] = "Web / Home"
    s.pop("orc_resultado", None)


def _tarjeta(nota: dict, categoria: str, i: int, con_contenidos: bool, con_planilla: bool) -> None:
    """Tarjeta accionable: título, sección, métricas legibles, por qué moverla y dos acciones."""
    with st.container(border=True, key=f"cer_t_{categoria}_{i}"):
        titulo = html.escape(nota["titulo"])
        enlace = (f'<a href="{html.escape(nota["url"])}" target="_blank" rel="noopener">{titulo}</a>'
                  if nota["url"] else titulo)
        datos = [f"{_miles(nota['pv'])} vistas"]
        if nota.get("usuarios"):
            datos.append(f"{_miles(nota['usuarios'])} usuarios")
        if nota.get("et") is not None:
            datos.append(f"{nota['et']:.0f} s de lectura")
        if nota.get("edad_h") is not None:
            datos.append(f"hace {nota['edad_h']:.1f} h" if nota["edad_h"] < 48 else f"hace {nota['edad_h'] / 24:.0f} días")
        if nota.get("social") is not None:
            datos.append(f"{nota['social']:.0f} % desde redes")
        sec = nota.get("seccion") or marfeel.seccion(nota.get("url", ""))
        st.html(f'<div class="amb-cer-card"><span class="amb-cer-sec">{html.escape(sec or "Nota")}</span>'
                f'<div class="amb-cer-tit">{enlace}</div><div class="amb-cer-met">{" · ".join(datos)}</div>'
                f'<div class="amb-cer-why"><b>Por qué moverla:</b> {html.escape(nota.get("motivo", ""))}</div></div>')
        if categoria == "frenar":
            st.caption("No conviene invertir tiempo de producción en esta nota.")
            return
        k = f"cer_{categoria}_{i}"
        a, b = st.columns(2)
        if nota.get("url"):
            a.button("Analizar en el Oráculo", icon=":material/auto_awesome:", key=k + "_o", width="stretch",
                     on_click=_al_oraculo, args=(nota["url"],))
        if con_planilla or con_contenidos:
            with b.popover("Crear tarea en Contenidos", icon=":material/add_task:", width="stretch"):
                if con_planilla:
                    defecto = {"video": "audiovisual"}.get(categoria, marfeel.CATEGORIAS.get(categoria, ("", "redes"))[1] or "redes")
                    area = st.radio("Área", list(AREAS), index=list(AREAS).index(defecto), format_func=AREAS.get,
                                    key=k + "_area", horizontal=True)
                    st.caption("Se crea como pieza nueva «En edición» en la planilla de esa área, con la nota y el "
                               "ángulo sugerido. No toca ninguna otra pieza.")
                    if st.button("Crear tarea", key=k + "_p", type="primary", width="stretch"):
                        _a_planilla(nota, area, categoria if categoria in marfeel.CATEGORIAS else "empujar")
                if con_contenidos and st.button("Armar la placa ahora", icon=":material/palette:", key=k + "_c",
                                                width="stretch"):
                    _a_contenidos(nota, "empujar" if categoria != "video" else categoria)


def _criterios(usuario: dict | None) -> dict:
    c = marfeel.criterios()
    with st.expander("Criterios de Ámbito (para todo el equipo)", icon=":material/tune:"):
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
        st.session_state["cer_hora"] = time.time()
        barra.empty()
    except marfeel.ErrorMarfeel as e:
        barra.empty()
        if st.session_state.get("cer_notas") and "por minuto" in str(e):
            st.caption(f":material/schedule: {e} Mientras tanto ves la última lectura.")
        else:
            st.warning(str(e))
    except Exception as e:
        barra.empty()
        logging.exception("Cerebro: no se pudo leer el reporte")
        st.error(f"No se pudo leer el reporte ({type(e).__name__}). Revisá que tenga encabezados como Título, URL, "
                 "Page Views y Engagement Time.")


VISTAS = {
    "radar": (":material/radar:", "Qué está funcionando hoy", "Radar en vivo",
              "Detecta qué notas de Ámbito están traccionando ahora en la web para decidir qué llevar a redes, video "
              "o portada."),
    "oraculo": (":material/auto_awesome:", "Evaluar y mejorar una pieza", "Antes o después de publicar",
                "Probá un título, bajada, placa, carrusel o link de nota o redes y recibí un puntaje de 0 a 100 con "
                "mejoras concretas."),
}
ICONO_SVG = {
    "radar": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round">'
             '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><path d="M12 12l6-6"/>'
             '<circle cx="12" cy="12" r="1.3" fill="currentColor"/></svg>',
    "oraculo": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" '
               'stroke-linejoin="round"><path d="M4 20l9.5-9.5"/><path d="M15 3l1.2 2.8L19 7l-2.8 1.2L15 11l-1.2-2.8'
               'L11 7l2.8-1.2z"/><path d="M19 14l.6 1.4L21 16l-1.4.6L19 18l-.6-1.4L17 16l1.4-.6z"/></svg>',
}


def _elegir(vista: str) -> None:
    st.session_state["cer_vista"] = vista


def _selector() -> str:
    s = st.session_state
    vista = s.get("cer_vista") if s.get("cer_vista") in VISTAS else "radar"
    st.markdown('<div class="amb-cer-pregunta">¿Qué querés hacer hoy?</div>', unsafe_allow_html=True)
    cols = st.columns(2, gap="medium")
    for col, (clave, (_, titulo, badge, desc)) in zip(cols, VISTAS.items()):
        activa = clave == vista
        with col.container(key=f"cer_sel_{clave}"):
            st.markdown(f'<div class="amb-cer-sel{" on" if activa else ""}"><span class="amb-cer-ico">{ICONO_SVG[clave]}</span>'
                        f'<div><span class="amb-cer-badge">{"Abierta · " if activa else ""}{badge}</span>'
                        f'<b>{titulo}</b><p>{desc}</p></div></div>', unsafe_allow_html=True)
            st.button(titulo, key=f"cer_sel_btn_{clave}", on_click=_elegir, args=(clave,), width="stretch",
                      help=desc)
    return vista


def mostrar(usuario: dict | None) -> None:
    vista = _selector()
    if vista == "radar":
        try:
            _radar(usuario)
        except Exception:  # un problema del Radar nunca tumba el resto de la app
            logging.exception("Cerebro: falló el Radar")
            st.error("El Radar tuvo un problema y no pudo mostrarse. Probá de nuevo en un momento.")
    else:
        from cerebro import oraculo as orac

        try:
            orac.mostrar(usuario)
        except Exception:
            logging.exception("Cerebro: falló el Oráculo")
            st.error("La evaluación tuvo un problema y no pudo mostrarse. Probá de nuevo en un momento.")


def _hace(t: float | None) -> str:
    if not t:
        return ""
    m = int((time.time() - t) // 60)
    return "recién" if m < 1 else (f"hace {m} min" if m < 60 else f"hace {m // 60} h")


def _metricas(cards: list[tuple[str, str, str]]) -> None:
    st.html('<div class="amb-cer-kpis">' + "".join(
        f'<div class="amb-cer-kpi"><span>{html.escape(a)}</span><b>{html.escape(b)}</b><p>{html.escape(c)}</p></div>'
        for a, b, c in cards) + "</div>")


def _grilla(notas: list[dict], categoria: str, con_c: bool, con_p: bool, tope: int = 8) -> None:
    if not notas:
        st.caption("Ahora no hay notas que cumplan este criterio. Volvé a mirar en un rato.")
        return
    for fila in range(0, min(len(notas), tope), 2):
        cols = st.columns(2, gap="small")
        for j, n in enumerate(notas[fila:fila + 2]):
            with cols[j]:
                _tarjeta(n, categoria, fila + j, con_c, con_p)


def _seccion(icono: str, titulo: str, ayuda: str, n: int) -> None:
    st.html(f'<div class="amb-cer-h"><b>{titulo}</b><span class="amb-cer-n">{n}</span><p>{html.escape(ayuda)}</p></div>')


def _radar(usuario: dict | None) -> None:
    from services import auth_manager as am

    s = st.session_state
    st.markdown('<span class="amb-carga-ia" hidden data-btn="Analizar reporte|Actualizar ahora" data-msgs="Conectando con '
                'Marfeel…|Leyendo las notas…|Filtrando portadas y cotizaciones…|Buscando oportunidades…"></span>',
                unsafe_allow_html=True)
    online = marfeel.conexion()["online"]
    if online:
        marca = int(time.time() // 300)
        a, b = st.columns([3, 1], vertical_alignment="center")
        forzar = b.button("Actualizar ahora", icon=":material/sync:", key="cer_online", width="stretch")
        if forzar:
            _online.clear()
        if forzar or (s.get("cer_fuente") in (None, "Marfeel en vivo") and s.get("cer_marca") != marca):
            s["cer_marca"] = marca  # se sincroniza sola cada 5 minutos al abrir la sección
            _analizar("Marfeel en vivo", lambda: _online(marca))
        a.caption(":material/cable: Conectado a Marfeel en vivo · se actualiza solo cada 5 minutos")
    notas = s.get("cer_notas")
    if not notas:
        st.info("Todavía no hay notas para mostrar. " + ("Tocá «Actualizar ahora» en un minuto." if online else
                "Un admin conecta Marfeel desde el Panel Admin; mientras tanto podés subir un reporte abajo."))
    else:
        crit = marfeel.criterios()
        con_c, con_p = am.puede(usuario, "contenidos"), am.puede(usuario, "planillas")
        fuente = s.get("cer_fuente", "")
        if not marfeel.hay_lectura(notas):
            r = marfeel.clasificar_por_volumen(notas, crit)
            oport = len(r["empujar"]) + len(r["video"])
            _metricas([("Notas analizadas · últimas 24 h", f"{r['editoriales']} notas editoriales",
                        "Se excluyen portadas, cotizaciones y la edición México."),
                       ("Lecturas totales del bloque", f"{_miles(r['pv_bloque'])} páginas vistas",
                        f"Fuente: {fuente} · actualizado {_hace(s.get('cer_hora'))}"),
                       ("Oportunidades detectadas", f"{oport} notas destacadas", "Para redes, video o seguimiento.")])
            st.caption(":material/info: Por ahora clasifica por lecturas y usuarios únicos. Cuando un admin cargue el "
                       "id del tiempo de lectura en el Panel Admin, la detección (sobre todo la de video) se afina más.")
            _seccion("", "Para empujar en Redes / Carrusel", "Notas con interés fuerte que todavía se pueden amplificar.",
                     len(r["empujar"]))
            _grilla(r["empujar"], "empujar", con_c, con_p)
            _seccion("", "Para adaptar a Video / Reel", "Temas con mucho volumen y gente que vuelve a leerlos.",
                     len(r["video"]))
            _grilla(r["video"], "video", con_c, con_p)
            _seccion("", "Top más leídas ahora", "Las diez notas editoriales con más lecturas en las últimas 24 h.",
                     len(r["top"]))
            _grilla(r["top"], "top", con_c, con_p, tope=10)
        else:
            r = marfeel.clasificar(notas, crit)
            editoriales = r["total"] - r["ruido"]
            pv = sum(n["pv"] or 0 for n in notas if marfeel.es_nota(n))
            _metricas([("Notas analizadas", f"{editoriales} notas editoriales", "Se excluyen portadas y páginas de servicio."),
                       ("Lecturas totales del bloque", f"{_miles(pv)} páginas vistas",
                        f"Fuente: {fuente} · actualizado {_hace(s.get('cer_hora'))}"),
                       ("Oportunidades detectadas", f"{len(r['empujar']) + len(r['video'])} notas destacadas",
                        "Para redes, video o seguimiento.")])
            textos = {"empujar": ("Para empujar en Redes / Carrusel", "Se leen mucho y casi no circulan en redes."),
                      "video": ("Para adaptar a Video / Reel", "Volumen alto y lectura sostenida."),
                      "frenar": ("Mejor no invertir tiempo", "Rebote o caída sostenida.")}
            for cat, (t, ayuda) in textos.items():
                _seccion("", t, ayuda, len(r[cat]))
                _grilla(r[cat], cat, con_c, con_p)
    st.markdown('<div class="amb-cer-pie">Configuración avanzada</div>', unsafe_allow_html=True)
    _criterios(usuario)
    with st.expander("Subir un reporte manual de Compass", icon=":material/upload_file:"):
        st.caption("Exportá el listado de artículos de Compass (CSV o Excel) o copiá la tabla y pegala acá. Se reconocen "
                   "columnas como Title, URL, Page Views, Unique Users, Avg Engaged Time, Social % y Trend.")
        archivo = st.file_uploader("Subí el reporte", type=["csv", "xlsx", "xls", "tsv", "txt"], key="cer_archivo")
        texto = st.text_area("…o pegá la tabla", key="cer_texto", height=120,
                             placeholder="Title,URL,Page Views,Avg Engaged Time,…")
        if st.button("Analizar reporte", icon=":material/neurology:", key="cer_analizar", type="primary"):
            if archivo is None and not texto.strip():
                st.warning("Subí un archivo o pegá la tabla primero.")
            else:
                _analizar("Reporte cargado", lambda: marfeel.leer_reporte(
                    texto, archivo.getvalue() if archivo is not None else None, archivo.name if archivo is not None else ""))
                st.rerun()
