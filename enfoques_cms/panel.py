"""Panel Admin → CMS · Enfoques: listado de notas, editor por bloques, armado de portada,
eventos, zócalo en curso, menú «Enfoques 2027» y autores.

Todo corre dentro de un @st.fragment: escribir o mover un bloque no recarga el resto del Panel Admin.
Los botones que cambian datos usan callbacks (on_click), así pueden tocar el estado de los widgets antes de dibujarlos.
"""
from __future__ import annotations

import logging
import uuid
from datetime import date, datetime
from html import escape
from zoneinfo import ZoneInfo

import streamlit as st

from enfoques_cms import datos, publico, storage

ZONA = ZoneInfo("America/Argentina/Buenos_Aires")
VISTAS = {"lista": ":material/list: Notas", "editor": ":material/edit_note: Editor",
          "portada": ":material/dashboard: Armado de portada", "eventos": ":material/event: Eventos",
          "sitio": ":material/campaign: Zócalo y menú", "autores": ":material/person: Autores"}
FILTROS = {"todas": "Todas", "draft": "Borradores", "published": "Publicadas", "archived": "Archivadas"}
CAMPOS = ("kicker", "title", "subtitle", "slug", "category", "kind", "featured_slot", "author_id", "cover_image_url",
          "vertical_video_url", "seo_title", "seo_description")
SS = st.session_state


def base_visible() -> str:
    """Dónde se abre el sitio hoy. Con ENFOQUES_BASE_URL cargada en Render (dominio propio activo) es ese dominio;
    mientras tanto, la dirección de la app + /enfoques (la canónica igual apunta al dominio propio)."""
    import os

    if os.getenv("ENFOQUES_BASE_URL", "").strip():
        return publico.BASE
    try:
        from agenda_editorial.pagina import _base_url

        return f"{_base_url()}{publico.PREFIJO}"
    except Exception:
        return publico.PREFIJO


def url_visible(slug: str) -> str:
    return f"{base_visible()}/nota/{slug}"


# ---------------------------------------------------------------- estado y mensajes
def _aviso(tipo: str, texto: str) -> None:
    SS["enf_msg"] = (tipo, texto)


def _mostrar_aviso() -> None:
    if m := SS.pop("enf_msg", None):
        (st.success if m[0] == "ok" else st.error if m[0] == "error" else st.info)(m[1])


def _yo() -> str:
    return (SS.get("usuario") or {}).get("email", "")


def _k(campo: str) -> str:
    return f"enf_{SS['enf_ed']['tok']}_{campo}"


def _abrir(nid: int | None, cambiar_vista: bool = True) -> None:
    """Carga una nota (o una nueva) en el editor con claves de widgets nuevas."""
    n = datos.obtener(nid) if nid else None
    if nid and not n:
        _aviso("error", "Esa nota ya no existe.")
        return
    n = n or {"id": None, "kicker": "", "title": "", "subtitle": "", "slug": "", "category": "", "kind": "nota",
              "featured_slot": "", "author_id": None, "cover_image_url": "", "vertical_video_url": "",
              "seo_title": "", "seo_description": "", "status": "draft", "published_at": "",
              "body_blocks": [{"tipo": "parrafo", "texto": ""}]}
    SS["enf_ed"] = {"id": n["id"], "tok": uuid.uuid4().hex[:6], "n": n,
                    "bloques": [{**b, "uid": uuid.uuid4().hex[:8]} for b in n["body_blocks"]]}
    if cambiar_vista:  # desde un botón (callback); dentro de la corrida el selector ya está dibujado
        SS["enf_vista"] = "editor"


def _recoger() -> dict:
    """La nota tal como está en los campos del editor."""
    ed = SS["enf_ed"]
    n = dict(ed["n"])
    for c in CAMPOS:
        n[c] = SS.get(_k(c), n.get(c))
    n["slug"] = (n.get("slug") or "").strip().lower()
    fecha = SS.get(_k("fecha"))
    if isinstance(fecha, date):
        n["published_at"] = datetime(fecha.year, fecha.month, fecha.day, 12, tzinfo=ZONA).isoformat()
    elif not n.get("published_at"):
        n["published_at"] = None
    bloques = []
    for b in ed["bloques"]:
        u = b["uid"]
        x = {"tipo": b["tipo"]}
        for campo in ("texto", "src", "epigrafe", "autor", "poster"):
            v = SS.get(f"enf_b_{u}_{campo}", b.get(campo, ""))
            if v:
                x[campo] = v.strip() if isinstance(v, str) else v
        bloques.append(x)
    n["body_blocks"] = bloques
    return n


# ---------------------------------------------------------------- callbacks del editor
def _cb_guardar(publicar: bool = False) -> None:
    ed = SS["enf_ed"]
    n = _recoger()
    if not n["slug"]:
        n["slug"] = datos.slugify(n["title"])
    nid, err = datos.guardar(n, _yo(), ed["id"])
    if err:
        _aviso("error", "No se guardó: " + " ".join(err))
        return
    ed["id"] = nid
    ed["n"] = datos.obtener(nid)
    SS[_k("slug")] = ed["n"]["slug"]
    if publicar:
        err = datos.publicar(nid, _yo())
        if err:
            _aviso("error", "Quedó guardada como borrador, pero todavía no se puede publicar: " + " ".join(err))
            ed["n"] = datos.obtener(nid)
            return
        ed["n"] = datos.obtener(nid)
        publico.invalidar()
        _aviso("ok", f"Publicada: ya se ve en {url_visible(ed['n']['slug'])} y la portada se actualizó.")
        return
    if ed["n"]["status"] == "published":
        publico.invalidar()
        _aviso("ok", "Cambios guardados: la nota publicada ya se ve actualizada.")
    else:
        _aviso("ok", "Borrador guardado.")


def _cb_estado(estado: str, texto: str) -> None:
    ed = SS["enf_ed"]
    if not ed["id"]:
        return
    datos.cambiar_estado(ed["id"], estado, _yo())
    ed["n"] = datos.obtener(ed["id"])
    publico.invalidar()
    _aviso("ok", texto)


def _cb_eliminar() -> None:
    ed = SS["enf_ed"]
    if ed["id"]:
        datos.eliminar(ed["id"], _yo())
        publico.invalidar()
    SS.pop("enf_ed", None)
    SS["enf_vista"] = "lista"
    _aviso("ok", "La nota se eliminó.")


def _ir(vista: str) -> None:
    SS["enf_vista"] = vista


def _cb_slug_desde_titulo() -> None:
    SS[_k("slug")] = datos.slugify(SS.get(_k("title"), ""))


def _cb_evento_nuevo() -> None:
    nombre, err = datos.crear_evento(SS.get(_k("ev_nuevo")) or "", _yo())
    if err:
        _aviso("error", err)
        return
    SS[_k("category")] = nombre
    SS[_k("ev_nuevo")] = ""
    publico.invalidar()
    _aviso("ok", f"Evento «{nombre}» elegido. Guardá la nota para que quede asignado.")


def _cb_bloque_mover(i: int, paso: int) -> None:
    b = SS["enf_ed"]["bloques"]
    j = i + paso
    if 0 <= j < len(b):
        b[i], b[j] = b[j], b[i]


def _cb_bloque_quitar(i: int) -> None:
    SS["enf_ed"]["bloques"].pop(i)


def _cb_bloque_sumar() -> None:
    tipo = SS.get(_k("tipo_nuevo"), "parrafo")
    SS["enf_ed"]["bloques"].append({"tipo": tipo, "uid": uuid.uuid4().hex[:8]})


def _cb_subir(clave_archivo: str, clave_destino: str, es_video: bool = False) -> None:
    f = SS.get(clave_archivo)
    if not f:
        _aviso("error", "Elegí un archivo primero.")
        return
    try:
        if es_video:
            SS[clave_destino] = storage.subir_video(f.getvalue(), f.name)
        else:
            SS[clave_destino] = storage.subir_imagen(f.getvalue(), f.name)["url"]
        _aviso("ok", f"«{f.name}» quedó subido y optimizado.")
    except storage.ErrorStorage as e:
        _aviso("error", str(e))
    except Exception:
        logging.exception("enfoques: subida")
        _aviso("error", "No se pudo subir el archivo ahora. Probá de nuevo o pegá la URL.")


# ---------------------------------------------------------------- piezas visuales
def _estado_badge(estado: str) -> str:
    color = {"published": "green", "draft": "orange", "archived": "gray"}.get(estado, "gray")
    return f":{color}-badge[{datos.ESTADOS.get(estado, estado)}]"


def _fecha_corta(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso).astimezone(ZONA)
        return d.strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return "sin fecha"


def _subida(etiqueta: str, destino: str, tipos: list[str], es_video: bool = False) -> None:
    if not storage.proveedor():
        return
    c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
    with c1:
        clave = destino + "_archivo"
        st.file_uploader(etiqueta, type=tipos, key=clave, label_visibility="collapsed")
    with c2:
        st.button("Subir", key=destino + "_subir", on_click=_cb_subir, args=(clave, destino, es_video),
                  use_container_width=True)


def _vista_portada(url: str) -> None:
    if not url:
        st.caption("Sin foto de portada todavía.")
        return
    u = escape(url)
    st.html(f"""<div class="enf-recortes">
      <figure style="grid-column:1/-1"><img src="{u}" alt="" style="aspect-ratio:16/9;width:100%"><figcaption>Así se recorta en el sitio (16:9)</figcaption></figure>
    </div>""")


def _vista_seo(n: dict) -> None:
    titulo = n.get("seo_title") or n.get("title") or "Título de la nota"
    desc = n.get("seo_description") or n.get("subtitle") or "La bajada aparece acá si no escribís una descripción."
    url = publico.url_nota(n.get("slug") or "url-de-la-nota")
    img = escape(n.get("cover_image_url") or "")
    st.html(f"""<div class="enf-seo">
      <p class="enf-seo-et">Google</p>
      <div class="enf-g"><span class="enf-g-url">{escape(url)}</span>
        <span class="enf-g-tit">{escape(titulo[:70])}{"…" if len(titulo) > 70 else ""}</span>
        <span class="enf-g-desc">{escape(desc[:160])}{"…" if len(desc) > 160 else ""}</span></div>
      <p class="enf-seo-et">WhatsApp</p>
      <div class="enf-w">{f'<img src="{img}" alt="">' if img else '<div class="enf-w-sin">Sin foto</div>'}
        <div><b>{escape(titulo[:90])}</b><span>{escape(desc[:110])}</span><i>{escape(publico.BASE.split("//")[-1])}</i></div></div>
    </div>""")


# ---------------------------------------------------------------- vistas
# ---------------------------------------------------------------- listado: selección múltiple y acciones masivas
ACCIONES = {"publicar": "Publicar", "draft": "Pasar a borrador", "archived": "Archivar"}


def _seleccionadas() -> list[int]:
    return [i for i in SS.get("enf_visibles", []) if SS.get(f"enf_sel_{i}")]


def _limpiar_seleccion() -> None:
    for i in SS.get("enf_visibles", []):
        SS[f"enf_sel_{i}"] = False
    SS["enf_sel_todas"] = False


def _cb_sel_todas() -> None:
    v = bool(SS.get("enf_sel_todas"))
    for i in SS.get("enf_visibles", []):
        SS[f"enf_sel_{i}"] = v


def _aplicar(nid: int, accion: str) -> list[str]:
    """Publica o cambia el estado de una nota; devuelve lo que falta si no se pudo publicar."""
    if accion == "publicar":
        return datos.publicar(nid, _yo())
    datos.cambiar_estado(nid, accion, _yo())
    return []


def _cb_masivo(accion: str) -> None:
    ids = _seleccionadas()
    if not ids:
        return
    titulos = {n["id"]: n["title"] or "(sin título)" for n in datos.listar()}
    ok, fallas = 0, []
    for nid in ids:
        err = _aplicar(nid, accion)
        if err:
            fallas.append(f"«{titulos.get(nid, nid)}»: {' '.join(err)}")
        else:
            ok += 1
    if ok:
        publico.invalidar()
    _limpiar_seleccion()
    hecho = {"publicar": "publicada", "draft": "pasada a borrador", "archived": "archivada"}[accion]
    texto = f"{ok} nota{'s' if ok != 1 else ''} {hecho}{'s' if ok != 1 else ''}." if ok else ""
    if accion == "publicar" and ok:
        texto += " La portada ya se actualizó."
    if fallas:
        texto += (" " if texto else "") + ("No se pudieron publicar: " if len(fallas) > 1 else "No se pudo publicar: ") + " · ".join(fallas)
    _aviso("error" if fallas and not ok else "ok" if not fallas else "info", texto)


def _cb_masivo_evento() -> None:
    ids, nombre = _seleccionadas(), SS.get("enf_m_evento")
    if not ids or not nombre:
        _aviso("error", "Elegí un evento para asignar.")
        return
    n = datos.asignar_evento(ids, nombre, _yo())
    publico.invalidar()
    _limpiar_seleccion()
    _aviso("ok", f"{n} nota{'s' if n != 1 else ''} en «{nombre}».")


def _cb_por_titulo(cambios: dict[int, str]) -> None:
    for nombre in dict.fromkeys(cambios.values()):
        datos.asignar_evento([i for i, v in cambios.items() if v == nombre], nombre, _yo())
    publico.invalidar()
    _aviso("ok", f"Listo: {len(cambios)} nota{'s' if len(cambios) != 1 else ''} con su evento.")


def _cb_fila(nid: int, accion: str) -> None:
    err = _aplicar(nid, accion)
    if err:
        _aviso("error", "Todavía no se puede publicar: " + " ".join(err) + " Abrila con «Editar» para completarla.")
        return
    publico.invalidar()
    _aviso("ok", "Publicada: ya se ve en el sitio y en la portada." if accion == "publicar"
           else "Salió del sitio y quedó como borrador.")


def _listado() -> None:
    eventos = datos.sitio()["eventos"]
    c1, c2, c4, c3 = st.columns([2.2, 1.5, 1.3, 1], vertical_alignment="bottom")
    with c1:
        filtro = st.segmented_control("Estado", list(FILTROS), format_func=FILTROS.get, default="todas",
                                      key="enf_filtro", label_visibility="collapsed") or "todas"
    with c2:
        buscar = st.text_input("Buscar por título", key="enf_buscar", placeholder="Buscar por título",
                               label_visibility="collapsed")
    with c3:
        st.button("Nueva nota", icon=":material/add:", type="primary", key="enf_nueva", on_click=_abrir,
                  args=(None,), use_container_width=True)
    with c4:
        ev = st.selectbox("Evento", ["", "-"] + datos.nombres_eventos(eventos), key="enf_filtro_ev",
                          format_func=lambda x: {"": "Todos los eventos", "-": "Sin evento"}.get(x, x),
                          label_visibility="collapsed")
    notas = publico.con_evento(datos.listar(None if filtro == "todas" else filtro, buscar), eventos)
    sin = [n for n in notas if not n["evento"] and n["status"] != "archived"]
    if ev:
        notas = [n for n in notas if n["evento"] == ("" if ev == "-" else ev)]
    if sin:
        sug = datos.eventos_por_titulo(sin, eventos)
        with st.container(border=True, key="enf_sin_evento"):
            a, b = st.columns([4, 1.6], vertical_alignment="center")
            a.markdown(f"**{len(sin)} nota{'s' if len(sin) != 1 else ''} sin evento.** No aparece{'n' if len(sin) != 1 else ''} "
                       "en «Notas por evento» hasta que le" + ("s" if len(sin) != 1 else "") + " asignes uno.")
            if sug:
                b.button(f"Asignar {len(sug)} según el título", key="enf_por_titulo", on_click=_cb_por_titulo, args=(sug,),
                         use_container_width=True, help=" · ".join(
                             f"{n['title'][:40]} → {sug[n['id']]}" for n in sin if n["id"] in sug))
    if not notas:
        SS["enf_visibles"] = []
        if filtro == "todas" and not buscar and not ev and not datos.listar():
            st.info("Todavía no hay notas. Podés empezar de cero con «Nueva nota» o cargar las 12 notas del piloto "
                    "como borradores para editarlas (no se publica nada solo).")
            if st.button("Cargar notas del piloto como borradores", key="enf_ejemplos"):
                n = datos.importar_ejemplos(_yo())
                _aviso("ok", f"Se cargaron {n} borradores. Revisalos y publicá los que correspondan.")
                st.rerun(scope="fragment")
        else:
            st.caption("No hay notas con ese filtro.")
        return
    SS["enf_visibles"] = [n["id"] for n in notas]
    sel = _seleccionadas()
    SS["enf_sel_todas"] = len(sel) == len(notas)  # antes de dibujarlo: refleja lo que se tildó fila por fila
    with st.container(key="enf_masivo" if sel else "enf_masivo_off"):
        b0, b1 = st.columns([1.6, 5], vertical_alignment="center")
        b0.checkbox(f"Seleccionar todas ({len(notas)})", key="enf_sel_todas", on_change=_cb_sel_todas)
        if sel:
            with b1:
                x = st.columns([1.6, 1.25, 1.25, 0.9, 1], vertical_alignment="center")
                x[0].button(f"Publicar seleccionadas ({len(sel)})", type="primary", icon=":material/public:",
                            key="enf_m_pub", on_click=_cb_masivo, args=("publicar",), use_container_width=True)
                with x[1].popover("Asignar evento", use_container_width=True):
                    st.selectbox("Evento", datos.nombres_eventos(eventos), key="enf_m_evento")
                    st.button("Asignar", type="primary", key="enf_m_ev", on_click=_cb_masivo_evento)
                x[2].button("Pasar a borrador", key="enf_m_bor", on_click=_cb_masivo, args=("draft",),
                            use_container_width=True)
                x[3].button("Archivar", key="enf_m_arch", on_click=_cb_masivo, args=("archived",),
                            use_container_width=True)
                x[4].button("Cancelar", key="enf_m_no", on_click=_limpiar_seleccion,
                            use_container_width=True)
        else:
            b1.caption("Tildá notas para publicarlas, asignarles un evento, pasarlas a borrador o archivarlas juntas.")
    for n in notas:
        with st.container(border=True, key=f"enf_fila_{n['id']}"):
            s, a, b = st.columns([0.32, 5, 3.4], vertical_alignment="center")
            s.checkbox(f"Seleccionar «{n['title'] or 'sin título'}»", key=f"enf_sel_{n['id']}",
                       label_visibility="collapsed")
            with a:
                cab = " · ".join(x for x in (n["kicker"], n["evento"] or "sin evento") if x)
                st.markdown(f"{_estado_badge(n['status'])} **{escape(n['title']) or '(sin título)'}**")
                fecha = _fecha_corta(n["published_at"]) if n["status"] == "published" else (
                    "editada " + _fecha_corta(n["updated_at"]))
                st.caption(" · ".join(x for x in (cab, f"/nota/{n['slug']}", fecha) if x))
            with b:
                x1, x2, x3, x4 = st.columns([1, 1.35, 0.85, 0.85])
                x1.button("Editar", key=f"enf_ed_{n['id']}", on_click=_abrir, args=(n["id"],),
                          use_container_width=True)
                url = url_visible(n["slug"])
                if n["status"] == "published":
                    x2.button("Despublicar", key=f"enf_dp_{n['id']}", on_click=_cb_fila, args=(n["id"], "draft"),
                              use_container_width=True, help="Sale del sitio y queda como borrador")
                    x3.link_button("Ver", url, use_container_width=True, help="Abre la nota publicada")
                    with x4.popover("URL", use_container_width=True):
                        st.caption("Tocá el ícono para copiar")
                        st.code(url, language=None)
                else:
                    x2.button("Publicar", key=f"enf_pb_{n['id']}", type="primary", on_click=_cb_fila,
                              args=(n["id"], "publicar"), use_container_width=True)
                    x3.button("Ver", key=f"enf_ver_{n['id']}", disabled=True, use_container_width=True,
                              help="Se puede ver cuando esté publicada")
                    x4.button("URL", key=f"enf_url_{n['id']}", disabled=True, use_container_width=True)


def _bloques() -> None:
    bloques = SS["enf_ed"]["bloques"]
    st.markdown("**Cuerpo de la nota**")
    if not bloques:
        st.caption("Sin bloques: sumá uno abajo.")
    for i, b in enumerate(bloques):
        u = b["uid"]
        with st.container(border=True, key=f"enf_blq_{u}"):
            t, m1, m2, m3 = st.columns([6, 0.7, 0.7, 0.7], vertical_alignment="center")
            t.caption(f"{i + 1} · {datos.TIPOS_BLOQUE.get(b['tipo'], b['tipo'])}")
            m1.button("", icon=":material/arrow_upward:", key=f"enf_up_{u}", on_click=_cb_bloque_mover,
                      args=(i, -1), disabled=i == 0, help="Subir")
            m2.button("", icon=":material/arrow_downward:", key=f"enf_dn_{u}", on_click=_cb_bloque_mover,
                      args=(i, 1), disabled=i == len(bloques) - 1, help="Bajar")
            m3.button("", icon=":material/close:", key=f"enf_x_{u}", on_click=_cb_bloque_quitar, args=(i,),
                      help="Quitar el bloque")
            tipo = b["tipo"]
            if tipo == "parrafo":
                st.text_area("Texto", value=b.get("texto", ""), key=f"enf_b_{u}_texto", height=150,
                             label_visibility="collapsed", placeholder="Texto. Dejá una línea en blanco entre párrafos.")
            elif tipo == "subtitulo":
                st.text_input("Subtítulo", value=b.get("texto", ""), key=f"enf_b_{u}_texto",
                              label_visibility="collapsed", placeholder="Subtítulo intermedio")
            elif tipo == "cita":
                st.text_area("Cita", value=b.get("texto", ""), key=f"enf_b_{u}_texto", height=90,
                             label_visibility="collapsed", placeholder="La frase, sin comillas")
                st.text_input("Quién lo dice", value=b.get("autor", ""), key=f"enf_b_{u}_autor",
                              placeholder="Nombre y cargo (opcional)")
            elif tipo in ("imagen", "video_vertical"):
                es_video = tipo == "video_vertical"
                _subida("Archivo", f"enf_b_{u}_src", list(storage.TIPOS_VIDEO) if es_video else
                        ["jpg", "jpeg", "png", "webp"], es_video)
                st.text_input("URL del archivo", value=b.get("src", ""), key=f"enf_b_{u}_src",
                              placeholder="https://… (o subilo arriba)")
                st.text_input("Epígrafe", value=b.get("epigrafe", ""), key=f"enf_b_{u}_epigrafe",
                              placeholder="Epígrafe (opcional)")
                src = SS.get(f"enf_b_{u}_src") or ""
                if src and not es_video:
                    st.html(f'<img class="enf-mini" src="{escape(src)}" alt="">')
    c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
    c1.selectbox("Tipo de bloque", list(datos.TIPOS_BLOQUE), format_func=datos.TIPOS_BLOQUE.get,
                 key=_k("tipo_nuevo"), label_visibility="collapsed")
    c2.button("Agregar bloque", icon=":material/add:", key=_k("sumar"), on_click=_cb_bloque_sumar,
              use_container_width=True)


# ---------------------------------------------------------------- vista previa en el sitio
def _ts(n: dict) -> float:
    try:
        return datetime.fromisoformat(n.get("published_at") or "").timestamp()
    except (TypeError, ValueError):
        return datetime.now(ZONA).timestamp()


def _ubicacion(n: dict) -> tuple[list[str], list[str]]:
    """Dónde va a aparecer la nota en la portada, con las mismas reglas que arma la portada (piloto.js)."""
    yo = {**n, "id": n.get("id") or 0, "status": "published"}
    if not yo.get("published_at"):
        yo["published_at"] = datetime.now(ZONA).isoformat()
    eventos = datos.sitio()["eventos"]
    todas = sorted([x for x in datos.publicadas() if x["id"] != yo["id"]] + [yo],
                   key=lambda x: (_ts(x), x["id"]), reverse=True)
    publico.con_evento(todas, eventos)
    items = [publico._item(x) for x in todas]
    por = {i["id"]: i for i in items}
    mi = f"a{yo['id']}"
    p = datos.portada()

    def fijas(lista):
        ids = [f"a{i}" for i in (lista or []) if f"a{i}" in por]
        return ids or None

    lugares, avisos = [], []
    lugar = publico.reparto(todas, p)
    dest, lat, sec = f"a{lugar['destacada']}", [f"a{i}" for i in lugar["laterales"]], [f"a{i}" for i in lugar["secundarias"]]
    if dest == mi:
        lugares.append("Portada → Destacada principal, arriba de todo")
    elif n.get("featured_slot") == "destacada":
        avisos.append("Pediste «Destacada», pero en Armado de portada está elegida otra nota para ese lugar.")
    if mi in lat:
        lugares.append("Portada → Columna derecha")
    if mi in sec:
        lugares.append("Portada → Notas secundarias, debajo de la destacada")
    if p.get("capsula") and p.get("capsula") == n.get("id"):
        lugares.append("Portada → Cápsulas (video vertical)")
    fv = fijas(p.get("videos"))
    vids = (fv or [i["id"] for i in items if i["tipo"] == "video"])[:4]
    if mi in vids:
        lugares.append("Portada → Videos")
    elif n.get("kind") == "video" and fv:
        avisos.append("La sección Videos usa una selección fija: sumala en «Armado de portada» para que aparezca.")
    if yo["evento"]:
        lugares.append(f"Notas por evento → {yo['evento']}, y en /evento/{yo['evento_slug']}")
    else:
        avisos.append("Sin evento no aparece en «Notas por evento»: elegilo en «Ubicación y datos».")
    return lugares, avisos


def _doc_enfoques(cuerpo: str, fondo: str = "#fff") -> str:
    """Una página mínima con las hojas de estilo reales del sitio (tipografías, colores y reproductor)."""
    pref = publico.PREFIJO
    return (f'<!DOCTYPE html><html lang="es"><head><meta charset="UTF-8">'
            '<link href="https://fonts.googleapis.com/css2?family=Lato:wght@400;700;900&family=Source+Serif+4:ital,'
            'wght@0,600;0,700;1,600&display=swap" rel="stylesheet">'
            f'<link rel="stylesheet" href="{pref}/piloto.css"><link rel="stylesheet" href="{pref}/nota.css">'
            f'<style>body{{margin:0;background:{fondo};overflow:hidden}}.mini{{padding:12px}}'
            '.mini .media,.mini .n-video{margin:0 0 10px}.mini .media img{aspect-ratio:16/9;width:100%;object-fit:cover;display:block}'
            '.mini .n-video.v916{width:46%;margin-inline:auto}'
            '.mini{height:auto}'
            '.mini .sin{aspect-ratio:16/9;display:grid;place-items:center;background:#EEF2F8;color:#5A6478;'
            'font:700 12px/1 Lato,sans-serif;letter-spacing:.08em;text-transform:uppercase;margin:0 0 10px}'
            f'</style></head><body>{cuerpo}</body></html>')


def _tarjeta_sitio(n: dict) -> str:
    video = n.get("vertical_video_url") if n.get("kind") == "video" else ""
    foto = n.get("cover_image_url") or (publico.miniatura_youtube(video) if video else "")
    if video:
        media = publico.video_html(video, foto, n.get("title", ""), publico.PREFIJO)
    elif foto:
        media = f'<figure class="media"><img src="{escape(foto)}" alt=""></figure>'
    else:
        media = '<div class="sin">Sin foto de portada</div>'
    return (f'<article class="tarjeta mini">{media}<span class="volanta">{escape(n.get("kicker") or "Volanta")}</span>'
            f'<h2 class="tit">{escape(n.get("title") or "Título de la nota")}</h2></article>')


@st.dialog("Vista previa de la nota", width="large")
def _preview_completa(n: dict) -> None:
    import streamlit.components.v1 as components

    st.caption("Así se va a ver la página de la nota en el sitio. Los cambios sin guardar ya están incluidos.")
    x = {"author_name": "", "author_role": "", "updated_at": "", **n}
    if not x.get("published_at"):
        x["published_at"] = datetime.now(ZONA).isoformat()
    if x.get("author_id"):
        a = next((a for a in datos.autores() if a["id"] == x["author_id"]), None)
        if a:
            x["author_name"], x["author_role"] = a["name"], a.get("role", "")
    html = publico.nota_html(x, publico.PREFIJO, False).decode()
    components.html(html, height=680, scrolling=True)


def _vista_sitio(n: dict) -> None:
    import streamlit.components.v1 as components

    with st.container(border=True, key="enf_lado_preview"):
        st.markdown("**Vista previa en el sitio**")
        lugares, avisos = _ubicacion(n)
        intro = "Aparece en:" if n.get("status") == "published" else "Cuando la publiques, aparece en:"
        filas = "".join(f"<li>{escape(l)}</li>" for l in lugares) or (
            "<li>Solo en su página: con lo publicado hoy no entra en la portada.</li>")
        pagina = f"Página propia: /nota/{escape(n.get('slug') or datos.slugify(n.get('title') or '') or '…')}"
        st.html(f'<div class="enf-donde"><b>{intro}</b><ul>{filas}<li class="enf-pag">{pagina}</li></ul></div>')
        for a in avisos:
            st.caption(a)
        alto = 420 if n.get("kind") == "video" and publico.formato_video(n.get("vertical_video_url", "")) == "9:16" else 340
        components.html(_doc_enfoques(_tarjeta_sitio(n)), height=alto)
        if st.button("Ver la nota completa", icon=":material/visibility:", key=_k("prev"),
                     use_container_width=True):
            _preview_completa(n)


# ---------------------------------------------------------------- editor
def _cb_video_url() -> None:
    if (SS.get(_k("vertical_video_url")) or "").strip() and SS.get(_k("kind")) != "video":
        SS[_k("kind")] = "video"
        _aviso("info", "Pasó a Tipo «Video» para que el video se vea en la nota y en la portada.")


def _media(n0: dict) -> None:
    import streamlit.components.v1 as components

    with st.container(border=True, key="enf_media"):
        st.markdown("**Foto de portada y video**")
        f, v = st.columns(2, gap="medium")
        with f:
            if not storage.proveedor():
                st.caption("Por ahora se pega la URL. Para subir archivos desde acá falta conectar el storage "
                           "(R2 o Cloudinary) en Render.")
            _subida("Foto de portada", _k("cover_image_url"), ["jpg", "jpeg", "png", "webp"])
            st.text_input("URL de la foto", value=n0["cover_image_url"], key=_k("cover_image_url"),
                          placeholder="https://…")
            _vista_portada(SS.get(_k("cover_image_url")) or "")
        with v:
            _subida("Video", _k("vertical_video_url"), list(storage.TIPOS_VIDEO), True)
            st.text_input("Video (YouTube o .mp4)", value=n0["vertical_video_url"], key=_k("vertical_video_url"),
                          placeholder="https://www.youtube.com/watch?v=…", on_change=_cb_video_url,
                          help="Un link de YouTube (watch, youtu.be o Shorts) o un archivo .mp4, .webm o .mov")
            url = (SS.get(_k("vertical_video_url")) or "").strip()
            if url:
                fmt = publico.formato_video(url)
                st.caption(("YouTube" if publico.youtube_id(url) else "Archivo de video") + " · "
                           + ("vertical 9:16" if fmt == "9:16" else "horizontal 16:9"))
                components.html(_doc_enfoques(publico.video_html(url, SS.get(_k("cover_image_url")) or "", "",
                                                                 publico.PREFIJO), "transparent"),
                                height=420 if fmt == "9:16" else 230)
            else:
                st.caption("Opcional. Si pegás un video, la nota pasa a Tipo «Video».")


def _editor() -> None:
    if "enf_ed" not in SS:
        st.info("Elegí una nota del listado o creá una nueva.")
        st.button("Nueva nota", icon=":material/add:", type="primary", key="enf_nueva2", on_click=_abrir, args=(None,))
        return
    ed = SS["enf_ed"]
    n0 = ed["n"]
    estado = n0["status"]
    cab = st.columns([1.2, 4, 1.4], vertical_alignment="center")
    cab[0].button("Notas", icon=":material/arrow_back:", key="enf_volver", on_click=_ir, args=("lista",),
                  use_container_width=True)
    cab[1].markdown(f"{_estado_badge(estado)} &nbsp; **{'Nueva nota' if not ed['id'] else 'Editando'}**")
    if ed["id"] and estado == "published":
        cab[2].link_button("Ver publicada", url_visible(n0["slug"]), icon=":material/open_in_new:",
                           use_container_width=True)
    with st.container(key="enf_ed_grid"):
        izq, der = st.columns([1.4, 1], gap="large")
    with izq:
        st.text_input("Volanta", value=n0["kicker"], key=_k("kicker"), max_chars=60, placeholder="CITA DE CEOS",
                      help="En las tarjetas de la portada se ven solo la foto, esta volanta y el título")
        with st.container(key="enf_tit_box"):
            st.text_area("Título", value=n0["title"], key=_k("title"), height=86, max_chars=160)
        st.text_area("Bajada", value=n0["subtitle"], key=_k("subtitle"), height=80, max_chars=320)
        _media(n0)
        _bloques()
    with der:
        with st.container(border=True, key="enf_lado_pub"):
            st.markdown("**Publicación**")
            if estado == "published":
                st.button("Guardar cambios", type="primary", icon=":material/save:", key=_k("g"),
                          on_click=_cb_guardar, use_container_width=True)
                st.button("Despublicar (pasa a borrador)", key=_k("despub"), on_click=_cb_estado,
                          args=("draft", "La nota salió del sitio y quedó como borrador."), use_container_width=True)
            else:
                st.button("Publicar", type="primary", icon=":material/public:", key=_k("pub"), on_click=_cb_guardar,
                          args=(True,), use_container_width=True)
                st.button("Guardar borrador", icon=":material/save:", key=_k("g"), on_click=_cb_guardar,
                          use_container_width=True)
            if ed["id"]:
                p1, p2 = st.columns(2)
                if estado != "archived":
                    p1.button("Archivar", key=_k("arch"), on_click=_cb_estado,
                              args=("archived", "Nota archivada: no se ve en el sitio."), use_container_width=True)
                else:
                    p1.button("Restaurar", key=_k("rest"), on_click=_cb_estado,
                              args=("draft", "La nota volvió a borradores."), use_container_width=True,
                              help="Vuelve a borradores")
                with p2.popover("Eliminar", icon=":material/delete_outline:", use_container_width=True):
                    st.caption("Se borra de la base para siempre y no se puede deshacer. Si solo querés sacarla del "
                               "sitio, usá «Archivar».")
                    st.button("Eliminar definitivamente", type="primary", key=_k("del"), on_click=_cb_eliminar)
        with st.container(border=True, key="enf_lado_datos"):
            st.markdown("**Ubicación y datos**")
            eventos = datos.sitio()["eventos"]
            ev0 = datos.evento_por_nombre(n0["category"], eventos)
            SS.setdefault(_k("category"), ev0["nombre"] if ev0 else "")
            v1, v2 = st.columns([3, 1.5], vertical_alignment="bottom")
            v1.selectbox("Evento", [""] + datos.nombres_eventos(eventos), format_func=lambda c: c or "Elegí uno",
                         key=_k("category"), help="Agrupa la nota en la portada y en su página de evento")
            with v2.popover("Nuevo", use_container_width=True):
                st.text_input("Nombre del evento", key=_k("ev_nuevo"), max_chars=60, placeholder="Canna B2B")
                st.button("Crear y elegir", type="primary", key=_k("ev_crear"), on_click=_cb_evento_nuevo)
            c1, c2 = st.columns(2)
            c1.selectbox("Tipo", list(datos.TIPOS_NOTA), index=list(datos.TIPOS_NOTA).index(n0["kind"]),
                         format_func=datos.TIPOS_NOTA.get, key=_k("kind"))
            c2.selectbox("Lugar fijo", list(datos.LUGARES), index=list(datos.LUGARES).index(n0["featured_slot"] or ""),
                         format_func=lambda k: {"": "Ninguno", "destacada": "Destacada",
                                                "carrusel": "Carrusel"}.get(k, datos.LUGARES.get(k, k)),
                         key=_k("featured_slot"), help="Destacada: arriba de todo. Carrusel: suma sus fotos al "
                                                       "carrusel de la destacada.")
            aut = datos.autores()
            ids = [None] + [a["id"] for a in aut]
            nombres = {a["id"]: a["name"] for a in aut}
            c3, c4 = st.columns(2)
            c3.selectbox("Autor", ids, index=ids.index(n0["author_id"]) if n0["author_id"] in ids else 0,
                         format_func=lambda i: nombres.get(i, "Sin firma"), key=_k("author_id"),
                         help="Se suman en la vista «Autores»")
            fecha = None
            if n0.get("published_at"):
                try:
                    fecha = datetime.fromisoformat(n0["published_at"]).astimezone(ZONA).date()
                except ValueError:
                    fecha = None
            c4.date_input("Fecha", value=fecha, key=_k("fecha"), format="DD/MM/YYYY",
                          help="Vacía: se pone sola al publicar")
            s1, s2 = st.columns([5, 1], vertical_alignment="bottom")
            s1.text_input("URL de la nota", value=n0["slug"], key=_k("slug"), placeholder="se-arma-con-el-titulo",
                          help="Solo minúsculas, números y guiones. Cambiarla en una nota publicada rompe los links "
                               "ya compartidos.")
            s2.button("", icon=":material/autorenew:", key=_k("slug_auto"), on_click=_cb_slug_desde_titulo,
                      help="Armarla con el título")
            st.caption(publico.url_nota(SS.get(_k("slug")) or "…"))
        actual = _recoger()
        _vista_sitio(actual)
        with st.expander("SEO y redes", icon=":material/travel_explore:"):
            st.text_input("Título para Google", value=n0["seo_title"], key=_k("seo_title"), max_chars=70,
                          help="Vacío: usa el título")
            st.text_area("Descripción", value=n0["seo_description"], key=_k("seo_description"), max_chars=170,
                         height=80, help="Vacía: usa la bajada")
            _vista_seo(_recoger())


def _portada() -> None:
    pub = datos.publicadas()
    if not pub:
        st.info("Cuando haya notas publicadas, acá elegís cuáles van en cada lugar de la portada.")
        return
    info = datos.portada_info()
    cfg = info["config"]
    por_id = {n["id"]: n for n in pub}
    titulo = lambda i: (por_id[i]["title"][:80] if i in por_id else "")  # noqa: E731
    notas = [n["id"] for n in pub if n["kind"] != "video"]
    videos = [n["id"] for n in pub if n["kind"] == "video"]
    con_video = [n["id"] for n in pub if n["vertical_video_url"] or any(
        b.get("tipo") == "video_vertical" for b in n["body_blocks"])]

    def vale(lista, opciones):
        return [i for i in (lista or []) if i in opciones]

    st.caption("Lo que dejes vacío se completa solo con las notas más nuevas. Los cambios se ven en el sitio al guardar."
               + (f" Última vez: {_fecha_corta(info['updated_at'])}." if info["updated_at"] else ""))
    with st.form("enf_portada", border=False):
        with st.container(border=True):
            st.markdown("**Arriba de todo**")
            op = [None] + [n["id"] for n in pub]
            dest = st.selectbox("Nota destacada (con su carrusel de fotos)", op,
                                index=op.index(cfg.get("destacada")) if cfg.get("destacada") in op else 0,
                                format_func=lambda i: titulo(i) if i else "Automática (la marcada como destacada o "
                                                                          "la más nueva)")
            lat = st.multiselect("Columna derecha (hasta 4)", notas, vale(cfg.get("laterales"), notas),
                                 format_func=titulo, max_selections=4)
            sec = st.multiselect("Debajo de la destacada (2, quedan parejas)", notas, vale(cfg.get("secundarias"), notas),
                                 format_func=titulo, max_selections=2)
        with st.container(border=True):
            st.markdown("**Cápsulas y videos**")
            opc = [None] + con_video
            cap = st.selectbox("Cápsula vertical", opc,
                               index=opc.index(cfg.get("capsula")) if cfg.get("capsula") in opc else 0,
                               format_func=lambda i: titulo(i) if i else "Sin cápsula (el bloque no se muestra)",
                               help="Solo notas con video vertical")
            vid = st.multiselect("Videos (hasta 4)", videos, vale(cfg.get("videos"), videos), format_func=titulo,
                                 max_selections=4)
        st.caption("Más abajo, «Notas por evento» se arma sola con el evento de cada nota.")
        if st.form_submit_button("Guardar portada", type="primary", icon=":material/save:"):
            datos.guardar_portada({"destacada": dest, "laterales": lat, "secundarias": sec, "videos": vid,
                                   "capsula": cap}, _yo())
            publico.invalidar()
            _aviso("ok", "Portada guardada: ya se ve así en el sitio.")
            st.rerun(scope="fragment")


# ---------------------------------------------------------------- eventos
def _cb_evento_crear() -> None:
    nombre, err = datos.crear_evento(SS.get("enf_evn") or "", _yo())
    if err:
        _aviso("error", err)
        return
    SS["enf_evn"] = ""
    publico.invalidar()
    _aviso("ok", f"«{nombre}» ya se puede elegir en las notas.")


def _cb_evento_guardar(slug: str) -> None:
    err = datos.editar_evento(slug, SS.get(f"enf_evt_{slug}_n") or "", bool(SS.get(f"enf_evt_{slug}_m")), _yo())
    publico.invalidar()
    _aviso("error" if err else "ok", err or "Evento guardado: sus notas y el menú ya lo muestran así.")


def _cb_evento_quitar(slug: str, nombre: str) -> None:
    err = datos.quitar_evento(slug, _yo())
    publico.invalidar()
    _aviso("error" if err else "ok", err or f"Se quitó «{nombre}».")


def _eventos() -> None:
    eventos = datos.sitio()["eventos"]
    notas = publico.con_evento(datos.listar(), eventos)
    st.caption("Cada nota pertenece a un evento. En el sitio aparecen solo los eventos que tienen notas publicadas.")
    c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
    c1.text_input("Evento nuevo", key="enf_evn", max_chars=60, placeholder="Nombre del evento")
    c2.button("Crear evento", type="primary", icon=":material/add:", key="enf_evn_ok", on_click=_cb_evento_crear,
              use_container_width=True)
    for x in eventos:
        s = x["slug"]
        suyas = [n for n in notas if n["evento_slug"] == s]
        pub = sum(n["status"] == "published" for n in suyas)
        with st.container(border=True, key=f"enf_evt_{s}"):
            a, b, c, d = st.columns([4.4, 1.5, 1, 1], vertical_alignment="center")
            a.markdown(f"**{escape(x['nombre'])}**")
            a.caption(f"{len(suyas)} nota{'s' if len(suyas) != 1 else ''} · {pub} publicada{'s' if pub != 1 else ''}"
                      + ("" if x.get("menu", True) else " · fuera del menú"))
            if pub:
                b.link_button("Ver en el sitio", f"{base_visible()}/evento/{s}", use_container_width=True)
            with c.popover("Editar", use_container_width=True):
                st.text_input("Nombre", value=x["nombre"], key=f"enf_evt_{s}_n", max_chars=60)
                st.checkbox("Mostrar en el menú «Enfoques 2027»", value=x.get("menu", True), key=f"enf_evt_{s}_m")
                st.button("Guardar", type="primary", key=f"enf_evt_{s}_g", on_click=_cb_evento_guardar, args=(s,))
            d.button("Quitar", key=f"enf_evt_{s}_x", disabled=bool(suyas), on_click=_cb_evento_quitar,
                     args=(s, x["nombre"]), use_container_width=True,
                     help="Primero pasá sus notas a otro evento" if suyas else None)


# ---------------------------------------------------------------- zócalo del evento en curso y menú «Enfoques 2027»
COLORES_ZOCALO = {"#022AAA": "Azul Ámbito", "#0088CD": "Celeste Ámbito", "#121212": "Negro", "otro": "Otro color"}


def _zoc_actual() -> dict:
    c = SS.get("enf_z_color")
    return {"activo": bool(SS.get("enf_z_activo")), "etiqueta": SS.get("enf_z_etiqueta"), "nombre": SS.get("enf_z_nombre"),
            "bajada": SS.get("enf_z_bajada"), "url": SS.get("enf_z_url"), "boton": SS.get("enf_z_boton"),
            "color": (SS.get("enf_z_otro") if c == "otro" else c) or "#022AAA", "estilo": SS.get("enf_z_estilo") or "pleno"}


def _cb_zoc_guardar(solo_interruptor: bool = False) -> None:
    z = _zoc_actual()
    if solo_interruptor and not z["activo"]:  # apagarlo siempre se puede, aunque haya algo a medio escribir
        z = {**datos.sitio()["zocalo"], "activo": False}
    err = datos.guardar_zocalo(z, _yo())
    if err:
        if solo_interruptor:
            SS["enf_z_activo"] = False
        _aviso("error", " ".join(err))
        return
    publico.invalidar()
    _aviso("ok", "El zócalo ya está en el sitio." if z["activo"] else
           "El zócalo está apagado: no se ve en el sitio." if solo_interruptor else
           "Zócalo guardado. Está apagado: prendelo para que se vea en el sitio.")


def _cb_zoc_evento() -> None:
    e = datos.evento_por_nombre(SS.get("enf_z_ev") or "", datos.sitio()["eventos"])
    if e:
        SS["enf_z_nombre"], SS["enf_z_url"] = e["nombre"], f"/evento/{e['slug']}"


def _sitio() -> None:
    import pandas as pd
    import streamlit.components.v1 as components

    s = datos.sitio()
    z = s["zocalo"]
    with st.container(border=True, key="enf_zocalo"):
        st.markdown("**Zócalo del evento en curso**")
        fijo = z["color"].upper() if z["color"].upper() in COLORES_ZOCALO else "otro"
        for k, v in {"activo": z["activo"], "etiqueta": z["etiqueta"], "nombre": z["nombre"], "bajada": z["bajada"],
                     "url": z["url"], "boton": z["boton"], "estilo": z["estilo"], "color": fijo,
                     "otro": z["color"]}.items():
            SS.setdefault(f"enf_z_{k}", v)
        st.toggle("Mostrar en el sitio", key="enf_z_activo", on_change=_cb_zoc_guardar, args=(True,),
                  help="Se prende y se apaga al instante")
        c1, c2 = st.columns(2)
        nombres = datos.nombres_eventos(s["eventos"])
        c1.selectbox("Completar con un evento", [""] + nombres, key="enf_z_ev", on_change=_cb_zoc_evento,
                     format_func=lambda x: x or "Escribirlo a mano", help="Trae el nombre y el link a sus notas")
        c2.text_input("Nombre del evento", key="enf_z_nombre", max_chars=80, placeholder="Cita de CEOs")
        st.text_input("Bajada o fecha (opcional)", key="enf_z_bajada", max_chars=140,
                      placeholder="17 de noviembre, en vivo desde las 9.30")
        c3, c4, c5 = st.columns([2.2, 1, 1])
        c3.text_input("Link", key="enf_z_url", placeholder="https://… (especial o transmisión)")
        c4.text_input("Texto del botón", key="enf_z_boton", max_chars=28)
        c5.text_input("Indicador", key="enf_z_etiqueta", max_chars=24)
        c6, c7, c8 = st.columns([1.4, 1.6, 1], vertical_alignment="bottom")
        c6.selectbox("Color", list(COLORES_ZOCALO), format_func=COLORES_ZOCALO.get, key="enf_z_color")
        c7.segmented_control("Fondo", ["pleno", "claro"], key="enf_z_estilo",
                             format_func={"pleno": "Color pleno", "claro": "Claro"}.get)
        if SS.get("enf_z_color") == "otro":
            c8.color_picker("Elegir", key="enf_z_otro")
        actual = _zoc_actual()
        st.caption("Así se ve:")
        if actual["nombre"]:
            components.html(_doc_enfoques(publico.zocalo_html(actual, publico.PREFIJO, siempre=True)), height=80)
        else:
            st.caption("Escribí el nombre del evento para ver el zócalo.")
        st.button("Guardar zócalo", type="primary", icon=":material/save:", key="enf_z_g", on_click=_cb_zoc_guardar)
    with st.container(border=True, key="enf_menu_ciclo"):
        st.markdown("**Menú «Enfoques 2027»**")
        en_menu = [x["nombre"] for x in s["eventos"] if x.get("menu", True) and x["slug"] in {
            n["evento_slug"] for n in publico.con_evento(datos.publicadas(), s["eventos"])}]
        st.caption("Eventos de Enfoques (se suman solos cuando tienen notas publicadas): "
                   + (", ".join(en_menu) if en_menu else "todavía ninguno") + ". Se administran en la vista «Eventos».")
        st.markdown("Ediciones anteriores")
        st.caption("Editá una celda, sumá una fila abajo de todo o tildá una fila para borrarla.")
        with st.form("enf_anteriores", border=False):
            tabla = st.data_editor(pd.DataFrame(s["anteriores"], columns=["nombre", "url"]), num_rows="dynamic",
                                   use_container_width=True, hide_index=True, key="enf_ant_tabla", column_config={
                                       "nombre": st.column_config.TextColumn("Nombre", max_chars=60),
                                       "url": st.column_config.TextColumn("Link", width="large")})
            if st.form_submit_button("Guardar menú", type="primary", icon=":material/save:"):
                err = datos.guardar_anteriores(tabla.fillna("").to_dict("records"), _yo())
                if err:
                    st.error(" ".join(err))
                else:
                    SS.pop("enf_ant_tabla", None)
                    publico.invalidar()
                    _aviso("ok", "Menú guardado: ya se ve así en el sitio.")
                    st.rerun(scope="fragment")


def _autores() -> None:
    aut = datos.autores()
    if aut:
        for a in aut:
            with st.container(border=True, key=f"enf_aut_{a['id']}"):
                c1, c2 = st.columns([5, 1], vertical_alignment="center")
                c1.markdown(f"**{escape(a['name'])}**" + (f" · {escape(a['role'])}" if a["role"] else ""))
                if c2.button("Quitar", key=f"enf_aut_x_{a['id']}", use_container_width=True,
                             help="Las notas que firmaba quedan sin firma"):
                    datos.borrar_autor(a["id"])
                    _aviso("ok", f"Se quitó a {a['name']}.")
                    st.rerun(scope="fragment")
    else:
        st.caption("Todavía no hay autores. Las notas pueden salir sin firma.")
    with st.form("enf_aut_nuevo", clear_on_submit=True, border=True):
        st.markdown("**Sumar autor**")
        c1, c2 = st.columns(2)
        nombre = c1.text_input("Nombre y apellido")
        rol = c2.text_input("Rol", placeholder="Redacción, Editor de Enfoques…")
        avatar = st.text_input("Foto (URL, opcional)")
        if st.form_submit_button("Sumar", type="primary"):
            if datos.guardar_autor(nombre, rol, avatar):
                _aviso("ok", f"Se sumó a {nombre.strip()}.")
                st.rerun(scope="fragment")
            else:
                st.error("Falta el nombre.")


def _launchpad(n_pub: int, n_borr: int, info: dict) -> None:
    """Tarjeta protagonista, como la de Enfoques 2027 en Comercial: abre el sitio y copia el link."""
    import streamlit.components.v1 as components
    from comercial.pagina import COPIAR_JS

    base = base_visible()
    a = escape(base + "/", quote=True)
    mapa = escape(base + "/sitemap.xml", quote=True)
    dominio = publico.BASE.split("//")[-1]
    activo = base == publico.BASE
    chips = [f"{n_pub} publicada{'s' if n_pub != 1 else ''}", f"{n_borr} borrador{'es' if n_borr != 1 else ''}"]
    if info.get("updated_at"):
        chips.append(f"Portada al {_fecha_corta(info['updated_at'])}")
    nota = ("Se abre sin iniciar sesión, en celular o notebook." if activo else
            f"Hoy se abre desde la app. Cuando se active {dominio}, este botón va directo ahí.")
    st.html(f"""<div class="amb-lp amb-lp-cms">
  <div class="amb-lp-curvas" aria-hidden="true"><i class="c1"></i><i class="c2"></i><i class="pt"></i></div>
  <div class="amb-lp-grid">
    <div class="amb-lp-texto">
      <a class="amb-lp-marca" href="{a}" target="_blank" rel="noopener" title="Abrir el sitio de Enfoques en una pestaña nueva">
        <img class="logo" src="/ambito/enfoques-2027/logo_enfoques_blanco.png" alt="Enfoques" width="208" height="24">
      </a>
      <p class="amb-lp-tit">El sitio de <span class="brand-enfoque">Enfoques</span>, con diseño propio y sin publicidad.</p>
      <ul class="amb-lp-chips">{"".join(f"<li>{escape(c)}</li>" for c in chips)}</ul>
    </div>
    <div class="amb-lp-acciones">
      <a class="amb-lp-btn pri" href="{a}" target="_blank" rel="noopener">Abrir el sitio <span aria-hidden="true">↗</span></a>
      <div class="amb-lp-par">
        <button type="button" class="amb-lp-btn sec" data-amb-copiar="{a}">Copiar link</button>
        <a class="amb-lp-btn sec" href="{mapa}" target="_blank" rel="noopener" title="Lo que lee Google: todas las notas publicadas">Mapa del sitio</a>
      </div>
      <span class="amb-lp-nota">{escape(nota)}</span>
    </div>
  </div>
</div>""")
    with st.container(key="amb_scripts_cms"):
        components.html(COPIAR_JS, height=0)


def pagina() -> None:
    """Sección CMS de la app: barra, acceso al sitio y el panel editorial."""
    import iconos

    st.markdown(iconos.barra("CMS · Enfoques", "Notas, eventos, zócalo y portada del sitio de Enfoques", "cms"),
                unsafe_allow_html=True)
    mostrar()


@st.fragment
def mostrar() -> None:
    SS.setdefault("enf_vista", "lista")
    try:
        todas = datos.listar()
        n_notas = len(todas)
        # dentro del fragmento: los contadores se actualizan al publicar o cargar notas
        _launchpad(sum(n["status"] == "published" for n in todas), sum(n["status"] == "draft" for n in todas),
                   datos.portada_info())
        _mostrar_aviso()
        etiquetas = dict(VISTAS)
        if n_notas:
            etiquetas["lista"] = f"{VISTAS['lista']} · {n_notas}"
        vista = st.segmented_control("Vista", list(VISTAS), format_func=etiquetas.get, key="enf_vista",
                                     label_visibility="collapsed") or "lista"
        if vista == "editor" and "enf_ed" not in SS:
            _abrir(None, cambiar_vista=False)
        if vista == "lista":
            _listado()
        elif vista == "editor":
            _editor()
        elif vista == "portada":
            _portada()
        elif vista == "eventos":
            _eventos()
        elif vista == "sitio":
            _sitio()
        else:
            _autores()
    except Exception:
        logging.exception("CMS Enfoques")
        st.error("El CMS no pudo leer la base ahora. Probá de nuevo en un momento: no se perdió nada de lo guardado.")
