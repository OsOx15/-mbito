"""
Pantalla del Analista Editorial: pegás o subís una nota y salen la tesis, tres placas, un carrusel de cinco slides,
el dato duro y el copy. Todo se edita en el lugar; lo que el equipo corrige queda como ejemplo Ámbito para los
próximos análisis. Cada pieza se puede copiar o mandar a la Planilla (en «Por empezar»).
"""
from __future__ import annotations

import copy
import html
import logging
from datetime import datetime

import streamlit as st

import ui_comun
from analista_editorial import armado, ia, notas, rubrica
from services import ai_client, ambito_fetcher

ESTADOS = {"ok": ("#10B981", "Óptimo para redes"), "mid": ("#F59E0B", "Requiere ajuste antes de publicar"),
           "bad": ("#EF4444", "Requiere ajuste antes de publicar")}
ETIQUETAS = {"SI": "Sí", "REGULAR": "Regular", "NO": "No"}
DE_ETIQUETA = {v: k for k, v in ETIQUETAS.items()}
ORDEN_VEREDICTO = {"NO": 0, "REGULAR": 1, "SI": 2}
CLASES = {"SI": ("si", "✓"), "REGULAR": ("reg", "~"), "NO": ("no", "✕")}
MODOS = ["Últimas notas", "Pegar link", "Pegar texto"]
AVISOS_NOTA = {
    "no_ambito": "Ese link no es de ámbito.com. Pegá uno que empiece con https://www.ambito.com/…",
    "no_es_nota": "No encontramos una nota en ese link. Revisalo o pegá el texto a mano.",
    "restringida": "Esta nota no se pudo traer completa (puede ser de acceso restringido). Pegá el texto a mano.",
    "sin_conexion": "No pudimos conectar con ámbito.com. Probá de nuevo o pegá el texto a mano.",
}


# ---------------------------------------------------------------- estado

def _estado() -> dict:
    s = st.session_state
    for clave, valor in {"ed_resultado": None, "ed_rev": 0, "ed_subida": 0, "ed_aud_rev": 0,
                         "ed_modo_guardado": MODOS[0], "ed_nota_meta": None, "ed_carga": 0, "ed_nota_texto": "",
                         "ed_pedido": None, "ed_error": None, "ed_feed_caido": False}.items():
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


def _pieza(formato: str, indice: int = 0) -> tuple[str, str, list[tuple]]:
    """(título, texto, rutas de los campos) de una placa o del carrusel, con lo último que se editó."""
    d = st.session_state.ed_resultado["datos"]
    if formato == "PLACA":
        p = d["placas"][indice]
        return p["frase"], ia.texto_placa(p), [("placas", indice, c) for c in ("volanta", "frase", "atribucion")]
    rutas = [("carrusel", i, c) for i in range(len(d["carrusel"])) for c in ("titulo", "texto")]
    return d["carrusel"][0]["titulo"], ia.guion_carrusel(d["carrusel"]), rutas


def _enviar(formato: str, indice: int = 0) -> None:
    """Guarda lo editado como ejemplo y manda la pieza a la Planilla (Por empezar).
    Lee el texto al momento del clic: así sale con lo último que se editó."""
    titulo, notas_pieza, rutas = _pieza(formato, indice)
    try:
        for ruta in rutas:
            _guardar_ejemplo(ruta)
        id_pieza = ia.enviar_a_planilla(formato, titulo, notas_pieza)
        notas.registrar(st.session_state.ed_resultado.get("meta"), id_pieza)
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
            st.info("No hay preguntas activas. Activá al menos una en «Configurar preguntas del Jefe de Redacción».")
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
            if c1.button("Corregir observaciones y re-auditar", icon=":material/auto_fix_high:", key="aud_corregir", type="primary",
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


# ---------------------------------------------------------------- Armar en Contenidos

def _pedir_armado(formato: str, indice: int, clave_plantilla: str, clave_tema: str, clave_pieza: str) -> None:
    """Callback mínimo del botón «Abrir pieza lista»: anota qué se eligió. El trabajo (Planilla, precarga y cambio de
    pestaña) corre en el cuerpo del fragmento, donde se puede dibujar un aviso si algo falla."""
    s = st.session_state
    plantilla = s.get(clave_plantilla) or armado.PLANTILLAS[0]
    elegido = s.get(clave_pieza) if plantilla == "Jueves de CEOs" else s.get(clave_tema)
    s.ed_armar = {"formato": formato, "indice": indice, "plantilla": plantilla, "tema": elegido}


def _armar_en_contenidos(formato: str, indice: int = 0) -> None:
    """El popover «Armar en Contenidos»: plantilla, temática (o pieza) y botón. Sin st.form: al cambiar la plantilla
    se redibuja el paso 2."""
    s = st.session_state
    r = s.ed_resultado
    meta = r.get("meta") or {}
    ref = f"p{indice}" if formato == "PLACA" else "carrusel"
    sufijo = f"{s.ed_rev}_{ref}"
    es_cita = formato == "PLACA" and bool(r["datos"]["placas"][indice].get("es_cita_textual"))
    with st.popover("Armar en Contenidos", icon=":material/palette:", width="stretch"):
        k_plantilla, k_tema, k_pieza = f"ed_arm_plantilla_{sufijo}", f"ed_arm_tema_{sufijo}", f"ed_arm_pieza_{sufijo}"
        st.markdown("**Paso 1 · Plantilla**")
        plantilla = st.segmented_control("Plantilla", armado.PLANTILLAS, key=k_plantilla, default=armado.PLANTILLAS[0],
                                         label_visibility="collapsed") or armado.PLANTILLAS[0]
        if plantilla == "General redes":
            st.markdown("**Paso 2 · Temática**")
            temas = list(armado.temas_validos(formato))
            previa = armado.tema_inicial(formato, meta, es_cita)
            tema = st.selectbox("Temática", temas, index=temas.index(previa) if previa else None,
                                placeholder="Elegí la temática", key=k_tema, label_visibility="collapsed")
            if previa:
                st.caption(f"Detectamos la sección: {previa}")
        else:
            st.markdown("**Paso 2 · Pieza**")
            piezas = list(armado.PIEZAS_JUEVES)
            tema = st.selectbox("Pieza", piezas, index=piezas.index(armado.pieza_inicial_jueves(formato)),
                                key=k_pieza, label_visibility="collapsed")
        st.button("Abrir pieza lista →", type="primary", width="stretch", disabled=not tema,
                  key=f"ed_arm_ir_{sufijo}", on_click=_pedir_armado,
                  args=(formato, indice, k_plantilla, k_tema, k_pieza))
        st.caption("Se crea la pieza en la Planilla y se abre en Contenidos.")


def _ejecutar_armado(pedido: dict) -> None:
    """Crea (o actualiza) la pieza en la Planilla como «En edición», deja la precarga para Contenidos y cambia de
    pestaña. Si algo falla con la Planilla no navega: avisa y queda todo como estaba."""
    s = st.session_state
    r = s.ed_resultado
    formato, indice, plantilla, tema = pedido["formato"], pedido["indice"], pedido["plantilla"], pedido["tema"]
    if not tema:
        return
    meta = r.get("meta") or {}
    url = meta.get("url", "")
    clave = armado.CLAVE_PLANTILLA[plantilla]
    ref = f"p{indice}" if formato == "PLACA" else "carrusel"
    clave_handoff = f"ed_handoff_{s.ed_rev}_{ref}"
    serie = tema if clave == "redes" else "Jueves de CEOs"
    try:
        titulo, notas_pieza, rutas = _pieza(formato, indice)
        for ruta in rutas:
            _guardar_ejemplo(ruta)
        previo = s.get(clave_handoff)
        if previo:  # ya se había creado desde acá: se actualiza, no se duplica
            id_pieza = previo
            ia.actualizar_en_planilla(id_pieza, titulo, notas_pieza, serie, url)
        else:
            id_pieza = ia.enviar_a_planilla(formato, titulo, notas_pieza, estado=1, serie=serie, url=url)
        s[clave_handoff] = id_pieza
        prefill = armado.armar_prefill(plantilla, formato, tema, r["datos"], indice, meta, id_pieza)
        notas.registrar(meta, id_pieza)
    except Exception:
        logging.exception("Analista Editorial: no se pudo armar la pieza en Contenidos")
        st.warning(ai_client.MENSAJE_FALLA)
        return
    s["contenido_prefill"] = prefill
    s["contenidos_herramienta"] = armado.HERRAMIENTA[clave]
    s["ed_aviso_contenidos"] = {"id": id_pieza, "plantilla": clave}
    st.toast(f"Pieza {id_pieza} en curso en la Planilla · Abriendo Contenidos…")
    destino = (s.get("amb_paginas") or {}).get("contenidos")
    if destino is None:
        st.info(f"La pieza {id_pieza} quedó en la Planilla. Abrí Contenidos para armarla.")
        return
    st.switch_page(destino)  # corta esta corrida: Contenidos toma la precarga


# ---------------------------------------------------------------- resultados

@st.fragment
def resultados() -> None:
    """Todo lo que sale del análisis. Es un fragmento: editar un campo no vuelve a dibujar la página entera."""
    accion = st.session_state.pop("ed_accion", None)
    if accion:
        _ejecutar(accion)  # antes de dibujar: las propuestas y el auditor salen ya actualizados
    armar = st.session_state.pop("ed_armar", None)
    if armar:
        _ejecutar_armado(armar)  # si sale bien, cambia a Contenidos y no sigue de largo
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
            if p.get("palabra_clave"):
                st.caption(f"Palabra clave: {p['palabra_clave']}")
            if p.get("es_cita_textual"):
                _texto(r, "Atribución", ("placas", i, "atribucion"))
            c_copiar, c_plan = st.columns(2, gap="small")
            with c_copiar:
                ui_comun.boton_copiar(ia.texto_placa(p), "Copiar")
            c_plan.button("→ Planilla", key=f"ed{st.session_state.ed_rev}_placa{i}_plan", use_container_width=True,
                          on_click=_enviar, args=("PLACA", i))
            _armar_en_contenidos("PLACA", i)

    st.markdown('<div class="amb-cat">Carrusel</div>', unsafe_allow_html=True)
    for i, sl in enumerate(d["carrusel"]):
        with st.container(border=True):
            st.caption(f"Slide {sl['slide']} · {sl['rol']}")
            c_tit, c_txt = st.columns([1, 2], gap="medium")
            with c_tit:
                _texto(r, "Título", ("carrusel", i, "titulo"), maximo=ia.MAX_TITULO_SLIDE)
                if i == 0 and sl.get("palabra_clave"):
                    st.caption(f"Palabra clave: {sl['palabra_clave']}")
            with c_txt:
                _texto(r, "Texto", ("carrusel", i, "texto"), largo=True, altura=80, maximo=ia.MAX_TEXTO_SLIDE)
    guion = ia.guion_carrusel(d["carrusel"])
    c1, c2, c3 = st.columns([1, 1, 1.4])
    with c1:
        ui_comun.boton_copiar(guion, "Copiar guion")
    c2.button("→ Planilla", key=f"ed{st.session_state.ed_rev}_carrusel_plan", use_container_width=True,
              on_click=_enviar, args=("CARRUSEL",))
    with c3:
        _armar_en_contenidos("CARRUSEL")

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
    panel = st.expander("Configurar preguntas del Jefe de Redacción", icon=":material/tune:", key="rubrica_editorial", on_change="rerun")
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
        '<p>Elegí una nota de ámbito.com, pegá un link o el texto arriba y tocá <b>Analizar nota</b>.</p>'
        '<ol><li>Se lee la nota completa y se capta su tesis.</li>'
        '<li>Salen tres placas, un carrusel de cinco slides, el dato duro y el copy para Instagram y X.</li>'
        '<li>Un Jefe de Redacción revisa las propuestas y te da un puntaje sobre 10.</li>'
        '<li>Editás lo que haga falta, copiás o mandás a la Planilla.</li></ol></div></div>',
        unsafe_allow_html=True)


def _analizar(texto: str, vertical: str, meta: dict | None = None) -> None:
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
                              "nota": texto, "audit": None, "n_correcciones": 0,
                              "meta": dict(meta) if meta else None}
            notas.registrar(meta)  # solo si la nota vino de ámbito.com; si falla la base, no pasa nada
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


# ---- cómo llega la nota: últimas de ámbito.com, un link o texto pegado

def _al_cambiar_modo() -> None:
    s = st.session_state
    elegido = s.get("ed_modo")
    if elegido is None:  # des-seleccionó: vuelve al anterior
        s["ed_modo"] = s.ed_modo_guardado
        return
    s.ed_modo_guardado = elegido  # clave que no es de un widget: las de widgets se borran al cambiar de pestaña
    s.ed_error = None
    s.ed_feed_caido = False


def _pedir_ultima() -> None:
    """Elegir una nota de la lista la carga sola: acá solo se anota el pedido; la descarga corre en el cuerpo, donde
    se puede mostrar «Trayendo la nota…»."""
    url = st.session_state.get("ed_ultima")
    if url:
        st.session_state.ed_pedido = {"url": url}


def _pedir_link() -> None:
    url = (st.session_state.get("ed_link") or "").strip()
    if url:
        st.session_state.ed_pedido = {"url": url}


def _reintentar() -> None:
    error = st.session_state.ed_error
    if error:
        st.session_state.ed_pedido = {"url": error["url"]}


def _cambiar_nota() -> None:
    """Vuelve a los modos de carga sin tocar el resultado ya analizado (ed_resultado)."""
    s = st.session_state
    s.ed_nota_meta, s.ed_nota_texto, s.ed_pedido, s.ed_error = None, "", None, None
    s.ed_carga += 1  # el área de texto se dibuja de cero


def _texto_inicial(nota: dict) -> str:
    return "\n\n".join(p for p in (nota["titulo"], nota["bajada"], nota["cuerpo"]) if p)


def _con_encabezado(texto: str, meta: dict) -> str:
    """Si se borró el título o la bajada del área, se anteponen (el análisis los necesita)."""
    t = texto.strip()
    previos = [v for v in ((meta.get("titulo") or "").strip(), (meta.get("bajada") or "").strip()) if v and v not in t]
    return "\n\n".join(previos + [t])


def _cargar_nota(nota: dict) -> None:
    s = st.session_state
    s.ed_carga += 1
    s.ed_nota_texto = _texto_inicial(nota)
    s.ed_nota_meta = {c: nota[c] for c in ("url", "titulo", "volanta", "bajada", "seccion", "seccion_ambito", "fecha",
                                           "completa")}


def _procesar_pedido() -> None:
    """Descarga la nota pedida (con «Trayendo la nota…») y la carga; si no se puede, deja el aviso y vuelve a «Pegar link»."""
    s = st.session_state
    pedido, s.ed_pedido = s.ed_pedido, None
    s.ed_error = None
    with st.spinner("Trayendo la nota…"):
        nota = ambito_fetcher.fetch_nota_ambito(pedido["url"])
    motivo = nota["motivo"]
    if motivo is None or motivo == "restringida":
        _cargar_nota(nota)
        if motivo:  # incompleta: queda cargado lo que se pudo traer, para completarlo a mano en el área de texto
            s.ed_error = {"motivo": motivo, "url": pedido["url"]}
            s.ed_modo_guardado = s["ed_modo"] = MODOS[2]
        return
    s.ed_error = {"motivo": motivo, "url": pedido["url"]}
    s.ed_modo_guardado = s["ed_modo"] = MODOS[1]
    s["ed_link"] = pedido["url"]


def _fecha_corta(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    return dt.strftime("%d/%m/%Y") + ("" if dt.hour == dt.minute == 0 else dt.strftime(" · %H:%M"))


def _etiqueta_nota(n: dict) -> str:
    titulo = n["titulo"] if len(n["titulo"]) <= 90 else n["titulo"][:89].rstrip() + "…"
    return " · ".join(p for p in (n["hora"], n["seccion"], titulo) if p)


def _tarjeta_nota(meta: dict) -> None:
    """La nota cargada, compacta: sección · fecha, título, bajada, y a la derecha «Ver original» y «Cambiar».
    Todo lo que viene del sitio pasa por html.escape."""
    with st.container(border=True, key="ed_nota_card"):
        c_txt, c_acc = st.columns([5, 1.4], vertical_alignment="center", gap="medium")
        linea = " · ".join(p for p in ((meta.get("seccion") or "").upper(), _fecha_corta(meta.get("fecha"))) if p)
        bajada = f'<div class="amb-nc-baj">{html.escape(meta["bajada"])}</div>' if meta.get("bajada") else ""
        c_txt.markdown(f'<div class="amb-nc-meta">{html.escape(linea)}</div>'
                       f'<div class="amb-nc-tit">{html.escape(meta["titulo"])}</div>{bajada}', unsafe_allow_html=True)
        with c_acc:
            if ambito_fetcher.es_url_ambito(meta["url"]):
                st.link_button("Ver original ↗", meta["url"], type="tertiary", width="stretch")
            st.button("Cambiar", key="ed_cambiar", type="tertiary", on_click=_cambiar_nota, width="stretch")


def _area_texto(altura: int = 220, **kw) -> str:
    """El área de texto de la nota. La clave lleva un número de versión (así se puede reemplazar su contenido al
    cargar otra nota) y el texto se respalda en una clave que no es de widget (no se pierde al cambiar de pestaña)."""
    s = st.session_state
    clave = f"ed_texto_{s.ed_carga}"
    if clave not in s:
        s[clave] = s.ed_nota_texto
    valor = st.text_area("Texto de la nota", height=altura, key=clave, label_visibility="collapsed", **kw)
    s.ed_nota_texto = valor
    return valor


def _selector_modo() -> str:
    """Los tres modos de carga. Si el feed de ámbito.com no responde, pasa a «Pegar link» con un aviso."""
    s = st.session_state
    modo = s.get("ed_modo") or s.ed_modo_guardado
    if modo == MODOS[0] and not ambito_fetcher.fetch_ultimas_ambito():
        s.ed_feed_caido = True
        modo = s.ed_modo_guardado = MODOS[1]
    s["ed_modo"] = modo
    st.segmented_control("Cómo cargar la nota", MODOS, key="ed_modo", label_visibility="collapsed",
                         on_change=_al_cambiar_modo)
    return modo


def _modo_ultimas() -> None:
    s = st.session_state
    etiquetas = {n["url"]: _etiqueta_nota(n) for n in ambito_fetcher.fetch_ultimas_ambito()}
    if s.get("ed_ultima") not in etiquetas:
        s.pop("ed_ultima", None)  # la lista cambió: no queda una elección que ya no existe
    c_lista, c_act = st.columns([14, 1], vertical_alignment="bottom", gap="small")
    c_lista.selectbox("Últimas notas de ámbito.com", list(etiquetas), index=None, format_func=etiquetas.get,
                      placeholder="Elegí una nota…", key="ed_ultima", on_change=_pedir_ultima)
    c_act.button("↻", key="ed_refrescar", type="tertiary", help="Actualizar la lista",
                 on_click=ambito_fetcher.limpiar_cache_feed)


def _modo_link() -> None:
    s = st.session_state
    if s.ed_feed_caido:
        st.warning("No pudimos traer las últimas notas. Pegá un link o el texto.")
    c_link, c_btn = st.columns([4, 1], vertical_alignment="bottom", gap="small")
    c_link.text_input("Link de ámbito.com", placeholder="https://www.ambito.com/…", key="ed_link",
                      on_change=_pedir_link)  # Enter también carga
    c_btn.button("Traer nota", key="ed_traer", on_click=_pedir_link, width="stretch")
    error = s.ed_error
    if error and error["motivo"] in AVISOS_NOTA and error["motivo"] != "restringida":
        st.warning(AVISOS_NOTA[error["motivo"]])
        if error["motivo"] == "sin_conexion":
            st.button("Reintentar", key="ed_reintentar", on_click=_reintentar)


def mostrar() -> None:
    _estado()
    s = st.session_state
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Nueva nota</div>', unsafe_allow_html=True)
        st.caption("Elegí una nota reciente, pegá un link o pegá el texto.")
        if s.ed_pedido:
            _procesar_pedido()  # antes de dibujar: la nota cargada y los avisos salen ya actualizados
        meta = s.ed_nota_meta
        modo, pegado, archivo = None, "", None
        if meta:
            _tarjeta_nota(meta)
            if (s.ed_error or {}).get("motivo") == "restringida":
                st.warning(AVISOS_NOTA["restringida"])
            with st.expander("Texto de la nota (editable)", expanded=not meta["completa"]):
                pegado = _area_texto()
                st.caption("Podés corregir el texto antes de analizar.")
        else:
            modo = _selector_modo()
            if modo == MODOS[0]:
                _modo_ultimas()
            elif modo == MODOS[1]:
                _modo_link()
            else:
                pegado = _area_texto(placeholder="Pegá acá el texto completo de la nota…")
        if meta or modo == MODOS[2]:
            if meta:
                c_vert, c_btn = st.columns([3, 1], vertical_alignment="bottom", gap="medium")
            else:
                c_arch, c_vert, c_btn = st.columns([2, 1, 1], vertical_alignment="bottom", gap="medium")
                archivo = c_arch.file_uploader("…o subí un archivo (.docx o .txt)", type=["docx", "txt"],
                                               key=f"ed_archivo_{s.ed_subida}")
            vertical = c_vert.selectbox("Vertical", ia.VERTICALES, key="ed_vertical")
            analizar = c_btn.button("Analizar nota", type="primary", use_container_width=True,
                                    disabled=archivo is None and not pegado.strip())
        else:
            analizar = False  # sin nota cargada no hay nada que analizar
    if analizar:
        try:
            texto = ia.leer_archivo(archivo.name, archivo.getvalue()) if archivo is not None else pegado
        except Exception:
            logging.exception("Analista Editorial: no se pudo leer el archivo")
            st.warning("No pudimos leer ese archivo. Probá guardarlo de nuevo como .docx o .txt, o pegá el texto.")
        else:
            if meta:
                texto = _con_encabezado(texto, meta)
            _analizar(texto, vertical, meta)
            if archivo is not None:
                s.ed_subida += 1  # el cargador de archivos queda vacío para la próxima nota

    if s.ed_resultado:
        resultados()
    else:
        _vacio()
    ui_comun.expander_reglas("editorial")  # al pie de la vista
    expander_rubrica()
