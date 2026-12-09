"""
Pantalla del Analista Editorial: pegás o subís una nota y salen la tesis, tres placas, un carrusel de cinco slides,
el dato duro y el copy. Todo se edita en el lugar; lo que el equipo corrige queda como ejemplo Ámbito para los
próximos análisis. Cada pieza se puede copiar o mandar a la Planilla (en «Por empezar»).
"""
from __future__ import annotations

import copy
import html
import logging

import streamlit as st

import ui_comun
from analista_editorial import ia, rubrica
from services import ai_client

ESTADOS = {"ok": ("#10B981", "Óptimo para redes"), "mid": ("#F59E0B", "Requiere ajuste antes de publicar"),
           "bad": ("#EF4444", "Requiere ajuste antes de publicar")}
ETIQUETAS = {"SI": "Sí", "REGULAR": "Regular", "NO": "No"}
DE_ETIQUETA = {v: k for k, v in ETIQUETAS.items()}
ORDEN_VEREDICTO = {"NO": 0, "REGULAR": 1, "SI": 2}
CLASES = {"SI": ("si", "✓"), "REGULAR": ("reg", "~"), "NO": ("no", "✕")}


# ---------------------------------------------------------------- estado

def _estado() -> dict:
    s = st.session_state
    for clave, valor in {"ed_resultado": None, "ed_rev": 0, "ed_subida": 0, "ed_aud_rev": 0}.items():
        s.setdefault(clave, valor)
    return s.ed_resultado


def _vertical_clave(vertical: str) -> str:
    return "" if vertical == ia.SIN_VERTICAL else vertical


def _leer(datos: dict, ruta: tuple):
    for paso in ruta:
        datos = datos[paso]
    return datos


def _poner(datos: dict, ruta: tuple, valor: str) -> None:
    _leer(datos, ruta[:-1])[ruta[-1]] = valor


def _nombre_campo(ruta: tuple) -> str:
    """placas,0,frase -> placas_1_frase (el campo del ejemplo guardado)."""
    return "_".join(str(p + 1 if isinstance(p, int) else p) for p in ruta)


# ---------------------------------------------------------------- edición y ejemplos Ámbito

def _guardar_ejemplo(ruta: tuple) -> bool:
    """Si el campo cambió respecto de lo que propuso la IA, lo guarda como ejemplo Ámbito."""
    import memoria_ia

    r = st.session_state.ed_resultado
    campo = _nombre_campo(ruta)
    guardado = memoria_ia.guardar_ejemplo("editorial", f"{r['id']}:{campo}", r["vertical"], campo,
                                          _leer(r["original"], ruta), _leer(r["datos"], ruta))
    if guardado:
        ui_comun.ejemplos_cache.clear()
    return guardado


def _al_editar(clave_widget: str, ruta: tuple) -> None:
    """on_change de un campo: el resultado toma el texto nuevo, se guarda en disco y queda como ejemplo."""
    s = st.session_state
    r = s.ed_resultado
    nuevo = (s.get(clave_widget) or "").strip()
    if r is None or nuevo == _leer(r["datos"], ruta):
        return
    _poner(r["datos"], ruta, nuevo)
    try:
        ia.guardar_resultado(r["id"], r["vertical"], r["datos"])
        if _guardar_ejemplo(ruta):
            st.toast("Guardado como ejemplo Ámbito")
    except Exception:
        logging.exception("Analista Editorial: no se pudo guardar la edición")
        st.toast(ai_client.MENSAJE_FALLA)  # en un callback no hay dónde dibujar un aviso: va como toast


def _rutas_editables(r: dict) -> list[tuple]:
    rutas = []
    for i, p in enumerate(r["datos"]["placas"]):
        rutas += [("placas", i, "volanta"), ("placas", i, "frase")]
        if p.get("es_cita_textual"):
            rutas.append(("placas", i, "atribucion"))
    for i in range(len(r["datos"]["carrusel"])):
        rutas += [("carrusel", i, "titulo"), ("carrusel", i, "texto")]
    rutas += [("dato_duro", "cifra"), ("dato_duro", "contexto"), ("copy", "instagram"), ("copy", "x")]
    return rutas


def _guardar_todos() -> bool:
    return any([_guardar_ejemplo(ruta) for ruta in _rutas_editables(st.session_state.ed_resultado)])


def _guardar_como_ejemplo() -> None:
    try:
        st.toast("Guardado como ejemplo Ámbito" if _guardar_todos()
                 else "Todavía no cambiaste nada respecto de la propuesta.")
    except Exception:
        logging.exception("Analista Editorial: no se pudo guardar el ejemplo")
        st.toast(ai_client.MENSAJE_FALLA)


def _enviar(formato: str, indice: int = 0) -> None:
    """Guarda lo editado como ejemplo y manda la pieza a la Planilla (Por empezar).
    Lee el texto al momento del clic: así sale con lo último que se editó."""
    d = st.session_state.ed_resultado["datos"]
    if formato == "PLACA":
        p = d["placas"][indice]
        titulo, notas = p["frase"], ia.texto_placa(p)
        rutas = [("placas", indice, c) for c in ("volanta", "frase", "atribucion")]
    else:
        guion = ia.guion_carrusel(d["carrusel"])
        titulo, notas = d["carrusel"][0]["titulo"], guion
        rutas = [("carrusel", i, c) for i in range(len(d["carrusel"])) for c in ("titulo", "texto")]
    try:
        for ruta in rutas:
            _guardar_ejemplo(ruta)
        id_pieza = ia.enviar_a_planilla(formato, titulo, notas)
        st.toast(f"Enviado a Planilla como {formato} · Por empezar ({id_pieza})")
    except Exception:
        logging.exception("Analista Editorial: no se pudo enviar a la Planilla")
        st.toast(ai_client.MENSAJE_FALLA)


# ---------------------------------------------------------------- campos editables

def _texto(r: dict, etiqueta: str, ruta: tuple, largo: bool = False, altura: int = 90, maximo: int = 0) -> None:
    """Un campo editable (con contador n/máximo si hay máximo)."""
    clave = f"ed{st.session_state.ed_rev}_{_nombre_campo(ruta)}"
    valor = _leer(r["datos"], ruta)
    if largo:
        st.text_area(etiqueta, valor, key=clave, height=altura, on_change=_al_editar, args=(clave, ruta))
    else:
        st.text_input(etiqueta, valor, key=clave, on_change=_al_editar, args=(clave, ruta))
    if maximo:
        n = len(valor)
        st.caption(f":red[{n}/{maximo} · se pasa del máximo]" if n > maximo else f"{n}/{maximo}")


# ---------------------------------------------------------------- auditor (Jefe de Redacción)

@st.cache_data(ttl=120, show_spinner=False)
def _rubrica_cache() -> list[dict]:
    """Las preguntas del Jefe de Redacción, con caché corta (se limpia al guardar)."""
    return rubrica.leer_rubrica()


def _pedir(accion: str) -> None:
    """Un botón pide una acción lenta (auditar, re-auditar, corregir): se ejecuta en el cuerpo del fragmento, donde
    se puede dibujar el estado de espera (en un on_change no se vería)."""
    st.session_state.ed_accion = accion


def _auditar(r: dict, on_espera=None) -> str:
    """Audita las piezas actuales y deja el resultado en r["audit"]. Devuelve "ok", "sin_preguntas" o "error"
    (si falla, el auditor anterior queda como estaba)."""
    s = st.session_state
    try:
        preguntas = rubrica.activas(_rubrica_cache())
    except Exception:
        logging.exception("Auditor: no se pudo leer la rúbrica")
        return "error"
    if not preguntas:
        return "sin_preguntas"
    try:
        audit = ia.auditar(r["nota"], r["datos"], preguntas, on_espera)
    except Exception:
        logging.exception("Auditor: no se pudo auditar")
        return "error"
    audit["n_correcciones"] = r.get("n_correcciones", 0)
    r["audit"] = audit
    s.ed_aud_rev += 1  # los selectores de veredicto se dibujan de cero con la auditoría nueva
    return "ok"


def _ejecutar(accion: str) -> None:
    """Auditar / re-auditar / corregir observaciones y re-auditar, con el estado de espera a la vista."""
    s = st.session_state
    r = s.ed_resultado
    p_antes = ia.puntaje(r["audit"]["items"]) if r.get("audit") else None
    resultado = "ok"
    with st.status(ai_client.ESPERA_MOTOR, expanded=False) as estado:
        def _espera() -> None:
            estado.update(label=ai_client.ESPERA_MOTOR)

        if accion == "corregir":
            estado.update(label="Paso 1 de 2 · Corrigiendo las observaciones…")
            try:
                nuevos = ia.regenerar(r["nota"], r["datos"], ia.observaciones(r["audit"]), r["vertical"],
                                      ui_comun.memoria_para("editorial", r["vertical"]), _espera)
            except Exception:
                logging.exception("Auditor: no se pudo corregir")
                resultado = "error"
            else:
                r["datos"], r["original"], r["audit"] = nuevos, copy.deepcopy(nuevos), None
                r["n_correcciones"] = r.get("n_correcciones", 0) + 1
                s.ed_rev += 1  # los campos editables se dibujan de cero con las propuestas nuevas
                try:
                    ia.guardar_resultado(r["id"], r["vertical"], nuevos)
                except OSError:
                    pass
                estado.update(label="Paso 2 de 2 · El Jefe de Redacción está revisando las propuestas…")
        else:
            estado.update(label="El Jefe de Redacción está revisando las propuestas…")
        if resultado == "ok":
            resultado = _auditar(r, _espera)
        estado.update(label="Listo" if resultado == "ok" else "No se pudo completar",
                      state="complete" if resultado == "ok" else "error")
    if resultado == "error":
        st.warning(ai_client.MENSAJE_FALLA)
    elif resultado == "ok" and accion == "corregir":
        p_nuevo = ia.puntaje(r["audit"]["items"])
        if ia.aprobado(p_nuevo) or (p_antes is not None and p_nuevo > p_antes):
            st.toast("Propuesta corregida y re-auditada")
        else:
            st.toast("Se re-auditó. Todavía hay observaciones por resolver.")


def _al_ajustar(clave_widget: str, id_: int) -> None:
    """on_change del selector de veredicto: el equipo ajusta un criterio (nada lento: el fragmento se redibuja solo)."""
    s = st.session_state
    audit = s.ed_resultado["audit"]
    item = next(it for it in audit["items"] if it["id"] == id_)
    elegido = DE_ETIQUETA.get(s.get(clave_widget) or "")
    if elegido is None:  # des-seleccionó: vuelve al veredicto vigente
        s.ed_aud_rev += 1
        return
    item["veredicto_equipo"] = None if elegido == item["veredicto"] else elegido


def _volver_al_auditor() -> None:
    s = st.session_state
    for it in s.ed_resultado["audit"]["items"]:
        it["veredicto_equipo"] = None
    s.ed_aud_rev += 1


def _mostrar_puntaje(p: float) -> str:
    """Un decimal. Un puntaje que no llega al corte nunca se muestra como 8.0."""
    texto = f"{p:.1f}"
    if not ia.aprobado(p) and float(texto) >= ia.CORTE:
        texto = "7.9"
    return texto


def _estado_tarjeta(p: float) -> str:
    return "ok" if ia.aprobado(p) else ("mid" if p >= 5.0 else "bad")


def _tarjeta_html(p: float, items: list[dict], desactualizada: bool, ajustada: bool) -> str:
    estado = _estado_tarjeta(p)
    color, badge = ESTADOS[estado]
    cuenta = {v: sum(1 for it in items if ia.veredicto_vigente(it) == v) for v in ETIQUETAS}
    resumen = (f"{cuenta['SI']} de {len(items)} criterios en Sí · {cuenta['REGULAR']} en Regular · "
               f"{cuenta['NO']} en No")
    extra = ""
    if desactualizada:
        extra += '<span class="amb-aud-nota amb-aud-nota--warn">Desactualizado: editaste la propuesta</span>'
    if ajustada:
        extra += '<span class="amb-aud-nota">Ajustado por el equipo</span>'
    pct = max(0, min(100, p * 10))
    corte_pct = ia.CORTE * 10
    marca = "✓ " if estado == "ok" else "! "
    return (f'<section class="amb-aud-card amb-aud--{estado}" style="--aud-c:{color}" '
            'aria-label="Auditor de calidad editorial">'
            '<div class="amb-aud-top"><div class="amb-aud-tit">Auditor de calidad editorial</div>'
            f'<span class="amb-aud-badge">{marca}{html.escape(badge)}</span></div>'
            f'<div class="amb-aud-score"><b>{_mostrar_puntaje(p)}</b><span> / 10</span></div>'
            f'<div class="amb-aud-bar" role="progressbar" aria-valuemin="0" aria-valuemax="10" '
            f'aria-valuenow="{_mostrar_puntaje(p)}" aria-label="Puntaje editorial, corte 8.0">'
            f'<i class="amb-aud-fill" style="width:{pct:.1f}%"></i>'
            f'<span class="amb-aud-meta" style="left:{corte_pct:.0f}%"><em>8.0</em></span></div>'
            f'<div class="amb-aud-sec"><span>{html.escape(resumen)}</span>{extra}</div></section>')


def _fila_html(it: dict) -> str:
    vigente = ia.veredicto_vigente(it)
    clase, icono = CLASES[vigente]
    ajustado = " (ajustado)" if it.get("veredicto_equipo") else ""
    obs = it.get("explicacion_cm", "")
    obs_html = f'<div class="amb-aud-obs">{html.escape(obs)}</div>' if obs else ""
    return (f'<div class="amb-aud-fila"><span class="amb-aud-pill amb-aud-pill--{clase}">{icono} '
            f'{ETIQUETAS[vigente]}{ajustado}</span><div class="amb-aud-txt">'
            f'<div class="amb-aud-preg">{html.escape(it["pregunta"])}</div>{obs_html}</div></div>')


@st.dialog("Vas a reemplazar tus ediciones")
def _confirmar_correccion() -> None:
    st.write("Corregir las observaciones genera nuevas propuestas y reemplaza lo que editaste a mano. "
             "Lo que ya guardaste como ejemplo Ámbito se conserva.")
    c1, c2 = st.columns(2)
    if c1.button("Corregir y re-auditar", type="primary", key="aud_dlg_ok", width="stretch"):
        st.session_state.ed_accion = "corregir"
        st.rerun()  # cierra el diálogo; el fragmento ejecuta la acción en la corrida completa
    if c2.button("Cancelar", key="aud_dlg_no", width="stretch"):
        st.rerun()


def _auditor(r: dict) -> None:
    """La tarjeta del Auditor de calidad editorial y sus acciones (dentro del fragmento de resultados)."""
    s = st.session_state
    audit = r.get("audit")
    if audit is None:
        try:
            hay_preguntas = bool(rubrica.activas(_rubrica_cache()))
        except Exception:
            logging.exception("Auditor: no se pudo leer la rúbrica")
            hay_preguntas = True
        if not hay_preguntas:
            st.info("No hay preguntas activas. Activá al menos una en ⚙️ Configurar preguntas del Jefe de Redacción.")
            return
        st.info("Las propuestas están listas, pero todavía no se pudieron auditar.")
        st.button("Auditar ahora", key="aud_ahora", on_click=_pedir, args=("auditar",))
        return

    items = sorted(audit["items"], key=lambda it: ORDEN_VEREDICTO[ia.veredicto_vigente(it)])
    p = ia.puntaje(audit["items"])
    desactualizada = ia.hash_piezas(r["datos"]) != audit["hash"]
    ajustada = any(it.get("veredicto_equipo") for it in audit["items"])
    st.markdown(_tarjeta_html(p, audit["items"], desactualizada, ajustada), unsafe_allow_html=True)

    rev = f"{s.ed_rev}_{s.ed_aud_rev}"
    with st.expander("Ver detalle por criterio", expanded=not ia.aprobado(p)):
        for it in items:
            with st.container(key=f"aud_fila_{rev}_{it['id']}"):
                c1, c2 = st.columns([7, 3], vertical_alignment="center")
                c1.markdown(_fila_html(it), unsafe_allow_html=True)
                clave = f"aud_sel_{rev}_{it['id']}"
                c2.segmented_control(f"Veredicto: {it['pregunta'][:40]}", list(ETIQUETAS.values()), key=clave,
                                     label_visibility="collapsed", selection_mode="single",
                                     default=ETIQUETAS[ia.veredicto_vigente(it)], on_change=_al_ajustar,
                                     args=(clave, it["id"]))

    with st.container(key="aud_acciones"):
        c1, c2, _ = st.columns([3, 2, 5])
        if desactualizada:
            c1.button("Re-auditar", key="aud_reauditar", on_click=_pedir, args=("reauditar",))
        elif not ia.aprobado(p):
            agotado = r.get("n_correcciones", 0) >= ia.MAX_CORRECCIONES
            if c1.button("✨ Corregir observaciones y re-auditar", key="aud_corregir", type="primary",
                         disabled=agotado):
                if ia.hash_piezas(r["datos"]) != ia.hash_piezas(r["original"]):
                    _confirmar_correccion()
                else:
                    _pedir("corregir")
                    st.rerun(scope="fragment")
            if agotado:
                st.caption("Llegaste al máximo de correcciones automáticas. Ajustá a mano y re-auditá.")
        if ajustada and not desactualizada:
            c2.button("Volver al resultado del auditor", key="aud_volver", type="tertiary", on_click=_volver_al_auditor)


# ---------------------------------------------------------------- resultados

@st.fragment
def resultados() -> None:
    """Todo lo que sale del análisis. Es un fragmento: editar un campo no vuelve a dibujar la página entera."""
    accion = st.session_state.pop("ed_accion", None)
    if accion:
        _ejecutar(accion)  # antes de dibujar: las propuestas y el auditor salen ya actualizados
    r = st.session_state.ed_resultado
    d = r["datos"]
    for aviso in ia.validar(d):
        st.warning(aviso)
    _auditor(r)

    st.markdown('<div class="amb-cat" style="margin-top:4px">Tesis de la nota</div>'
                f'<div class="amb-resumen">{html.escape(d["tesis"])}</div>', unsafe_allow_html=True)

    st.markdown('<div class="amb-cat">Placas</div>', unsafe_allow_html=True)
    for col, (i, p) in zip(st.columns(3, gap="medium"), enumerate(d["placas"])):
        with col, st.container(border=True):
            st.caption("Cita textual" if p.get("es_cita_textual") else "Frase propia")
            _texto(r, "Volanta", ("placas", i, "volanta"))
            _texto(r, "Frase", ("placas", i, "frase"), largo=True, altura=110, maximo=ia.MAX_FRASE)
            if p.get("es_cita_textual"):
                _texto(r, "Atribución", ("placas", i, "atribucion"))
            ui_comun.boton_copiar(ia.texto_placa(p), "Copiar")
            st.button("→ Planilla (PLACA)", key=f"ed{st.session_state.ed_rev}_placa{i}_plan", use_container_width=True,
                      on_click=_enviar, args=("PLACA", i))

    st.markdown('<div class="amb-cat">Carrusel</div>', unsafe_allow_html=True)
    for i, sl in enumerate(d["carrusel"]):
        with st.container(border=True):
            st.caption(f"Slide {sl['slide']} · {sl['rol']}")
            c_tit, c_txt = st.columns([1, 2], gap="medium")
            with c_tit:
                _texto(r, "Título", ("carrusel", i, "titulo"), maximo=ia.MAX_TITULO_SLIDE)
            with c_txt:
                _texto(r, "Texto", ("carrusel", i, "texto"), largo=True, altura=80, maximo=ia.MAX_TEXTO_SLIDE)
    guion = ia.guion_carrusel(d["carrusel"])
    c1, c2, _ = st.columns([1, 1, 2])
    with c1:
        ui_comun.boton_copiar(guion, "Copiar guion")
    c2.button("→ Planilla (CARRUSEL)", key=f"ed{st.session_state.ed_rev}_carrusel_plan", use_container_width=True,
              on_click=_enviar, args=("CARRUSEL",))

    st.markdown('<div class="amb-cat">Dato duro</div>', unsafe_allow_html=True)
    with st.container(border=True):
        c_cifra, c_ctx = st.columns([1, 2], gap="medium")
        with c_cifra:
            _texto(r, "Cifra", ("dato_duro", "cifra"))
        with c_ctx:
            _texto(r, "Contexto", ("dato_duro", "contexto"), largo=True, altura=80)
        ui_comun.boton_copiar(ia.texto_dato(d["dato_duro"]), "Copiar")

    st.markdown('<div class="amb-cat">Copy para redes</div>', unsafe_allow_html=True)
    c_ig, c_x = st.columns(2, gap="medium")
    with c_ig, st.container(border=True):
        _texto(r, "Instagram", ("copy", "instagram"), largo=True, altura=200)
        ui_comun.boton_copiar(d["copy"]["instagram"], "Copiar")
    with c_x, st.container(border=True):
        _texto(r, "X", ("copy", "x"), largo=True, altura=200, maximo=ia.MAX_X)
        ui_comun.boton_copiar(d["copy"]["x"], "Copiar")

    st.button("Guardar como ejemplo Ámbito", key=f"ed{st.session_state.ed_rev}_ejemplo", on_click=_guardar_como_ejemplo)
    st.caption("Lo que corrijas acá queda guardado como ejemplo y orienta los próximos análisis.")


# ---------------------------------------------------------------- configuración de la rúbrica

def _validar_rubrica(filas: list[dict]) -> str | None:
    """El motivo por el que no se puede guardar, o None si está todo bien."""
    if any(not f["pregunta"] for f in filas):
        return "Hay una pregunta vacía. Completala o borrá la fila."
    vistas = [" ".join(f["pregunta"].lower().split()) for f in filas]
    if len(set(vistas)) != len(vistas):
        return "Hay preguntas duplicadas. Dejá una sola de cada una."
    if any(f["peso"] is None or not rubrica.PESO_MIN <= f["peso"] <= rubrica.PESO_MAX for f in filas):
        return "El peso tiene que ser un número de 1 a 3."
    if not any(f["activa"] for f in filas):
        return "Dejá al menos una pregunta activa: sin preguntas activas no hay auditoría."
    return None


@st.fragment
def expander_rubrica() -> None:
    """«Configurar preguntas del Jefe de Redacción»: las preguntas, sus pesos y cuáles están activas (al pie)."""
    import hashlib
    import json

    # con el panel cerrado no se lee la base ni se dibuja el editor: abrir/cerrar es solo un rerun del fragmento
    panel = st.expander("⚙️ Configurar preguntas del Jefe de Redacción", key="rubrica_editorial", on_change="rerun")
    if not panel.open:
        return
    import pandas as pd  # recién con el panel abierto

    with panel:
        try:
            actuales = _rubrica_cache()
        except Exception:
            logging.exception("Rúbrica: no se pudo leer")
            st.warning(ai_client.MENSAJE_FALLA)
            return
        st.caption("Cada pregunta se responde Sí, Regular o No. El peso (1 a 3) define cuánto cuenta en el puntaje.")
        # la clave depende del contenido: si se guarda una versión nueva, el editor se recarga con ella
        huella = hashlib.sha1(json.dumps(actuales, sort_keys=True).encode("utf-8")).hexdigest()[:8]
        df = pd.DataFrame(actuales, columns=["id", "pregunta", "peso", "activa", "orden"])
        editado = st.data_editor(
            df, key=f"rubrica_{huella}", num_rows="dynamic", hide_index=True, width="stretch",
            column_config={
                "id": None,
                "pregunta": st.column_config.TextColumn("Pregunta", required=True, max_chars=200, width="large"),
                "peso": st.column_config.NumberColumn("Peso", min_value=1, max_value=3, step=1, default=1,
                                                      format="%d", help="1 = normal · 2 = importante · 3 = crítica"),
                "activa": st.column_config.CheckboxColumn("Activa", default=True),
                "orden": st.column_config.NumberColumn("Orden", min_value=1, step=1, format="%d"),
            })
        filas = []
        for posicion, f in enumerate(editado.to_dict("records")):
            vacio = lambda v: v is None or (not isinstance(v, str) and pd.isna(v))
            orden = f.get("orden")
            filas.append({
                "id": None if vacio(f.get("id")) else int(f["id"]),
                "pregunta": "" if vacio(f.get("pregunta")) else " ".join(str(f["pregunta"]).split()),
                "peso": None if vacio(f.get("peso")) else int(f["peso"]),
                "activa": False if vacio(f.get("activa")) else bool(f["activa"]),
                "_orden": (float(orden) if not vacio(orden) else 10 ** 6, posicion),
            })
        guardar, restablecer = st.columns([1, 2], vertical_alignment="center")
        if guardar.button("Guardar preguntas", key="rubrica_guardar", type="primary"):
            motivo = _validar_rubrica(filas)
            if motivo:
                st.warning(motivo)
            else:
                try:
                    rubrica.guardar_rubrica([{k: v for k, v in f.items() if k != "_orden"}
                                             for f in sorted(filas, key=lambda f: f["_orden"])])
                except Exception:
                    logging.exception("Rúbrica: no se pudo guardar")
                    st.warning(ai_client.MENSAJE_FALLA)
                else:
                    _rubrica_cache.clear()
                    st.toast("Preguntas guardadas · se aplican desde la próxima auditoría")
                    st.rerun(scope="fragment")
        if not st.session_state.get("rubrica_confirmar"):
            restablecer.button("Restablecer las 6 iniciales", key="rubrica_reset",
                               on_click=lambda: st.session_state.update(rubrica_confirmar=True))
        else:
            st.warning("Esto reemplaza todas las preguntas por las 6 iniciales. Las propuestas que ya se auditaron "
                       "no cambian su puntaje.")
            c1, c2, _ = st.columns([1, 1, 2])
            if c1.button("Sí, restablecer", key="rubrica_reset_ok", type="primary"):
                st.session_state.rubrica_confirmar = False
                try:
                    rubrica.restablecer_rubrica()
                except Exception:
                    logging.exception("Rúbrica: no se pudo restablecer")
                    st.warning(ai_client.MENSAJE_FALLA)
                else:
                    _rubrica_cache.clear()
                    st.toast("Preguntas restablecidas")
                    st.rerun(scope="fragment")
            if c2.button("Cancelar", key="rubrica_reset_no"):
                st.session_state.rubrica_confirmar = False
                st.rerun(scope="fragment")


# ---------------------------------------------------------------- entrada

def _vacio() -> None:
    st.markdown(
        '<div class="amb-vacio-bloque"><div class="ico" aria-hidden="true">1</div><div>'
        '<h4>Todavía no hay una nota analizada</h4>'
        '<p>Pegá la nota o subí un archivo arriba y tocá <b>Analizar nota</b>.</p>'
        '<ol><li>Se lee la nota completa y se capta su tesis.</li>'
        '<li>Salen tres placas, un carrusel de cinco slides, el dato duro y el copy para Instagram y X.</li>'
        '<li>Un Jefe de Redacción revisa las propuestas y te da un puntaje sobre 10.</li>'
        '<li>Editás lo que haga falta, copiás o mandás a la Planilla.</li></ol></div></div>',
        unsafe_allow_html=True)


def _analizar(texto: str, vertical: str) -> None:
    s = st.session_state
    clave_v = _vertical_clave(vertical)
    aviso = None
    with st.status(ai_client.ESPERA_MOTOR, expanded=False) as estado:
        def _espera() -> None:
            estado.update(label=ai_client.ESPERA_MOTOR)

        estado.update(label="Paso 1 de 2 · Leyendo la nota y armando las propuestas…")
        try:
            datos, _ = ia.analizar_nota(texto, vertical, ui_comun.memoria_para("editorial", clave_v), _espera)
        except ValueError as error:  # la nota está vacía o es demasiado larga: el mensaje es para la persona
            estado.update(label="No se pudo completar", state="error")
            aviso = str(error)
        except Exception:
            logging.exception("Analista Editorial: no se pudo analizar la nota")
            estado.update(label="No se pudo completar", state="error")
            aviso = ai_client.MENSAJE_FALLA
        else:
            id_ = ia.id_analisis(texto, clave_v)
            # el resultado se guarda ANTES de auditar: si la auditoría falla, las propuestas igual quedan en pantalla
            s.ed_resultado = {"id": id_, "vertical": clave_v, "datos": datos, "original": copy.deepcopy(datos),
                              "nota": texto, "audit": None, "n_correcciones": 0}
            s.ed_rev += 1  # los campos editables se dibujan de cero con el resultado nuevo
            try:
                ia.guardar_resultado(id_, clave_v, datos)
            except OSError:
                pass  # guardar para reabrir es opcional
            estado.update(label="Paso 2 de 2 · El Jefe de Redacción está revisando las propuestas…")
            _auditar(s.ed_resultado, _espera)  # si falla, queda audit = None y la página igual muestra las propuestas
            estado.update(label="Listo", state="complete")
    if aviso:
        st.warning(aviso)


def mostrar() -> None:
    _estado()
    s = st.session_state
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Nueva nota</div>', unsafe_allow_html=True)
        pegado = st.text_area("Pegá la nota", height=220, key="ed_texto",
                              placeholder="Pegá acá el texto completo de la nota…")
        c_arch, c_vert, c_btn = st.columns([2, 1, 1], vertical_alignment="bottom", gap="medium")
        archivo = c_arch.file_uploader("…o subí un archivo (.docx o .txt)", type=["docx", "txt"],
                                       key=f"ed_archivo_{s.ed_subida}")
        vertical = c_vert.selectbox("Vertical", ia.VERTICALES, key="ed_vertical")
        analizar = c_btn.button("Analizar nota", type="primary", use_container_width=True,
                                disabled=archivo is None and not pegado.strip())
    if analizar:
        try:
            texto = ia.leer_archivo(archivo.name, archivo.getvalue()) if archivo is not None else pegado
        except Exception:
            logging.exception("Analista Editorial: no se pudo leer el archivo")
            st.warning("No pudimos leer ese archivo. Probá guardarlo de nuevo como .docx o .txt, o pegá el texto.")
        else:
            _analizar(texto, vertical)

    if s.ed_resultado:
        resultados()
    else:
        _vacio()
    ui_comun.expander_reglas("editorial")  # al pie de la vista
    expander_rubrica()
