"""Panel Admin → CMS · Enfoques: listado de notas, editor por bloques, armado de portada y autores.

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
          "portada": ":material/dashboard: Armado de portada", "autores": ":material/person: Autores"}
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
      <figure><img src="{u}" alt="" style="aspect-ratio:1/1"><figcaption>Cuadrada (grillas)</figcaption></figure>
      <figure><img src="{u}" alt="" style="aspect-ratio:16/9"><figcaption>Horizontal (destacada y nota)</figcaption></figure>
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


def _cb_fila(nid: int, accion: str) -> None:
    err = _aplicar(nid, accion)
    if err:
        _aviso("error", "Todavía no se puede publicar: " + " ".join(err) + " Abrila con «Editar» para completarla.")
        return
    publico.invalidar()
    _aviso("ok", "Publicada: ya se ve en el sitio y en la portada." if accion == "publicar"
           else "Salió del sitio y quedó como borrador.")


def _listado() -> None:
    c1, c2, c3 = st.columns([2.2, 2, 1], vertical_alignment="bottom")
    with c1:
        filtro = st.segmented_control("Estado", list(FILTROS), format_func=FILTROS.get, default="todas",
                                      key="enf_filtro", label_visibility="collapsed") or "todas"
    with c2:
        buscar = st.text_input("Buscar por título", key="enf_buscar", placeholder="Buscar por título",
                               label_visibility="collapsed")
    with c3:
        st.button("Nueva nota", icon=":material/add:", type="primary", key="enf_nueva", on_click=_abrir,
                  args=(None,), use_container_width=True)
    notas = datos.listar(None if filtro == "todas" else filtro, buscar)
    if not notas:
        SS["enf_visibles"] = []
        if filtro == "todas" and not buscar and not datos.listar():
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
                x = st.columns([1.5, 1.25, 1, 1.15], vertical_alignment="center")
                x[0].button(f"Publicar seleccionadas ({len(sel)})", type="primary", icon=":material/public:",
                            key="enf_m_pub", on_click=_cb_masivo, args=("publicar",), use_container_width=True)
                x[1].button("Pasar a borrador", key="enf_m_bor", on_click=_cb_masivo, args=("draft",),
                            use_container_width=True)
                x[2].button("Archivar", key="enf_m_arch", on_click=_cb_masivo, args=("archived",),
                            use_container_width=True)
                x[3].button("Cancelar selección", key="enf_m_no", on_click=_limpiar_seleccion,
                            use_container_width=True)
        else:
            b1.caption("Tildá notas para publicarlas, pasarlas a borrador o archivarlas juntas.")
    for n in notas:
        with st.container(border=True, key=f"enf_fila_{n['id']}"):
            s, a, b = st.columns([0.32, 5, 3.4], vertical_alignment="center")
            s.checkbox(f"Seleccionar «{n['title'] or 'sin título'}»", key=f"enf_sel_{n['id']}",
                       label_visibility="collapsed")
            with a:
                cab = " · ".join(x for x in (n["kicker"], n["category"]) if x)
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
    todas = sorted([x for x in datos.publicadas() if x["id"] != yo["id"]] + [yo],
                   key=lambda x: (_ts(x), x["id"]), reverse=True)
    items = [publico._item(x) for x in todas]
    por = {i["id"]: i for i in items}
    mi = f"a{yo['id']}"
    p = datos.portada()

    def fijas(lista):
        ids = [f"a{i}" for i in (lista or []) if f"a{i}" in por]
        return ids or None

    lugares, avisos = [], []
    dest = f"a{p['destacada']}" if p.get("destacada") and f"a{p['destacada']}" in por else next(
        (i["id"] for i in items if i["es_destacada"]), items[0]["id"])
    if dest == mi:
        lugares.append("Portada → Destacada principal, arriba de todo")
    elif n.get("featured_slot") == "destacada":
        avisos.append("Pediste «Destacada», pero en Armado de portada está elegida otra nota para ese lugar.")
    lat = (fijas(p.get("laterales")) or [i["id"] for i in items if i["tipo"] != "video" and i["id"] != dest])[:4]
    if mi in lat:
        lugares.append("Portada → Breves, a la derecha de la destacada")
    sec = (fijas(p.get("secundarias")) or [i["id"] for i in items if i["tipo"] != "video" and i["id"] not in lat + [dest]])[:2]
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
    grupos = {}
    for eje in datos.EJES:
        f = fijas((p.get("ejes") or {}).get(eje))
        grupos[eje] = (f or [i["id"] for i in items if i["categoria"] == eje and i["tipo"] != "video"], bool(f))
    llenos = [g for g, _ in grupos.values() if g]
    en_lista = min(3, min(len(g) - 1 for g in llenos)) if llenos else 0
    for eje, (g, fija) in grupos.items():
        if mi in g[:1 + en_lista]:
            lugares.append(f"Portada → Columna {eje}" + (" (nota principal)" if g[0] == mi else " (en la lista)"))
        elif n.get("category") == eje and n.get("kind") != "video":
            avisos.append(f"La columna {eje} muestra {1 + en_lista} nota{'s' if en_lista else ''} para que las tres "
                          "queden parejas" + (" y usa una selección fija de «Armado de portada»." if fija else
                                              ": esta nota todavía no entra."))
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
            '.mini .tit{font-size:20px;line-height:1.2}.mini .bajada{font-size:14px;line-height:1.4;margin:.4em 0 0;color:#3a4250;'
            'display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}'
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
    vol = f'<span class="volanta">{escape(n.get("kicker") or n.get("category") or "")}</span>' if (
        n.get("kicker") or n.get("category")) else ""
    baj = f'<p class="bajada">{escape(n["subtitle"])}</p>' if n.get("subtitle") else ""
    return (f'<article class="pieza mini">{media}{vol}<h2 class="tit">{escape(n.get("title") or "Título de la nota")}'
            f"</h2>{baj}</article>")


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
        st.text_input("Volanta", value=n0["kicker"], key=_k("kicker"), max_chars=60, placeholder="ENCUENTROS 2027")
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
            cats = datos.CATEGORIAS + ([n0["category"]] if n0["category"] and n0["category"] not in datos.CATEGORIAS
                                       else [])
            st.selectbox("Categoría", [""] + cats, index=([""] + cats).index(n0["category"]),
                         format_func=lambda c: c or "Elegí una", key=_k("category"),
                         help="Energía, IA & Innovación y Finanzas son las tres columnas de la portada")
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
        with st.container(border=True):
            st.markdown("**Ejes: las tres columnas simétricas**")
            st.caption("Cada columna muestra la misma cantidad de títulos (la de la columna más corta), así quedan "
                       "parejas.")
            cols = st.columns(3)
            ejes = {}
            for c, eje in zip(cols, datos.EJES):
                with c:
                    ejes[eje] = st.multiselect(eje, notas, vale((cfg.get("ejes") or {}).get(eje), notas),
                                               format_func=titulo, max_selections=4)
        if st.form_submit_button("Guardar portada", type="primary", icon=":material/save:"):
            datos.guardar_portada({"destacada": dest, "laterales": lat, "secundarias": sec, "videos": vid,
                                   "ejes": ejes, "capsula": cap}, _yo())
            publico.invalidar()
            _aviso("ok", "Portada guardada: ya se ve así en el sitio.")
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

    st.markdown(iconos.barra("CMS · Enfoques", "Notas, portada y autores del sitio de Enfoques", "cms"),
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
        else:
            _autores()
    except Exception:
        logging.exception("CMS Enfoques")
        st.error("El CMS no pudo leer la base ahora. Probá de nuevo en un momento: no se perdió nada de lo guardado.")
