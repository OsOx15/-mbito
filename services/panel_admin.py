"""Vista ⚙️ Panel Admin: solicitudes pendientes, usuarios, roles y permisos por sección y por área de Planillas.

Solo la abre quien tiene rol admin (app.py no la incluye en el menú de los demás y acá se vuelve a verificar).
"""
from __future__ import annotations

import html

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
    st.markdown(f"#### Solicitudes pendientes ({len(pend)})")
    if not pend:
        st.caption("No hay pedidos de acceso esperando.")
        return
    for u in pend:
        with st.container(border=True):
            c1, c2, c3 = st.columns([5, 1.3, 1.3], vertical_alignment="center")
            c1.markdown(f"**{html.escape(u['nombre'])}** · {html.escape(u['email'])}  \n"
                        f"<small>Área: {html.escape(u['area'] or '—')} · pidió acceso el {u['creado']}</small>",
                        unsafe_allow_html=True)
            c2.button("✅ Aprobar", key=f"ap_{u['email']}", type="primary", use_container_width=True,
                      on_click=_cambiar, args=(u["email"], f"Aprobaste a {u['nombre']}."), kwargs={"estado": "approved"})
            c3.button("❌ Rechazar", key=f"re_{u['email']}", use_container_width=True,
                      on_click=_cambiar, args=(u["email"], f"Rechazaste el pedido de {u['nombre']}."),
                      kwargs={"estado": "rejected"})


def _guardar_usuario(email: str, yo: str) -> None:
    k = lambda c: st.session_state.get(f"adm_{c}_{email}")
    rol = "admin" if k("rol") == "Admin" else "user"
    if email == yo and rol != "admin":
        st.session_state["adm_err"] = "No podés sacarte el rol de admin a vos mismo."
        return
    secciones = [s for s in am.SECCIONES if k(f"s_{s}")]
    areas = [a for a, n in AREA_OPC.items() if n in (k("areas") or [])]
    _cambiar(email, "Guardaste los cambios.", rol=rol, permisos={"secciones": secciones, "areas": areas or ["todas"]})


def _suspender(email: str, yo: str, estado: str) -> None:
    if email == yo:
        st.session_state["adm_err"] = "No podés suspender tu propia cuenta."
        return
    _cambiar(email, "Cuenta suspendida." if estado == "suspended" else "Cuenta reactivada.", estado=estado)


def _clave(email: str) -> None:
    nueva = st.session_state.get(f"adm_clave_{email}", "")
    _cambiar(email, "Contraseña nueva guardada. Pasásela a la persona por un canal privado.", clave=nueva)
    st.session_state[f"adm_clave_{email}"] = ""


def _usuarios(lista: list[dict], yo: str) -> None:
    resto = [u for u in lista if u["estado"] != "pending"]
    st.markdown(f"#### Usuarios ({len(resto)})")
    filtro = st.text_input("Buscar", placeholder="Nombre o email", label_visibility="collapsed", key="adm_buscar")
    if filtro:
        f = filtro.strip().lower()
        resto = [u for u in resto if f in u["nombre"].lower() or f in u["email"]]
    for u in resto:
        e = u["email"]
        rol = "Admin" if u["rol"] == "admin" else "Usuario"
        titulo = f"{u['nombre']} · {e} · {rol} · {ESTADO_TXT.get(u['estado'], u['estado'])}"
        with st.expander(titulo):
            p = u.get("permisos") or {}
            c1, c2 = st.columns([1, 2])
            with c1:
                st.radio("Rol", ["Usuario", "Admin"], index=1 if u["rol"] == "admin" else 0, key=f"adm_rol_{e}",
                         horizontal=True)
                st.caption(f"Área declarada: {u['area'] or '—'} · alta: {u['creado']}")
            with c2:
                st.markdown("**Secciones**")
                cols = st.columns(3)
                for i, (s, n) in enumerate(am.SECCIONES.items()):
                    cols[i % 3].checkbox(n, value=s in p.get("secciones", []), key=f"adm_s_{s}_{e}")
                st.multiselect("Áreas de Planillas", list(AREA_OPC.values()),
                               default=[AREA_OPC[a] for a in p.get("areas", []) if a in AREA_OPC] or ["Todas"],
                               key=f"adm_areas_{e}")
            if u["rol"] == "admin":
                st.caption("Los admins ven todas las secciones y áreas, más este panel.")
            b1, b2, b3 = st.columns([1.2, 1.2, 2.6], vertical_alignment="bottom")
            b1.button("💾 Guardar cambios", key=f"adm_g_{e}", type="primary", use_container_width=True,
                      on_click=_guardar_usuario, args=(e, yo))
            if u["estado"] == "approved":
                b2.button("⏸️ Suspender", key=f"adm_su_{e}", use_container_width=True, on_click=_suspender,
                          args=(e, yo, "suspended"), disabled=e == yo)
            else:
                b2.button("▶️ Reactivar", key=f"adm_ra_{e}", use_container_width=True, on_click=_suspender,
                          args=(e, yo, "approved"))
            with b3:
                cc1, cc2 = st.columns([2, 1], vertical_alignment="bottom")
                cc1.text_input("Asignar contraseña nueva", type="password", key=f"adm_clave_{e}",
                               placeholder="Mínimo 8 caracteres", autocomplete="new-password")
                cc2.button("Asignar", key=f"adm_cb_{e}", use_container_width=True, on_click=_clave, args=(e,))


@st.fragment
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
    _pendientes(lista)
    st.divider()
    _usuarios(lista, yo["email"])
    if yo["email"] == am.CUENTA_EQUIPO:
        st.info("Entraste con la contraseña del equipo porque todavía no hay administradores. Configurá "
                "ADMIN_EMAILS y ADMIN_DEFAULT_PASSWORD en Render (o aprobá a alguien y dale rol Admin): desde ese "
                "momento cada persona entra con su email.")


def mostrar(yo: dict) -> None:
    if not am.puede(yo, "admin"):
        st.error("Esta sección es solo para administradores.")
        return
    _panel(yo)
