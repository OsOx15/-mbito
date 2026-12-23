"""Datos del CMS de Enfoques: notas, autores y armado de portada.

En Render todo vive en Neon (tablas nuevas, creadas con CREATE TABLE IF NOT EXISTS: no se toca ninguna existente).
Sin DATABASE_URL (pruebas en una compu) usa un SQLite local en resultados/enfoques_cms.sqlite3.
Nunca se guardan binarios: las imágenes y los videos van a un storage externo y acá queda solo la URL.

Cada cambio que afecta al sitio público (publicar, despublicar, editar una nota publicada, armar la portada) sube
`version` en enfoques_home_config: el sitio público compara esa versión y regenera su caché.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ARCHIVO_SQLITE = RAIZ / "resultados" / "enfoques_cms.sqlite3"
MOCK = RAIZ / "comercial" / "piloto" / "enfoques_cms_mock.json"

ESTADOS = {"draft": "Borrador", "published": "Publicada", "archived": "Archivada"}
TIPOS_BLOQUE = {"parrafo": "Texto", "subtitulo": "Subtítulo", "imagen": "Imagen + epígrafe", "cita": "Cita destacada",
                "video_vertical": "Video vertical"}
# Las notas se clasifican por EVENTO: el nombre va en la columna `category` y la lista se administra desde el CMS.
# De arranque, los encuentros de la agenda 2027; en el sitio solo se ven los que tienen notas publicadas.
EVENTOS_INICIALES = ["Canna B2B", "Cita de CEOs", "Futuro Sostenible", "Finanzas & Inversiones", "Riesgos & Seguros",
                     "Turismo 360°", "Innovación & IA", "Movilidad Sostenible", "Real Estate", "Energía & Minería"]
ANTERIORES_INICIALES = [
    {"nombre": "Ámbito Debate 2026", "url": "https://www.ambito.com/ambito-debate/2026"},
    {"nombre": "Ámbito Debate 2025", "url": "https://www.ambito.com/ambito-debate/2025"},
    {"nombre": "Ámbito Debate 2024", "url": "https://www.ambito.com/ambito-debate-2024"},
    {"nombre": "Ámbito Debate 2023", "url": "https://www.ambito.com/ambito-debate-2023"},
    {"nombre": "Ámbito Debate 2022", "url": "https://www.ambito.com/ambito-debate-2022"}]
ZOCALO_VACIO = {"activo": False, "etiqueta": "En curso", "nombre": "", "bajada": "", "url": "", "boton": "Ver el especial",
                "color": "#022AAA", "estilo": "pleno"}
TIPOS_NOTA = {"nota": "Nota", "video": "Video"}
LUGARES = {"": "Sin lugar fijo", "destacada": "Destacada (arriba de todo)", "carrusel": "Carrusel de la destacada"}
SLUG_OK = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")

_SQL_PG = [
    """CREATE TABLE IF NOT EXISTS enfoques_authors (
        id SERIAL PRIMARY KEY,
        name TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT '',
        avatar_url TEXT NOT NULL DEFAULT '',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now())""",
    """CREATE TABLE IF NOT EXISTS enfoques_articles (
        id SERIAL PRIMARY KEY,
        slug TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL DEFAULT '',
        subtitle TEXT NOT NULL DEFAULT '',
        kicker TEXT NOT NULL DEFAULT '',
        body_blocks JSONB NOT NULL DEFAULT '[]'::jsonb,
        cover_image_url TEXT NOT NULL DEFAULT '',
        vertical_video_url TEXT NOT NULL DEFAULT '',
        author_id INTEGER REFERENCES enfoques_authors(id) ON DELETE SET NULL,
        status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'archived')),
        featured_slot TEXT,
        seo_title TEXT NOT NULL DEFAULT '',
        seo_description TEXT NOT NULL DEFAULT '',
        published_at TIMESTAMPTZ,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        category TEXT NOT NULL DEFAULT '',
        kind TEXT NOT NULL DEFAULT 'nota',
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_by TEXT NOT NULL DEFAULT '')""",
    "CREATE INDEX IF NOT EXISTS enfoques_articles_estado ON enfoques_articles (status, published_at DESC)",
    """CREATE TABLE IF NOT EXISTS enfoques_home_config (
        id TEXT PRIMARY KEY,
        config JSONB NOT NULL DEFAULT '{}'::jsonb,
        version INTEGER NOT NULL DEFAULT 1,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_by TEXT NOT NULL DEFAULT '')""",
]


def _a_sqlite(sql: str) -> str:
    return (sql.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT").replace("JSONB", "TEXT")
            .replace("'[]'::jsonb", "'[]'").replace("'{}'::jsonb", "'{}'").replace("TIMESTAMPTZ", "TEXT")
            .replace("DEFAULT now()", "DEFAULT CURRENT_TIMESTAMP").replace(" DESC)", ")"))


_listo = False
_candado = threading.Lock()


def usa_neon() -> bool:
    try:
        import momentos_entrevista as me

        return me.usa_base_de_datos()
    except Exception:
        return False


def _q(sql: str, params: tuple | list = (), modo: str = "nada"):
    """Corre una consulta escrita para Postgres (%s, ::jsonb, now()) en Neon o en el SQLite local.
    modo: "nada" | "uno" (una fila como dict) | "todos" (lista de dicts) | "id" (RETURNING id)."""
    global _listo
    if usa_neon():
        import momentos_entrevista as me

        def trabajo(con):
            global _listo
            with con.cursor() as cur:
                if not _listo:
                    for s in _SQL_PG:
                        cur.execute(s)
                    _listo = True
                cur.execute(sql, tuple(params))
                if modo == "nada":
                    return None
                cols = [c[0] for c in cur.description] if cur.description else []
                filas = [dict(zip(cols, f)) for f in cur.fetchall()]
                if modo == "id":
                    return filas[0][cols[0]] if filas else None
                return filas[0] if modo == "uno" and filas else (None if modo == "uno" else filas)

        return me.con_reintento(trabajo)
    s = (sql.replace("%s", "?").replace("::jsonb", "").replace("now()", "CURRENT_TIMESTAMP")
         .replace(" ILIKE ", " LIKE "))
    ARCHIVO_SQLITE.parent.mkdir(parents=True, exist_ok=True)
    with _candado:
        con = sqlite3.connect(ARCHIVO_SQLITE, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            con.execute("PRAGMA foreign_keys = ON")
            if not _listo:
                for x in _SQL_PG:
                    con.execute(_a_sqlite(x))
                _listo = True
            cur = con.execute(s, tuple(params))
            filas = [dict(f) for f in cur.fetchall()] if cur.description else []
            con.commit()
        finally:
            con.close()
    if modo == "id":
        return next(iter(filas[0].values())) if filas else None
    if modo == "uno":
        return filas[0] if filas else None
    return filas if modo == "todos" else None


# ---------------------------------------------------------------- utilidades
def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, datetime):
        return (v if v.tzinfo else v.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    t = str(v).replace(" ", "T")
    try:
        d = datetime.fromisoformat(t)
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    except ValueError:
        return t


def _json(v, defecto):
    if v is None:
        return defecto
    if isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return defecto


def slugify(texto: str, largo: int = 80) -> str:
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", "-", t).strip("-")
    if len(t) > largo:
        t = t[:largo].rsplit("-", 1)[0]
    return t or "nota"


def _nota(f: dict | None) -> dict | None:
    if not f:
        return None
    n = dict(f)
    n["body_blocks"] = _json(n.get("body_blocks"), [])
    for k in ("published_at", "updated_at", "created_at"):
        n[k] = _iso(n.get(k))
    n["featured_slot"] = n.get("featured_slot") or ""
    return n


# ---------------------------------------------------------------- notas
COLUMNAS = ("slug", "title", "subtitle", "kicker", "body_blocks", "cover_image_url", "vertical_video_url", "author_id",
            "status", "featured_slot", "seo_title", "seo_description", "published_at", "category", "kind")


def listar(estado: str | None = None, buscar: str = "") -> list[dict]:
    sql = ("SELECT a.*, au.name AS author_name FROM enfoques_articles a "
           "LEFT JOIN enfoques_authors au ON au.id = a.author_id WHERE 1=1")
    p: list = []
    if estado:
        sql += " AND a.status = %s"
        p.append(estado)
    if buscar.strip():
        sql += " AND LOWER(a.title) LIKE %s"
        p.append(f"%{buscar.strip().lower()}%")
    sql += " ORDER BY COALESCE(a.published_at, a.updated_at) DESC, a.id DESC"
    return [_nota(f) for f in _q(sql, p, "todos")]


def obtener(nid: int) -> dict | None:
    return _nota(_q("SELECT * FROM enfoques_articles WHERE id = %s", (nid,), "uno"))


def por_slug(slug: str, solo_publicadas: bool = True) -> dict | None:
    sql = ("SELECT a.*, au.name AS author_name, au.role AS author_role, au.avatar_url AS author_avatar "
           "FROM enfoques_articles a LEFT JOIN enfoques_authors au ON au.id = a.author_id WHERE a.slug = %s")
    if solo_publicadas:
        sql += " AND a.status = 'published'"
    return _nota(_q(sql, (slug,), "uno"))


def publicadas() -> list[dict]:
    sql = ("SELECT a.*, au.name AS author_name FROM enfoques_articles a LEFT JOIN enfoques_authors au "
           "ON au.id = a.author_id WHERE a.status = 'published' ORDER BY a.published_at DESC, a.id DESC")
    return [_nota(f) for f in _q(sql, (), "todos")]


def slug_libre(slug: str, nid: int | None = None) -> bool:
    f = _q("SELECT id FROM enfoques_articles WHERE slug = %s", (slug,), "uno")
    return f is None or (nid is not None and f["id"] == nid)


def validar(n: dict, nid: int | None = None, para_publicar: bool = False) -> list[str]:
    """Errores en español. Para guardar un borrador alcanza con un slug válido y libre; para publicar, además, los
    campos que necesita la página pública."""
    err = []
    slug = (n.get("slug") or "").strip()
    if not SLUG_OK.match(slug):
        err.append("La URL (slug) solo puede tener minúsculas, números y guiones, sin espacios ni tildes.")
    elif not slug_libre(slug, nid):
        err.append(f"Ya hay otra nota con la URL «{slug}»: cambiala para que no se pisen.")
    if para_publicar:
        for campo, nombre in (("title", "el título"), ("kicker", "la volanta"), ("subtitle", "la bajada"),
                              ("cover_image_url", "la foto de portada"), ("category", "el evento")):
            if not (n.get(campo) or "").strip():
                err.append(f"Falta {nombre}.")
        bloques = [b for b in n.get("body_blocks") or [] if _bloque_con_contenido(b)]
        if n.get("kind") == "video" and not (n.get("vertical_video_url") or "").strip():
            err.append("Es un video: falta el archivo o la URL del video.")
        if n.get("kind") != "video" and not bloques:
            err.append("La nota no tiene cuerpo: sumá al menos un bloque de texto.")
        for i, b in enumerate(n.get("body_blocks") or [], 1):
            if b.get("tipo") in ("imagen", "video_vertical") and not (b.get("src") or "").strip():
                err.append(f"El bloque {i} ({TIPOS_BLOQUE.get(b.get('tipo'), b.get('tipo'))}) no tiene archivo.")
        if len(n.get("seo_title") or "") > 70:
            err.append("El título SEO pasa los 70 caracteres: Google lo corta.")
        if len(n.get("seo_description") or "") > 170:
            err.append("La descripción SEO pasa los 170 caracteres.")
    return err


def _bloque_con_contenido(b: dict) -> bool:
    return bool((b.get("texto") or "").strip() or (b.get("src") or "").strip())


def guardar(n: dict, autor: str, nid: int | None = None) -> tuple[int | None, list[str]]:
    """Crea o actualiza (sin cambiar el estado). Devuelve (id, errores)."""
    n = {**n, "slug": (n.get("slug") or slugify(n.get("title", ""))).strip()}
    err = validar(n, nid)
    if err:
        return None, err
    vals = []
    for c in COLUMNAS:
        v = n.get(c)
        if c == "body_blocks":
            v = json.dumps([b for b in (v or []) if b.get("tipo") in TIPOS_BLOQUE], ensure_ascii=False)
        elif c == "author_id":
            v = int(v) if v else None
        elif c in ("featured_slot", "published_at"):
            v = v or None
        elif c == "status":
            v = v if v in ESTADOS else "draft"
        elif c == "kind":
            v = v if v in TIPOS_NOTA else "nota"
        else:
            v = (v or "").strip()
        vals.append(v)
    marcas = ", ".join("%s::jsonb" if c == "body_blocks" else "%s" for c in COLUMNAS)
    if nid is None:
        nid = _q(f"INSERT INTO enfoques_articles ({', '.join(COLUMNAS)}, updated_by) VALUES ({marcas}, %s) RETURNING id",
                 vals + [autor], "id")
    else:
        sets = ", ".join(f"{c} = {'%s::jsonb' if c == 'body_blocks' else '%s'}" for c in COLUMNAS)
        _q(f"UPDATE enfoques_articles SET {sets}, updated_at = now(), updated_by = %s WHERE id = %s",
           vals + [autor, nid])
    if n.get("status") == "published":
        subir_version(autor)  # se editó una nota que está en el sitio
    return nid, []


def publicar(nid: int, autor: str) -> list[str]:
    n = obtener(nid)
    if not n:
        return ["La nota no existe."]
    err = validar(n, nid, para_publicar=True)
    if err:
        return err
    _q("UPDATE enfoques_articles SET status = 'published', published_at = COALESCE(published_at, %s), "
       "updated_at = now(), updated_by = %s WHERE id = %s", (ahora(), autor, nid))
    subir_version(autor)
    return []


def cambiar_estado(nid: int, estado: str, autor: str) -> None:
    antes = obtener(nid)
    _q("UPDATE enfoques_articles SET status = %s, updated_at = now(), updated_by = %s WHERE id = %s",
       (estado, autor, nid))
    if antes and (antes["status"] == "published" or estado == "published"):
        subir_version(autor)


def eliminar(nid: int, autor: str) -> None:
    antes = obtener(nid)
    _q("DELETE FROM enfoques_articles WHERE id = %s", (nid,))
    if antes and antes["status"] == "published":
        subir_version(autor)


# ---------------------------------------------------------------- autores
def autores() -> list[dict]:
    return _q("SELECT * FROM enfoques_authors ORDER BY name", (), "todos")


def guardar_autor(nombre: str, rol: str = "", avatar: str = "", aid: int | None = None) -> int | None:
    if not nombre.strip():
        return None
    if aid:
        _q("UPDATE enfoques_authors SET name = %s, role = %s, avatar_url = %s WHERE id = %s",
           (nombre.strip(), rol.strip(), avatar.strip(), aid))
        return aid
    return _q("INSERT INTO enfoques_authors (name, role, avatar_url) VALUES (%s, %s, %s) RETURNING id",
              (nombre.strip(), rol.strip(), avatar.strip()), "id")


def borrar_autor(aid: int) -> None:
    _q("UPDATE enfoques_articles SET author_id = NULL WHERE author_id = %s", (aid,))
    _q("DELETE FROM enfoques_authors WHERE id = %s", (aid,))


# ---------------------------------------------------------------- portada y versión del sitio
PORTADA_VACIA = {"destacada": None, "laterales": [], "secundarias": [], "videos": [], "capsula": None, "encuentros": None}


def _fila_home() -> dict:
    f = _q("SELECT config, version, updated_at, updated_by FROM enfoques_home_config WHERE id = 'home'", (), "uno")
    if not f:
        return {"config": dict(PORTADA_VACIA), "version": 0, "updated_at": "", "updated_by": ""}
    return {"config": {**PORTADA_VACIA, **_json(f["config"], {})}, "version": int(f["version"] or 0),
            "updated_at": _iso(f["updated_at"]), "updated_by": f.get("updated_by") or ""}


def portada() -> dict:
    return _fila_home()["config"]


def portada_info() -> dict:
    return _fila_home()


def version() -> int:
    f = _q("SELECT version FROM enfoques_home_config WHERE id = 'home'", (), "uno")
    return int(f["version"]) if f else 0


def subir_version(autor: str = "") -> None:
    _q("INSERT INTO enfoques_home_config (id, config, version, updated_by) VALUES ('home', %s::jsonb, 1, %s) "
       "ON CONFLICT (id) DO UPDATE SET version = enfoques_home_config.version + 1, updated_at = now(), "
       "updated_by = %s", (json.dumps(PORTADA_VACIA), autor, autor))


def guardar_portada(config: dict, autor: str) -> None:
    limpio = {**PORTADA_VACIA, **{k: v for k, v in config.items() if k in PORTADA_VACIA}}
    _q("INSERT INTO enfoques_home_config (id, config, version, updated_by) VALUES ('home', %s::jsonb, 1, %s) "
       "ON CONFLICT (id) DO UPDATE SET config = %s::jsonb, version = enfoques_home_config.version + 1, "
       "updated_at = now(), updated_by = %s",
       (json.dumps(limpio, ensure_ascii=False), autor, json.dumps(limpio, ensure_ascii=False), autor))


# ---------------------------------------------------------------- eventos, zócalo y menú «Enfoques 2027»
# Una fila más de enfoques_home_config (id = 'sitio'): {"eventos": [{slug, nombre, menu}], "zocalo": {...},
# "anteriores": [{nombre, url}]}. No hace falta cambiar ninguna tabla.
COLOR_OK = re.compile(r"^#[0-9a-fA-F]{6}$")


def sitio() -> dict:
    f = _q("SELECT config FROM enfoques_home_config WHERE id = 'sitio'", (), "uno")
    c = _json(f["config"], {}) if f else {}
    eventos = c.get("eventos")
    if eventos is None:
        eventos = [{"slug": slugify(n), "nombre": n, "menu": True} for n in EVENTOS_INICIALES]
    anteriores = c.get("anteriores")
    return {"eventos": eventos, "zocalo": {**ZOCALO_VACIO, **(c.get("zocalo") or {})},
            "anteriores": [dict(a) for a in ANTERIORES_INICIALES] if anteriores is None else anteriores}


def _guardar_sitio(cambios: dict, autor: str) -> None:
    c = json.dumps({**sitio(), **cambios}, ensure_ascii=False)
    _q("INSERT INTO enfoques_home_config (id, config, version, updated_by) VALUES ('sitio', %s::jsonb, 1, %s) "
       "ON CONFLICT (id) DO UPDATE SET config = %s::jsonb, version = enfoques_home_config.version + 1, "
       "updated_at = now(), updated_by = %s", (c, autor, c, autor))
    subir_version(autor)


def link_valido(url: str) -> str | None:
    """El link listo para usar, "" si está vacío o None si no sirve (solo http(s) o una dirección del propio sitio)."""
    u = (url or "").strip()
    if not u:
        return ""
    if u.lower().startswith("www."):
        u = "https://" + u
    if re.match(r"^https?://[^\s/]+\.[^\s]+$", u, re.I) or re.match(r"^/(?!/)\S*$", u):
        return u
    return None


def nombres_eventos(eventos: list[dict] | None = None) -> list[str]:
    return [e["nombre"] for e in (sitio()["eventos"] if eventos is None else eventos)]


def evento_por_nombre(nombre: str, eventos: list[dict]) -> dict | None:
    n = (nombre or "").strip().casefold()
    return next((e for e in eventos if e["nombre"].casefold() == n), None) if n else None


def crear_evento(nombre: str, autor: str) -> tuple[str, str]:
    """(nombre, error). Si ya existe uno que se escribe igual, devuelve ese."""
    nombre = " ".join((nombre or "").split())[:60]
    if not nombre:
        return "", "Falta el nombre del evento."
    evs = sitio()["eventos"]
    slug = slugify(nombre)
    igual = evento_por_nombre(nombre, evs) or next((e for e in evs if e["slug"] == slug), None)
    if igual:
        return igual["nombre"], ""
    _guardar_sitio({"eventos": [{"slug": slug, "nombre": nombre, "menu": True}] + evs}, autor)
    return nombre, ""


def editar_evento(slug: str, nombre: str, menu: bool, autor: str) -> str:
    """Cambia el nombre (también en sus notas) o si va en el menú. La dirección /evento/<slug> no cambia."""
    nombre = " ".join((nombre or "").split())[:60]
    evs = sitio()["eventos"]
    e = next((x for x in evs if x["slug"] == slug), None)
    if not e:
        return "Ese evento ya no existe."
    if not nombre:
        return "Falta el nombre del evento."
    otro = evento_por_nombre(nombre, evs)
    if otro and otro["slug"] != slug:
        return f"Ya hay un evento «{otro['nombre']}»."
    if nombre != e["nombre"]:
        _q("UPDATE enfoques_articles SET category = %s WHERE LOWER(category) = LOWER(%s)", (nombre, e["nombre"]))
    e.update(nombre=nombre, menu=bool(menu))
    _guardar_sitio({"eventos": evs}, autor)
    return ""


def quitar_evento(slug: str, autor: str) -> str:
    evs = sitio()["eventos"]
    e = next((x for x in evs if x["slug"] == slug), None)
    if not e:
        return ""
    if any(evento_por_nombre(n["category"], [e]) for n in listar()):
        return f"«{e['nombre']}» tiene notas: pasalas a otro evento antes de quitarlo."
    _guardar_sitio({"eventos": [x for x in evs if x["slug"] != slug]}, autor)
    return ""


def asignar_evento(ids: list[int], nombre: str, autor: str) -> int:
    e = evento_por_nombre(nombre, sitio()["eventos"])
    if not e or not ids:
        return 0
    for nid in ids:
        _q("UPDATE enfoques_articles SET category = %s, updated_at = now(), updated_by = %s WHERE id = %s",
           (e["nombre"], autor, nid))
    subir_version(autor)
    return len(ids)


def _llano(t: str) -> str:
    return slugify(t, 400).replace("-", "")


def eventos_por_titulo(notas: list[dict], eventos: list[dict]) -> dict[int, str]:
    """Para las notas sin evento: el que se nombra en el título, si hay uno solo."""
    salida = {}
    for n in notas:
        if evento_por_nombre(n["category"], eventos):
            continue
        hay = [e["nombre"] for e in eventos if _llano(e["nombre"]) in _llano(n["title"])]
        if len(hay) == 1:
            salida[n["id"]] = hay[0]
    return salida


def guardar_zocalo(z: dict, autor: str) -> list[str]:
    limpio = {**ZOCALO_VACIO, **{k: v for k, v in z.items() if k in ZOCALO_VACIO}}
    for k, largo in (("etiqueta", 24), ("nombre", 80), ("bajada", 140), ("boton", 28)):
        limpio[k] = " ".join(str(limpio[k] or "").split())[:largo]
    err = []
    if limpio["activo"] and not limpio["nombre"]:
        err.append("Para mostrar el zócalo falta el nombre del evento.")
    u = link_valido(limpio["url"])
    if u is None:
        err.append("El link del zócalo no es válido: tiene que empezar con https://")
    if not COLOR_OK.match(limpio["color"] or ""):
        err.append("El color no es válido.")
    if err:
        return err
    limpio.update(url=u, activo=bool(limpio["activo"]), etiqueta=limpio["etiqueta"] or "En curso",
                  boton=limpio["boton"] or "Ver el especial",
                  estilo=limpio["estilo"] if limpio["estilo"] in ("pleno", "claro") else "pleno")
    _guardar_sitio({"zocalo": limpio}, autor)
    return []


def guardar_anteriores(filas: list[dict], autor: str) -> list[str]:
    limpio, err = [], []
    for f in filas:
        nombre, url = " ".join(str(f.get("nombre") or "").split())[:60], str(f.get("url") or "").strip()
        if not nombre and not url:
            continue
        u = link_valido(url)
        if not nombre:
            err.append(f"Falta el nombre del link {url}.")
        elif not u:
            err.append(f"El link de «{nombre}» falta o no es válido: tiene que empezar con https://")
        else:
            limpio.append({"nombre": nombre, "url": u})
    if not err:
        _guardar_sitio({"anteriores": limpio}, autor)
    return err


# ---------------------------------------------------------------- notas de ejemplo (del piloto)
def importar_ejemplos(autor: str) -> int:
    """Carga las notas del piloto como BORRADORES (no se publican solas). Saltea las que ya existen por slug."""
    datos = json.loads(MOCK.read_text(encoding="utf-8"))
    n = 0
    eventos = sitio()["eventos"]
    for m in datos.get("notas", []):
        slug = slugify(m["titulo"])
        if not slug_libre(slug):
            continue
        img = m.get("imagen_url", "")
        cuerpo = [{"tipo": "parrafo", "texto": m.get("bajada", "")}]
        for g in (m.get("galeria") or [])[1:]:
            cuerpo.append({"tipo": "imagen", "src": _img_piloto(g["src"]), "epigrafe": g.get("epigrafe", "")})
        nid, _ = guardar({"slug": slug, "title": m["titulo"], "kicker": m.get("volanta", ""),
                          "subtitle": m.get("bajada", ""), "body_blocks": cuerpo, "cover_image_url": _img_piloto(img),
                          "category": eventos_por_titulo([{"id": 0, "category": "", "title": m["titulo"]}], eventos).get(0, ""),
                          "kind": m.get("tipo", "nota"), "status": "draft",
                          "featured_slot": "destacada" if m.get("es_destacada") else ""}, autor)
        n += 1 if nid else 0
    return n


def _img_piloto(src: str) -> str:
    """Las fotos del piloto se sirven desde el propio sitio (/enfoques/img/...)."""
    return f"/enfoques/{src}" if src and not src.startswith(("http", "/")) else src
