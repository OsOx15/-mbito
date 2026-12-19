"""Editorial → «De Marfeel a redes»: el pipeline Marfeel → Analista Editorial → Motor de 4 filtros → Contenidos.

1. Elegir nota: las más leídas según Marfeel (Radar en vivo, el último Radar guardado o un reporte CSV/JSON subido).
2. Propuestas: el Analista Editorial lee la nota completa y arma un carrusel y 3 placas; cada opción pasa
   obligatoriamente por el motor de filtros (puntaje, 3 sugerencias, «Entender cada filtro») y queda en
   historial_analisis (Neon).
3. Ajustar: los textos de la opción elegida se editan en el lugar y se vuelve a puntuar.
4. Enviar a Contenidos: se crea la pieza en la Planilla («En edición») y General redes abre con todo precargado.
"""
from __future__ import annotations

import copy
import html
import logging
import time

import streamlit as st

from services import marfeel

TOPE_LOTE = 3


def _k(url: str) -> str:
    import hashlib

    return hashlib.md5(url.encode()).hexdigest()[:10]
CANAL = "Instagram Carrusel / Feed"


# ---------------------------------------------------------------- 1 · notas de Marfeel
def _de_radar() -> tuple[list[dict], str]:
    from services import marfeel_client

    g = marfeel_client._radar_guardado()
    notas = []
    for url, f in (g.get("urls") or {}).items():
        f = list(f) + [None] * 4
        notas.append({"url": url, "pv": f[0], "usuarios": f[1], "et": f[2], "titulo": f[3] or url.rsplit("/", 1)[-1]})
    return notas, f"Último Radar de Marfeel · {g.get('fecha', '')}" if notas else ""


def _notas() -> tuple[list[dict], str]:
    s = st.session_state
    if s.get("pl_notas"):
        return s["pl_notas"], s.get("pl_fuente", "")
    if s.get("cer_notas"):  # lo que ya trajo Cerebro en esta sesión
        return s["cer_notas"], s.get("cer_fuente") or "Cerebro"
    return _de_radar()


def _top(notas: list[dict], n: int = 10) -> list[dict]:
    vistas, out = set(), []
    for x in sorted((x for x in notas if x.get("url") and marfeel.es_nota(x)), key=lambda x: -(x.get("pv") or 0)):
        u = x["url"].split("?")[0].rstrip("/")
        if u not in vistas and x["url"].rsplit("/", 1)[-1].count("-") >= 3:  # notas con slug, no portadas
            vistas.add(u)
            out.append(x)
    return out[:n]


def _miles(v) -> str:
    return "—" if v in (None, "") else f"{int(v):,}".replace(",", ".")


def _actualizar() -> None:
    s = st.session_state
    try:
        from cerebro.pagina import _online  # mismo caché de 5 minutos que el Radar de Cerebro

        notas = _online(int(time.time() // 300))
        s.update(pl_notas=notas, pl_fuente="Marfeel en vivo · " + time.strftime("%H:%M"))
    except Exception as e:
        logging.warning("pipeline: Marfeel no respondió", exc_info=True)
        s["pl_aviso"] = f"Marfeel no respondió ahora ({str(e)[:120]}). Seguís con la última lista guardada."


def _paso_notas() -> list[dict]:
    s = st.session_state
    notas, fuente = _notas()
    top = _top(notas)
    a, b = st.columns([3, 1], vertical_alignment="center")
    a.markdown("**1 · Elegí la nota** · las más leídas según Marfeel. Podés sumar hasta "
               f"{TOPE_LOTE} para procesarlas en lote.")
    if marfeel.conexion()["online"] and b.button("Actualizar desde Marfeel", icon=":material/sync:", width="stretch",
                                                 key="pl_actualizar"):
        _actualizar()
        st.rerun()
    if s.get("pl_aviso"):
        st.warning(s.pop("pl_aviso"))
    with st.expander("Cargar un reporte de Marfeel (CSV, Excel o JSON)", icon=":material/upload_file:"):
        arch = st.file_uploader("Reporte", type=["csv", "xlsx", "xls", "tsv", "txt", "json"], key="pl_reporte",
                                label_visibility="collapsed")
        if arch is not None and st.button("Usar este reporte", icon=":material/check:", key="pl_usar_reporte"):
            try:
                if arch.name.lower().endswith(".json"):
                    import json

                    crudo = json.loads(arch.getvalue().decode("utf-8-sig"))
                    crudo = crudo if isinstance(crudo, list) else next((v for v in crudo.values() if isinstance(v, list)), [])
                    lista = [{"url": str(x.get("url") or x.get("URL") or ""), "titulo": str(x.get("titulo") or x.get("title") or ""),
                              "pv": float(x.get("pv") or x.get("pageViews") or x.get("Page Views") or 0)} for x in crudo]
                else:
                    lista = marfeel.leer_reporte("", arch.getvalue(), arch.name)
                s.update(pl_notas=lista, pl_fuente=f"Reporte {arch.name}")
                st.rerun()
            except Exception as e:
                st.error(f"No pude leer el reporte: {str(e)[:200]}")
    if not top:
        st.info("Todavía no hay notas de Marfeel. " + ("Tocá «Actualizar desde Marfeel»." if marfeel.conexion()["online"]
                                                       else "Subí un reporte de Compass arriba."))
        return []
    st.caption(f":material/database: {fuente}")
    elegidas = s.setdefault("pl_lote", [])
    elegidas[:] = [u for u in elegidas if any(x["url"] == u for x in top)]
    for i, x in enumerate(top):
        with st.container(border=True, key=f"pl_nota_{i}"):
            c1, c2, c3 = st.columns([6, 1.3, 1.4], vertical_alignment="center")
            sec = x.get("seccion") or marfeel.seccion(x["url"])
            c1.markdown(f'<div class="amb-pl-nota"><span>{i + 1}</span><div><b>{html.escape(x["titulo"])}</b>'
                        f'<small>{html.escape(sec)}</small></div></div>', unsafe_allow_html=True)
            c2.markdown(f'<div class="amb-pl-pv"><b>{_miles(x.get("pv"))}</b><small>páginas vistas</small></div>',
                        unsafe_allow_html=True)
            dentro = x["url"] in elegidas
            lleno = len(elegidas) >= TOPE_LOTE and not dentro
            if c3.toggle("Elegida", value=dentro, key=f"pl_sel_{_k(x['url'])}", disabled=lleno,
                         help=f"Hasta {TOPE_LOTE} notas por lote." if lleno else None):
                if not dentro:
                    elegidas.append(x["url"])
            elif dentro:
                elegidas.remove(x["url"])
    return [x for x in top if x["url"] in elegidas]


# ---------------------------------------------------------------- 2 · propuestas + motor
def _texto_carrusel(slides: list[dict]) -> str:
    return "\n\n".join(f"{x['titulo']}\n{x['texto']}" for x in slides)


def _pieza_motor(datos: dict, opcion: str, meta: dict) -> dict:
    tema = meta.get("seccion_ambito") or meta.get("seccion") or ""
    if opcion == "carrusel":
        s = datos["carrusel"]
        return {"titulo": s[0]["titulo"], "bajada": s[0]["texto"], "texto": _texto_carrusel(s[1:]), "canal": CANAL,
                "n_imagenes": len(s), "tema": tema, "tipo": "carrusel"}
    p = datos["placas"][int(opcion[1:])]
    return {"titulo": p["frase"], "bajada": p.get("volanta", ""), "texto": "", "canal": CANAL, "n_imagenes": 1,
            "tema": tema, "tipo": "placa"}


def _snap(datos: dict, opcion: str) -> str:
    import json

    parte = datos["carrusel"] if opcion == "carrusel" else datos["placas"][int(opcion[1:])]
    return json.dumps(parte, ensure_ascii=False, sort_keys=True)


def _puntuar(r: dict, opcion: str, autor: str) -> None:
    from herramientas.filtros_calidad import motor

    r.setdefault("snap", {})[opcion] = _snap(r["datos"], opcion)
    try:
        r["motor"][opcion] = motor.evaluar(_pieza_motor(r["datos"], opcion, r["meta"]), "nueva", origen="pipeline",
                                           autor=autor)
    except Exception:
        logging.exception("pipeline: el motor no pudo puntuar %s", opcion)
        r["motor"][opcion] = None


def _opciones(r: dict) -> list[str]:
    return ["carrusel"] + [f"p{i}" for i in range(len(r["datos"].get("placas", [])))]


def _procesar(notas: list[dict], autor: str) -> None:
    from analista_editorial import ia
    from services import ambito_fetcher

    s = st.session_state
    res = s.setdefault("pl_res", {})
    with st.status("Preparando las propuestas…", expanded=True) as estado:
        for k, x in enumerate(notas, 1):
            if x["url"] in res:
                continue
            st.write(f"Nota {k} de {len(notas)} · leyendo «{x['titulo'][:70]}»…")
            nota = ambito_fetcher.fetch_nota_ambito(x["url"])
            if nota["motivo"] not in (None, "restringida") or not (nota.get("cuerpo") or "").strip():
                res[x["url"]] = {"error": "No se pudo traer el texto de la nota desde ámbito.com.", "titulo": x["titulo"]}
                continue
            texto = "\n\n".join(t for t in (nota["titulo"], nota["bajada"], nota["cuerpo"]) if t)
            st.write("Armando el carrusel y las placas…")
            try:
                datos, avisos = ia.analizar_nota(texto[: ia.MAX_CARACTERES_NOTA])
            except Exception:
                logging.exception("pipeline: el analista no pudo procesar %s", x["url"])
                res[x["url"]] = {"error": "La IA no pudo armar las propuestas ahora. Probá de nuevo en un minuto.",
                                 "titulo": x["titulo"]}
                continue
            meta = {c: nota.get(c, "") for c in ("url", "titulo", "volanta", "bajada", "seccion", "seccion_ambito", "fecha")}
            r = {"titulo": nota["titulo"] or x["titulo"], "meta": meta, "datos": datos, "original": copy.deepcopy(datos),
                 "avisos": avisos, "motor": {}, "pv": x.get("pv"), "rev": 0}
            st.write("Pasando cada opción por los 4 filtros…")
            for op in _opciones(r):
                _puntuar(r, op, autor)
            res[x["url"]] = r
        estado.update(label="Propuestas listas", state="complete", expanded=False)
    s["pl_activa"] = notas[0]["url"]


def _nombre(op: str, r: dict) -> str:
    m = r["motor"].get(op)
    pts = f" · {m['global']}" if m and m.get("global") is not None else ""
    return ("Carrusel" if op == "carrusel" else f"Placa {int(op[1:]) + 1}") + pts


# ---------------------------------------------------------------- 3 · ajustar
def _editar(r: dict, op: str, url: str) -> bool:
    """Campos de la opción elegida. Devuelve True si el texto difiere del que se puntuó."""
    d = r["datos"]
    base = f"pl_ed_{_k(url)}_{op}_{r['rev']}"
    if op == "carrusel":
        for i, x in enumerate(d["carrusel"]):
            c1, c2 = st.columns([1, 1.6])
            rol = "Portada" if i == 0 else "Cierre" if i == len(d["carrusel"]) - 1 else f"Slide {i + 1}"
            t = c1.text_input(f"{rol} · título", x["titulo"], key=f"{base}_t{i}")
            b = c2.text_area(f"{rol} · texto", x["texto"], key=f"{base}_b{i}", height=68)
            x["titulo"], x["texto"] = t, b
    else:
        p = d["placas"][int(op[1:])]
        c1, c2 = st.columns([1, 2])
        v = c1.text_input("Volanta", p.get("volanta", ""), key=f"{base}_v")
        f = c2.text_area("Frase", p["frase"], key=f"{base}_f", height=68)
        p["volanta"], p["frase"] = v, f
        if p.get("es_cita_textual") and p.get("atribucion"):
            st.caption(f"Cita de {p['atribucion']}")
    return _snap(d, op) != (r.get("snap") or {}).get(op)


# ---------------------------------------------------------------- 4 · enviar a Contenidos
def _enviar(r: dict, op: str, tema: str) -> None:
    from analista_editorial import armado, ia, notas

    s = st.session_state
    formato, indice = ("CARRUSEL", 0) if op == "carrusel" else ("PLACA", int(op[1:]))
    m = r["motor"].get(op) or {}
    if formato == "CARRUSEL":
        titulo, cuerpo = r["datos"]["carrusel"][0]["titulo"], ia.guion_carrusel(r["datos"]["carrusel"])
    else:
        p = r["datos"]["placas"][indice]
        titulo, cuerpo = p["frase"], ia.texto_placa(p)
    cuerpo += f"\n\nDe Marfeel a redes · puntaje {m.get('global', '—')}/100" + (
        f" · {_miles(r.get('pv'))} páginas vistas" if r.get("pv") else "")
    clave = f"pl_handoff_{_k(r['meta']['url'])}_{op}"
    try:
        if s.get(clave):
            id_pieza = s[clave]
            ia.actualizar_en_planilla(id_pieza, titulo[:120], cuerpo, tema, r["meta"]["url"])
        else:
            id_pieza = ia.enviar_a_planilla(formato, titulo[:120], cuerpo, estado=1, serie=tema, url=r["meta"]["url"])
            s[clave] = id_pieza
        prefill = armado.armar_prefill("General redes", formato, tema, r["datos"], indice, r["meta"], id_pieza)
        notas.registrar(r["meta"], id_pieza)
    except Exception:
        logging.exception("pipeline: no se pudo enviar a Contenidos")
        st.error("No se pudo crear la pieza ahora. Probá de nuevo en un minuto.")
        return
    s["contenido_prefill"] = prefill
    s["contenidos_herramienta"] = armado.HERRAMIENTA["redes"]
    s["ed_aviso_contenidos"] = {"id": id_pieza, "plantilla": "redes", "origen": "Marfeel → Redes"}
    destino = (s.get("amb_paginas") or {}).get("contenidos")
    if destino is None:
        st.info(f"La pieza {id_pieza} quedó en la Planilla. Abrí Contenidos para armarla.")
        return
    st.switch_page(destino)


def _elegir_op(clave_op: str, k_este: str, k_otro: str) -> None:
    """Un solo elemento elegido entre los dos grupos: al tocar uno se apaga el otro. Tocar el elegido no lo apaga."""
    s = st.session_state
    if s.get(k_este):
        s[clave_op] = s[k_este]


def _propuestas(usuario: dict | None) -> None:
    from analista_editorial import armado
    from herramientas.filtros_calidad import vista
    from services import auth_manager as am

    s = st.session_state
    res = s.get("pl_res") or {}
    listas = [u for u in s.get("pl_lote", []) if u in res]
    if not listas:
        return
    activa = s.get("pl_activa") if s.get("pl_activa") in listas else listas[0]
    st.markdown("**2 · Opciones con su puntaje** · elegí la que vas a usar.")
    if len(listas) > 1:
        activa = st.segmented_control("Nota", listas, default=activa, key="pl_nota_activa",
                                      format_func=lambda u: (res[u].get("titulo") or u)[:48] + "…") or activa
        s["pl_activa"] = activa
    r = res[activa]
    if r.get("error"):
        st.warning(r["error"])
        if st.button("Reintentar", icon=":material/refresh:", key="pl_reintentar"):
            res.pop(activa, None)
            st.rerun()
        return
    ops = _opciones(r)
    clave_op = f"pl_op_{_k(activa)}"
    mejor = max(ops, key=lambda o: ((r["motor"].get(o) or {}).get("global") or 0))
    op = s.get(clave_op) if s.get(clave_op) in ops else "carrusel"  # el carrusel (pieza completa) va primero
    placas = [o for o in ops if o != "carrusel"]
    k_car, k_pla = f"pl_g_car_{_k(activa)}", f"pl_g_pla_{_k(activa)}"
    s[k_car] = "carrusel" if op == "carrusel" else None
    s[k_pla] = op if op != "carrusel" else None
    st.caption("Elegí un carrusel de varios slides o una placa única. Cada una tiene su propio puntaje.")
    with st.container(key="pl_grupos", horizontal=True, vertical_alignment="bottom", gap="medium"):
        with st.container(key="pl_grupo_car", width="content"):
            st.markdown('<p class="amb-pl-grupo">Carrusel <span>pieza completa</span></p>', unsafe_allow_html=True)
            st.segmented_control("Carrusel", ["carrusel"], key=k_car, format_func=lambda o: _nombre(o, r),
                                 label_visibility="collapsed", on_change=_elegir_op, args=(clave_op, k_car, k_pla))
        with st.container(key="pl_grupo_pla", width="content"):
            st.markdown('<p class="amb-pl-grupo">Placas individuales <span>alternativa de 1 imagen</span></p>',
                        unsafe_allow_html=True)
            st.segmented_control("Placas", placas, key=k_pla, format_func=lambda o: _nombre(o, r),
                                 label_visibility="collapsed", on_change=_elegir_op, args=(clave_op, k_pla, k_car))
    if op == mejor:
        st.caption(":material/star: Es la opción de mejor puntaje para esta nota.")
    else:
        st.caption(f":material/star: Mejor puntaje: {_nombre(mejor, r)}.")
    with st.container(border=True, key="pl_opcion"):
        m = r["motor"].get(op)
        if m:
            vista.resultado(m)
        else:
            st.warning("El motor de filtros no pudo puntuar esta opción. Igual podés ajustarla y enviarla.")
        st.markdown("**3 · Ajustá si hace falta**")
        cambio = _editar(r, op, activa)
        if cambio:
            c1, c2 = st.columns([1, 2], vertical_alignment="center")
            if c1.button("Volver a puntuar", icon=":material/refresh:", key=f"pl_repuntuar_{op}", type="primary"):
                _puntuar(r, op, str((usuario or {}).get("nombre") or (usuario or {}).get("email") or ""))
                r["rev"] += 1
                st.rerun()
            c2.caption("Cambiaste textos: el puntaje de arriba es el de la versión anterior.")
        st.markdown("**4 · Enviar a Contenidos**")
        formato = "CARRUSEL" if op == "carrusel" else "PLACA"
        es_cita = op != "carrusel" and bool(r["datos"]["placas"][int(op[1:])].get("es_cita_textual"))
        temas = list(armado.temas_validos(formato))
        previa = armado.tema_inicial(formato, r["meta"], es_cita)
        if not previa:  # sin sección reconocible en la nota: la de la URL, como el Radar de Cerebro
            from cerebro.pagina import _tema

            previa = _tema({"url": r["meta"].get("url") or activa})
            previa = previa if previa in temas else None
        c1, c2 = st.columns([1.2, 1], vertical_alignment="bottom")
        k_tema = f"pl_tema_{_k(activa)}_{op}"
        if previa and s.get(k_tema) is None:
            s[k_tema] = previa
        tema = c1.selectbox("Temática de General redes", temas, placeholder="Elegí la temática", key=k_tema)
        puede = am.puede(usuario, "contenidos")
        if c2.button("Enviar a Contenidos", icon=":material/send:", type="primary", width="stretch",
                     disabled=not tema or not puede, key=f"pl_enviar_{op}"):
            _enviar(r, op, tema)
        st.caption("Se crea la pieza en la Planilla («En edición») y se abre General redes con los textos y la "
                   "estructura cargados." if puede else "Tu usuario no tiene habilitada la sección Contenidos.")
    if r.get("avisos"):
        with st.expander("Avisos del Analista", icon=":material/info:"):
            for a in r["avisos"]:
                st.caption(a)


# ---------------------------------------------------------------- pantalla
def mostrar(usuario: dict | None) -> None:
    s = st.session_state
    st.markdown('<span class="amb-carga-ia" hidden data-btn="Generar propuestas" data-msgs="Leyendo la nota…|'
                'Armando el carrusel y las placas…|Pasando cada opción por los 4 filtros…|Guardando el puntaje…">'
                '</span>', unsafe_allow_html=True)
    lote = _paso_notas()
    if lote:
        nuevas = [x for x in lote if x["url"] not in (s.get("pl_res") or {})]
        c1, c2 = st.columns([1, 3], vertical_alignment="center")
        c2.caption(f"{len(nuevas)} nota{'s' if len(nuevas) != 1 else ''} por procesar · cada una tarda 1 o 2 minutos."
                   if nuevas else "Las notas elegidas ya tienen sus propuestas abajo.")
        if c1.button("Generar propuestas", icon=":material/auto_awesome:", type="primary", disabled=not nuevas,
                     key="pl_generar", width="stretch"):
            _procesar(lote, str((usuario or {}).get("nombre") or (usuario or {}).get("email") or ""))
            st.rerun()
    _propuestas(usuario)
