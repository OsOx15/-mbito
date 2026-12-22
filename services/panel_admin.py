"""Vista Panel Admin: solicitudes pendientes, usuarios, roles y permisos por sección y por área de Planillas.

Solo la abre quien tiene rol admin (app.py no la incluye en el menú de los demás y acá se vuelve a verificar).
"""
from __future__ import annotations

import html
import time
import logging

import streamlit as st

from services import auth_manager as am

ESTADO_TXT = {"pending": "Pendiente", "approved": "Activa", "rejected": "Rechazada", "suspended": "Suspendida"}
AREA_OPC = {"todas": "Todas", **am.AREAS}


def _hecho(texto: str) -> None:
    st.session_state["adm_msg"] = texto


def _cambiar(email: str, texto: str, **cambios) -> None:
    try:
        am.actualizar(email, **cambios)
        _hecho(texto)
    except am.ErrorAcceso as error:
        st.session_state["adm_err"] = str(error)


def _pendientes(lista: list[dict]) -> None:
    pend = [u for u in lista if u["estado"] == "pending"]
    if not pend:
        st.html('<p class="amb-adm-vacio"><span class="amb-con on"><i></i>Sin solicitudes pendientes</span> '
                'No hay pedidos de acceso esperando.</p>')
        return
    st.markdown(f"#### Solicitudes pendientes ({len(pend)})")
    for u in pend:
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 1.3, 1.3], vertical_alignment="center")
            c1.markdown(f"**{html.escape(u['nombre'])}** · {html.escape(u['email'])}  \n"
                        f"<small>Área: {html.escape(u['area'] or '—')} · pidió acceso el {u['creado']}</small>",
                        unsafe_allow_html=True)
            c2.button("Aprobar", icon=":material/check:", key=f"ap_{u['email']}", type="primary", use_container_width=True,
                      on_click=_cambiar, args=(u["email"], f"Aprobaste a {u['nombre']}."), kwargs={"estado": "approved"})
            c3.button("Rechazar", icon=":material/close:", key=f"re_{u['email']}", use_container_width=True,
                      on_click=_cambiar, args=(u["email"], f"Rechazaste el pedido de {u['nombre']}."),
                      kwargs={"estado": "rejected"})


def _guardar_usuario(email: str, yo: str) -> None:
    k = lambda c: st.session_state.get(f"adm_{c}_{email}")
    rol = "admin" if k("rol") == "Admin" else "user"
    if email == yo and rol != "admin":
        st.session_state["adm_err"] = "No podés sacarte el rol de admin a vos mismo."
        return
    secciones = [s for s in am.SECCIONES if k(f"s_{s}")]
    apagadas = [s for s in am.POR_DEFECTO if s not in secciones]
    areas = [a for a, n in AREA_OPC.items() if n in (k("areas") or [])]
    _cambiar(email, "Guardaste los cambios.", rol=rol,
             permisos={"secciones": secciones, "areas": areas or ["todas"], "disenadora": bool(k("dis")),
                       "agenda_manager": bool(k("agm")),
                       "apagadas": apagadas})


def _suspender(email: str, yo: str, estado: str) -> None:
    if email == yo:
        st.session_state["adm_err"] = "No podés suspender tu propia cuenta."
        return
    _cambiar(email, "Cuenta suspendida." if estado == "suspended" else "Cuenta reactivada.", estado=estado)


def _clave(email: str) -> None:
    nueva = st.session_state.get(f"adm_clave_{email}", "")
    if not nueva:
        st.session_state["adm_err"] = "Escribí la contraseña nueva antes de tocar «Actualizar clave»."
        return
    _cambiar(email, "Clave actualizada. Si es de otra persona, pasásela por un canal privado.", clave=nueva)


def _conexiones(lista: list[dict]) -> dict:
    """{email: (en línea, texto)} de los usuarios que no están pendientes."""
    try:
        pres = am.presencias()
    except Exception:  # sin la base, la tabla igual se muestra
        logging.warning("Panel Admin: no se pudo leer la presencia", exc_info=True)
        pres = {}
    ahora = time.time()
    return {u["email"]: am.conexion(*pres.get(u["email"], (None, False)), ahora=ahora)
            for u in lista if u["estado"] != "pending"}


def _badges(items: list[str], todas: bool = False) -> str:
    if todas:
        return '<span class="amb-bdg todas">Todas</span>'
    if not items:
        return '<span class="amb-bdg vacio">—</span>'
    return "".join(f'<span class="amb-bdg">{html.escape(x)}</span>' for x in items)


def _usuarios(lista: list[dict], yo: str, conex: dict) -> None:
    resto = [u for u in lista if u["estado"] != "pending"]
    en_linea = sum(1 for v in conex.values() if v[0])
    st.markdown(f"#### Usuarios ({len(resto)})" + (f" · {en_linea} en línea" if en_linea else ""))
    if not resto:
        st.caption("Todavía no hay usuarios aprobados.")
        return
    # el buscador va arriba de la tabla: elegir a alguien abre su ficha acá mismo
    emails = [u["email"] for u in resto]
    nombres = {u["email"]: f"{u['nombre']} · {u['email']}" for u in resto}
    e = st.selectbox("Elegí a quién editar", emails, index=None, format_func=nombres.get, key="adm_elegido",
                     placeholder="Buscá por nombre o email")
    if e:
        _ficha(next(x for x in resto if x["email"] == e), yo)
    total_secc = len(am.SECCIONES)

    def _fila(u: dict) -> str:
        p = u.get("permisos") or {}
        admin = u["rol"] == "admin"
        secc = [n for s_, n in am.SECCIONES.items() if am.puede({"permisos": p}, s_)]
        areas = [AREA_OPC.get(a, a) for a in p.get("areas", [])]
        on, txt = conex[u["email"]]
        con = ('<span class="amb-con on"><i></i>En línea</span>' if on else
               f'<span class="amb-con"><i></i>Desconectado<small>{html.escape(txt)}</small></span>')
        si = '<span class="amb-bdg si">Sí</span>'
        return (f'<tr><td><b>{html.escape(u["nombre"])}</b><small class="amb-adm-mail">{html.escape(u["email"])}</small></td>'
                f'<td>{con}</td><td>{"Admin" if admin else "Usuario"}</td>'
                f'<td><span class="amb-est {u["estado"]}">{ESTADO_TXT.get(u["estado"], u["estado"])}</span></td>'
                f'<td class="bdgs">{_badges(secc, admin or len(secc) == total_secc)}</td>'
                f'<td class="bdgs">{_badges(areas, admin or "todas" in p.get("areas", []))}</td>'
                f'<td>{si if p.get("disenadora") else ""}</td>'
                f'<td>{"Admin" if admin else si if p.get("agenda_manager") else ""}</td></tr>')

    # tabla HTML (no st.dataframe): sigue el modo claro/oscuro de la app, que el grid de Streamlit no toma
    cab = "".join(f"<th>{c}</th>" for c in ("Usuario", "Conexión", "Rol", "Estado", "Secciones", "Planillas",
                                             "Diseñadora", "Agenda Manager"))
    st.html(f'<div class="amb-tabla-w amb-adm-us"><table class="amb-tabla"><thead><tr>{cab}</tr></thead><tbody>'
            + "".join(_fila(u) for u in resto) + "</tbody></table></div>")


def _ficha(u: dict, yo: str) -> None:
    e = u["email"]
    p = u.get("permisos") or {}
    with st.container(border=True, key="adm_ficha"):
        st.markdown(f"**{html.escape(u['nombre'])}** · {html.escape(e)} · "
                    f"{ESTADO_TXT.get(u['estado'], u['estado'])}", unsafe_allow_html=True)
        c1, c2 = st.columns([1, 2])
        with c1:
            st.radio("Rol", ["Usuario", "Admin"], index=1 if u["rol"] == "admin" else 0, key=f"adm_rol_{e}",
                     horizontal=True)
            st.caption(f"Área declarada: {u['area'] or '—'} · alta: {u['creado']}")
            st.checkbox(":material/palette: Diseñadora / Plantillas Master", value=bool(p.get("disenadora")), key=f"adm_dis_{e}",
                        help="Edita las plantillas oficiales de Contenidos y sus candados. No puede cambiar roles "
                             "ni entrar a este panel. Solo un admin lo asigna o lo quita.")
            st.checkbox(":material/edit_calendar: Agenda Manager", value=bool(p.get("agenda_manager")),
                        key=f"adm_agm_{e}",
                        help="Edita, cambia de fecha, reordena y elimina cualquier evento de Agenda (también los del "
                             "radar y los de otros compañeros). Los admins ya lo tienen.")
        with c2:
            st.markdown("**Secciones**")
            cols = st.columns(3)
            for i, (s, n) in enumerate(am.SECCIONES.items()):
                cols[i % 3].checkbox(n, value=am.puede({"permisos": p}, s), key=f"adm_s_{s}_{e}")
            st.multiselect("Áreas de Planillas", list(AREA_OPC.values()),
                           default=[AREA_OPC[a] for a in p.get("areas", []) if a in AREA_OPC] or ["Todas"],
                           key=f"adm_areas_{e}")
        if u["rol"] == "admin":
            st.caption("Los admins ven todas las secciones y áreas, más este panel.")
        b1, b2, _ = st.columns([1.2, 1.2, 2.6])
        b1.button("Guardar cambios", icon=":material/save:", key=f"adm_g_{e}", type="primary", use_container_width=True,
                  on_click=_guardar_usuario, args=(e, yo))
        if u["estado"] == "approved":
            b2.button("⏸️ Suspender", key=f"adm_su_{e}", use_container_width=True, on_click=_suspender,
                      args=(e, yo, "suspended"), disabled=e == yo)
        else:
            b2.button("▶️ Reactivar", key=f"adm_ra_{e}", use_container_width=True, on_click=_suspender,
                      args=(e, yo, "approved"))
        with st.form(f"adm_fc_{e}", border=False, clear_on_submit=True):  # sin recargas hasta tocar el botón
            cc1, cc2, _ = st.columns([2, 1.1, 1.9], vertical_alignment="bottom")
            cc1.text_input("Nueva contraseña (opcional)", type="password", key=f"adm_clave_{e}",
                           placeholder="Mínimo 8 caracteres", autocomplete="new-password")
            cc2.form_submit_button("Actualizar clave", icon=":material/key:", use_container_width=True, on_click=_clave, args=(e,))


def _marfeel(yo: dict) -> None:
    """Conexión Marfeel Compass para el Cerebro Editorial. Las variables de Render ganan sobre lo guardado acá."""
    from services import marfeel

    from services import marfeel_client as mc

    c = marfeel.conexion()
    st.markdown("#### :material/monitoring: Conexión Marfeel Compass")
    st.markdown(f"**{marfeel.estado()}** · Cerebro Editorial")
    if mc.hay_credenciales():  # lo que se usa hoy: usuario de la API en Render, token automático
        _marfeel_render(yo, c)
        return
    with st.form("adm_marfeel", border=True):
        st.caption("Con MARFEEL_API_EMAIL y MARFEEL_API_PASSWORD en Render la conexión es automática (el token se pide y "
                   "se renueva solo) y los campos de token, cuenta y URL no hacen falta. Marfeel deja 1 consulta por "
                   "minuto para toda la cuenta.")
        token = st.text_input("Token de la API (MARFEEL_API_TOKEN)", type="password",
                              placeholder="•••• guardado" if c["token"] else "Pegá el token", key="adm_mf_token")
        a, b = st.columns(2)
        cuenta = a.text_input("ID de cuenta (MARFEEL_ACCOUNT_ID)", c["cuenta"], key="adm_mf_cuenta")
        endpoint = b.text_input("URL de la API (MARFEEL_API_URL)", c["endpoint"], key="adm_mf_url")
        metrica = st.text_input("Id de la métrica de engagement time (opcional)", c.get("metrica_et", ""),
                                key="adm_mf_et", placeholder="El id que muestra Compass → Explore → «Get JSON API»",
                                help="La API descarta en silencio las métricas que no reconoce. Con este id el Radar, el "
                                     "benchmark y el Oráculo suman el tiempo de lectura real (MARFEEL_METRICA_ET en "
                                     "Render tiene prioridad).")
        cuerpo = st.text_area("Cuerpo del pedido en JSON (opcional; {cuenta} se reemplaza por el ID)", c["cuerpo"],
                              height=90, key="adm_mf_cuerpo",
                              help="Vacío: se piden los artículos en tiempo real con páginas vistas, engagement time, "
                                   "tráfico social y tendencia.")
        g, p_, _ = st.columns([1, 1, 2])
        guardar = g.form_submit_button("Guardar", icon=":material/save:", type="primary")
        probar = p_.form_submit_button("Probar conexión", icon=":material/cable:")
    if guardar or probar:
        try:
            marfeel.guardar_conexion(token, cuenta, endpoint, cuerpo, str(yo.get("nombre") or yo.get("email") or ""),
                                     metrica)
        except ValueError:
            st.error("El cuerpo del pedido no es un JSON válido.")
            return
        if guardar:
            st.success("Conexión guardada.")
    if probar:
        with st.spinner("Probando la conexión con Marfeel…"):
            try:
                st.success(marfeel.probar())
            except marfeel.ErrorMarfeel as e:
                st.error(str(e))
    _benchmark_marfeel(yo)


def _marfeel_render(yo: dict, c: dict) -> None:
    """Vista limpia con MARFEEL_API_EMAIL / MARFEEL_API_PASSWORD en Render: estado, benchmark y dos botones.
    Los campos viejos (token, cuenta, URL y JSON) no se muestran, pero lo guardado en la base no se toca."""
    from services import marfeel
    from services import marfeel_client as mc

    autor = str(yo.get("nombre") or yo.get("email") or "")
    with st.container(border=True, key="adm_mf_card"):
        st.caption("El token se pide y se renueva solo. Marfeel permite 1 consulta por minuto para toda la cuenta.")
        b = mc.benchmark()
        if b.get("pv"):
            st.markdown(f"**Benchmark editorial (30 días)** · actualizado {b.get('fecha', '')}"
                        + (" · actualizando…" if mc.actualizando() else ""))
            k = st.columns(4)
            k[0].metric("Usuarios únicos", mc._miles(b.get("usuarios")))
            k[1].metric("Páginas vistas", mc._miles(b.get("pv")))
            k[2].metric("Páginas por usuario", str(b.get("pv_por_usuario") or "—").replace(".", ","))
            k[3].metric("Nota típica del ranking", f"{mc._miles(b.get('p50'))} pv" if b.get("p50") else "—",
                        help="Mediana de las notas editoriales más leídas de Argentina (sin Home, dólar ni cotizaciones).")
            with st.expander("Ver el resumen completo"):
                texto = mc.texto_benchmark(b, mejores=5)
                st.caption(texto.replace("\n- ", "  \n· ").replace("\n", "  \n"))
        else:
            st.info("Todavía no se generó el benchmark de 30 días. Tocá «Actualizar benchmark ahora»: tarda unos "
                    "2 minutos y después se renueva solo cada 12 horas." if not mc.actualizando()
                    else "Generando el benchmark en segundo plano: en unos 2 minutos recargá el panel.",
                    icon=":material/info:")
        x, y, _ = st.columns([1.3, 1, 1.7])
        if x.button("Actualizar benchmark ahora", icon=":material/sync:", key="adm_mf_bench", type="primary",
                    width="stretch", help="Hace 3 consultas a Marfeel (1 por minuto): tarda unos 2 minutos y corre en "
                                          "segundo plano."):
            if mc.actualizar_en_segundo_plano(forzar=True, autor=autor):
                st.info("Actualizando en segundo plano: en unos 2 minutos recargá el panel.")
            else:
                st.info("Ya hay una actualización en curso.")
        if y.button("Probar conexión", icon=":material/cable:", key="adm_mf_probar", width="stretch"):
            with st.spinner("Probando la conexión con Marfeel…"):
                try:
                    st.success(marfeel.probar())
                except marfeel.ErrorMarfeel as e:
                    st.error(str(e))
    st.caption("El id de Engagement Time y el reporte semanal de Compass están más abajo, en «Marfeel Compass · "
               "índices semanales».")


def _benchmark_marfeel(yo: dict) -> None:
    """La foto de 30 días que usan el Oráculo y Julito (se renueva sola cada 12 h)."""
    from services import marfeel_client as mc

    if not mc.hay_credenciales():
        st.caption("Con MARFEEL_API_EMAIL y MARFEEL_API_PASSWORD en Render, acá aparece el benchmark real de 30 días "
                   "que calibra al Oráculo.")
        return
    b = mc.benchmark()
    a, b_ = st.columns([3, 1])
    a.markdown("**Benchmark editorial (30 días)** · " + (f"actualizado {b['fecha']}" if b.get("fecha") else "todavía sin datos")
               + (" · actualizando…" if mc.actualizando() else ""))
    if b_.button("Actualizar ahora", icon=":material/sync:", key="adm_mf_bench",
                 help="Hace 3 consultas a Marfeel (1 por minuto): tarda unos 2 minutos y corre en segundo plano."):
        if mc.actualizar_en_segundo_plano(forzar=True, autor=str(yo.get("nombre") or yo.get("email") or "")):
            st.info("Actualizando en segundo plano: en unos 2 minutos recargá el panel.")
        else:
            st.info("Ya hay una actualización en curso.")
    texto = mc.texto_benchmark(b, mejores=5)
    if texto:
        st.caption(texto.replace("\n- ", "  \n· ").replace("\n", "  \n"))


def _google_calendar() -> None:
    """Estado de la conexión con Google Calendar (agenda de Audiovisual). Las claves van en Render, nunca acá."""
    from services import google_calendar as gc

    e = gc.estado()
    st.markdown("#### Conexión con Google Calendar")
    st.markdown(f"{':material/check_circle:' if e['conectado'] else ':material/schedule:'} **{e['texto']}** · Reuniones y Eventos de Audiovisual")
    if e["conectado"]:
        st.caption(f"Cuenta de servicio: {e['cuenta']}. Cada reunión o evento que se guarda en la app se manda a su "
                   "calendario, y desde la agenda se pueden traer los eventos que ya estén en Google Calendar.")
        return
    with st.expander("Cómo activarla (una sola vez)"):
        st.markdown(
            "1. En Google Cloud, creá una **cuenta de servicio** con la API de Google Calendar habilitada y bajá su "
            "clave en JSON.\n"
            "2. En Google Calendar del correo del medio, creá (o elegí) un calendario para Reuniones y otro para "
            "Eventos y **compartí cada uno** con el email de la cuenta de servicio, con permiso «Hacer cambios en "
            "eventos». En «Integrar calendario» está el **ID del calendario**.\n"
            "3. En Render → Environment cargá estas variables y guardá con «Save, rebuild and deploy»:")
        st.code("\n".join(f"{v}=" for v in (*gc.VARIABLES.values(), gc.VAR_CREDENCIALES)), language="bash")
        st.caption(f"Faltan: {', '.join(e['faltan']) or 'nada'}. En {gc.VAR_CREDENCIALES} va el contenido entero del "
                   "JSON (o el mismo contenido en base64). Mientras no estén, la agenda funciona igual y exporta .ics.")


@st.fragment
def _motores() -> None:
    """Estado de la cascada de IA en este servidor (se reinicia con cada despliegue)."""
    from services import ai_client

    st.markdown("#### :material/memory: Motores de IA")
    st.caption("Orden en que se prueban. Un motor saturado o sin cupo se saltea solo unos minutos y vuelve a probarse; "
               "si fallan todos, cada herramienta arma una versión de contingencia con reglas locales.")
    filas = "".join(
        f'<tr><td>{i}</td><td>{html.escape(m["motor"])}</td><td>{ {"gemini": "Google", "groq": "Groq"}.get(m["proveedor"], "OpenRouter") }</td>'
        f'<td><span class="amb-con{" on" if m["estado"] == "disponible" else ""}"><i></i>{html.escape(m["estado"])}</span></td></tr>'
        for i, m in enumerate(ai_client.estado_motores(), 1))
    st.html('<div class="amb-tabla-w"><table class="amb-tabla"><thead><tr><th>#</th><th>Motor</th><th>Proveedor</th>'
            f'<th>Estado</th></tr></thead><tbody>{filas}</tbody></table></div>')


def _filtros(yo: dict) -> None:
    """Control de Filtros & Aprendizaje (motor de 4 filtros del Oráculo)."""
    try:
        from herramientas.filtros_calidad import vista

        vista.admin(yo)
    except Exception:
        logging.exception("panel admin: control de filtros")
        st.warning("No se pudo mostrar el control de filtros ahora.")


def _pill(ok: bool, si: str = "OK", no: str = "Falla") -> str:
    return f'<span class="amb-con{" on" if ok else " mal"}"><i></i>{si if ok else no}</span>'


@st.fragment
def _auditoria() -> None:
    """Prueba funcional real de cada servicio (pedidos chicos, sin escribir datos)."""
    from services import auditoria

    st.markdown("#### :material/fact_check: Estado del sistema y respaldos")
    st.caption("Cada motor de IA recibe un pedido real y chico; Deepgram y Whisper validan su clave; la base corre una "
               "consulta de lectura. No se escribe nada. Tarda entre 10 y 30 segundos.")
    if st.button("Ejecutar auditoría ahora", icon=":material/play_arrow:", key="adm_auditar"):
        with st.spinner("Probando cada servicio…"):
            st.session_state["adm_auditoria"] = auditoria.ejecutar()
    r = st.session_state.get("adm_auditoria")
    if not r:
        return
    malas = [p for p in r["pruebas"] if not p["ok"]]
    resumen = (f"{len(r['pruebas']) - len(malas)} de {len(r['pruebas'])} pruebas OK en {r['seg']} s")
    (st.success if not malas else st.warning)(resumen + ("" if not malas else " · revisá las marcadas en rojo"))
    claves = "".join(f'<tr><td><code>{c["clave"]}</code></td><td>{html.escape(c["para"])}</td>'
                     f'<td>{_pill(c["cargada"], "Cargada", "Falta")}</td></tr>' for c in r["claves"])
    st.html('<div class="amb-tabla-w"><table class="amb-tabla"><thead><tr><th>Clave</th><th>Para qué</th>'
            f'<th>Estado</th></tr></thead><tbody>{claves}</tbody></table></div>')
    filas = "".join(f'<tr><td>{html.escape(p["grupo"])}</td><td>{html.escape(p["prueba"])}</td><td>{_pill(p["ok"])}</td>'
                    f'<td>{p["seg"]} s</td><td>{html.escape(p["detalle"])}</td></tr>' for p in r["pruebas"])
    st.html('<div class="amb-tabla-w"><table class="amb-tabla"><thead><tr><th>Área</th><th>Prueba</th><th>Resultado</th>'
            f'<th>Tiempo</th><th>Detalle</th></tr></thead><tbody>{filas}</tbody></table></div>')


def _kpis(lista: list[dict], conex: dict, res: dict | None) -> None:
    """Fila de 4 tarjetas: análisis guardados, promedio pieza nueva, benchmark de Marfeel y usuarios en línea."""
    from services import marfeel_client as mc

    tarjetas = []
    if res and res.get("total"):
        nv, ex = res["modos"].get("nueva") or {}, res["modos"].get("existente") or {}
        tarjetas.append(("Análisis guardados", f"{res['total']:,}".replace(",", "."), "nuevos y existentes", ""))
        sub = f"{nv.get('n', 0)} análisis"
        if ex.get("promedio") is not None:
            sub += f" · existentes: {ex['promedio']}"
        tarjetas.append(("Promedio pieza nueva", str(nv.get("promedio") if nv.get("promedio") is not None else "—"), sub,
                         _clase_pts(nv.get("promedio"))))
    else:
        tarjetas += [("Análisis guardados", "0", "se acumulan con cada evaluación", ""),
                     ("Promedio pieza nueva", "—", "todavía sin análisis", "")]
    try:
        from herramientas.filtros_calidad import motor

        b = mc.benchmark()
        dias, txt = motor.antiguedad(b.get("fecha", "")) if b.get("fecha") else (None, "")
        g = motor.indices_guardados()
        dc, tc = motor.antiguedad(g.get("fecha", "")) if g.get("filas") else (None, "sin cargar")
        clase = "no" if dias is None or dias > 2 or dc is None or dc > 7 else "ok"
        tarjetas.append(("Benchmark Marfeel", txt or "sin datos", f"30 días · Compass semanal: {tc}", clase))
    except Exception:
        tarjetas.append(("Benchmark Marfeel", "—", "no se pudo leer", "no"))
    en_linea = sum(1 for v in conex.values() if v[0])
    tarjetas.append(("Usuarios en línea", str(en_linea), f"de {len(conex)} con acceso", "ok" if en_linea else ""))
    st.html('<div class="amb-kpis">' + "".join(
        f'<div class="amb-kpi {c}"><span>{html.escape(t)}</span><b>{html.escape(v)}</b><small>{html.escape(sub)}</small></div>'
        for t, v, sub, c in tarjetas) + "</div>")


def _clase_pts(v) -> str:
    return "" if v is None else "ok" if v >= 80 else "aj" if v >= 60 else "no"


def _panel(yo: dict) -> None:
    if msg := st.session_state.pop("adm_msg", None):
        st.success(msg)
    if err := st.session_state.pop("adm_err", None):
        st.error(err)
    try:
        lista = am.listar()
    except Exception as error:
        print(f"panel admin: {type(error).__name__}: {error}")
        st.error("No se pudo leer la lista de usuarios ahora. Probá de nuevo en un momento.")
        return
    if yo["email"] == am.CUENTA_EQUIPO:
        st.info("Entraste con la contraseña del equipo porque todavía no hay administradores. Configurá "
                "ADMIN_EMAILS y ADMIN_DEFAULT_PASSWORD en Render (o aprobá a alguien y dale rol Admin): desde ese "
                "momento cada persona entra con su email.")
    conex = _conexiones(lista)
    n_pend = sum(1 for u in lista if u["estado"] == "pending")
    with st.container(key="adm_tabs"):
        t_apr, t_fil, t_eq, t_cms, t_sis = st.tabs([
            ":material/insights: Aprendizaje", ":material/tune: Filtros & Marfeel",
            ":material/group: Equipo & Permisos" + (f" · {n_pend}" if n_pend else ""),
            ":material/newspaper: CMS · Enfoques", ":material/settings: Sistema & Auditoría"])
        with t_apr:
            try:
                from herramientas.filtros_calidad import vista

                res = vista.resumen_seguro()
                _kpis(lista, conex, res)
                vista.aprendizaje(res)
            except Exception:
                logging.exception("panel admin: aprendizaje")
                st.warning("No se pudo mostrar el aprendizaje ahora.")
            st.divider()
            try:
                from services import metricool_vista

                metricool_vista.contraste()
            except Exception:
                logging.exception("panel admin: contraste Metricool")
                st.warning("No se pudo mostrar el contraste con Instagram ahora.")
            st.divider()
            try:
                from audiovisual import recorte_editorial

                recorte_editorial.vista_admin()
            except Exception:
                logging.exception("panel admin: aprendizaje audiovisual")
                st.warning("No se pudo mostrar el aprendizaje de Recorte rápido ahora.")
        with t_fil:
            try:
                from herramientas.filtros_calidad import vista

                vista.admin_config(yo)
                st.divider()
                _marfeel(yo)
                st.divider()
                vista.indices(yo)
            except Exception:
                logging.exception("panel admin: filtros y Marfeel")
                st.warning("No se pudo mostrar esta pestaña ahora.")
            st.divider()
            try:
                from services import metricool_vista

                metricool_vista.admin(yo)
            except Exception:
                logging.exception("panel admin: Metricool")
                st.warning("No se pudo mostrar la conexión con Metricool ahora.")
        with t_eq:
            _pendientes(lista)
            _usuarios(lista, yo["email"], conex)
        with t_cms:
            try:
                from enfoques_cms import panel as cms_enfoques

                cms_enfoques.mostrar()
            except Exception:
                logging.exception("panel admin: CMS Enfoques")
                st.warning("No se pudo abrir el CMS de Enfoques ahora.")
        with t_sis:
            _auditoria()
            st.divider()
            _motores()
            st.divider()
            _google_calendar()


def mostrar(yo: dict) -> None:
    if not am.puede(yo, "admin"):
        st.error("Esta sección es solo para administradores.")
        return
    _panel(yo)
