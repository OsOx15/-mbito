"""Planillas por área (Audiovisual, Redes, Redacción): cada una con sus columnas y su propio guardado.

- Con DATABASE_URL: tabla `planilla_areas` (una fila por área, con sus filas en JSON y un número de versión).
- Sin DATABASE_URL (pruebas locales): archivo planilla/areas_locales.json (no se sube al repo).

Al guardar no se pisa a nadie: se manda solo lo que cambió (filas editadas, nuevas y borradas) y se aplica sobre lo
último guardado. Si en el medio guardó otra persona, se relee y se vuelve a aplicar.
"""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent / "areas_locales.json"
_candado = threading.Lock()

TABLA = """
CREATE TABLE IF NOT EXISTS planilla_areas (
    area        TEXT PRIMARY KEY,
    version     INTEGER NOT NULL,
    filas       JSONB NOT NULL,
    actualizado TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""

# columna: (título, tipo, opciones). tipo: texto, fecha, opcion, link
AREAS = {
    "audiovisual": {
        "titulo": "🎬 Audiovisual",
        "cols": {
            "pieza": ("Pieza / Proyecto", "texto", None),
            "formato": ("Formato", "opcion", ["Reel", "Video horizontal", "Documental", "Entrevista", "Podcast",
                                              "Streaming", "Otro"]),
            "responsable": ("Responsable", "texto", None),
            "entrega": ("Fecha entrega", "fecha", None),
            "estado": ("Estado", "opcion", ["Preproducción", "Rodaje", "Edición", "Revisión", "Publicado"]),
            "link": ("Link recurso", "link", None),
        },
        "persona": "responsable",
    },
    "redes": {
        "titulo": "📱 Redes",
        "cols": {
            "fecha": ("Fecha", "fecha", None),
            "plataforma": ("Plataforma", "opcion", ["Instagram", "TikTok", "X", "Facebook", "LinkedIn", "YouTube",
                                                    "Threads", "WhatsApp"]),
            "formato": ("Formato", "opcion", ["Carrusel", "Placa", "Reel/Video"]),
            "tematica": ("Temática", "texto", None),
            "responsable": ("Responsable", "texto", None),
            "estado": ("Estado", "opcion", ["Pendiente", "En diseño", "Programado", "Publicado"]),
            "link": ("Link", "link", None),
        },
        "persona": "responsable",
    },
    "redaccion": {
        "titulo": "✍️ Redacción",
        "cols": {
            "titulo": ("Título / Tema", "texto", None),
            "redactor": ("Redactor", "texto", None),
            "seccion": ("Sección", "opcion", ["Economía", "Política", "Mundo", "Negocios", "Finanzas", "Sociedad",
                                              "Deportes", "Espectáculos", "Tecnología", "Opinión"]),
            "enfoque": ("Enfoque / Notas", "texto", None),
            "limite": ("Fecha límite", "fecha", None),
            "estado": ("Estado", "opcion", ["Asignada", "En redacción", "En edición", "Publicada"]),
            "link": ("Link", "link", None),
        },
        "persona": "redactor",
    },
}


def _base():
    import momentos_entrevista as me

    return me if me.usa_base_de_datos() else None


_tabla_ok = False


def _limpia(area: str, fila: dict) -> dict:
    cols = AREAS[area]["cols"]
    out = {"id": str(fila.get("id") or uuid.uuid4().hex[:10])}
    for c in cols:
        v = fila.get(c)
        out[c] = "" if v is None else str(v).strip()[:2000]
    return out


def leer(area: str) -> tuple[int, list[dict]]:
    """(versión, filas) del área. Versión 0 = todavía vacía."""
    if area not in AREAS:
        raise KeyError(area)
    me = _base()
    if me is None:
        with _candado:
            d = json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8")) if ARCHIVO_LOCAL.exists() else {}
        a = d.get(area) or {"version": 0, "filas": []}
        return a["version"], a["filas"]

    def _consultar(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA)
                _tabla_ok = True
            cur.execute("SELECT version, filas FROM planilla_areas WHERE area = %s", (area,))
            return cur.fetchone()

    fila = me.con_reintento(_consultar)
    return (fila[0], fila[1]) if fila else (0, [])


def _aplicar(area: str, filas: list[dict], cambios: dict) -> list[dict]:
    """Aplica {editadas: {id: fila}, nuevas: [fila], borradas: [id]} sobre las filas actuales."""
    borradas = set(cambios.get("borradas", []))
    editadas = cambios.get("editadas", {})
    out = []
    for f in filas:
        if f["id"] in borradas:
            continue
        out.append(_limpia(area, {**f, **editadas[f["id"]], "id": f["id"]}) if f["id"] in editadas else f)
    out.extend(_limpia(area, {**f, "id": None}) for f in cambios.get("nuevas", []))
    return out


def guardar_cambios(area: str, cambios: dict) -> tuple[int, list[dict]]:
    """Aplica los cambios sobre lo último guardado y devuelve (versión nueva, filas). Reintenta ante conflictos."""
    if area not in AREAS:
        raise KeyError(area)
    me = _base()
    if me is None:
        with _candado:
            d = json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8")) if ARCHIVO_LOCAL.exists() else {}
            a = d.get(area) or {"version": 0, "filas": []}
            filas = _aplicar(area, a["filas"], cambios)
            d[area] = {"version": a["version"] + 1, "filas": filas}
            tmp = ARCHIVO_LOCAL.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            tmp.replace(ARCHIVO_LOCAL)
            return a["version"] + 1, filas
    from psycopg2.extras import Json

    def _escribir(con):
        global _tabla_ok
        with con.cursor() as cur:  # una transacción con la fila bloqueada: nadie guarda en el medio
            if not _tabla_ok:
                cur.execute(TABLA)
                _tabla_ok = True
            cur.execute("INSERT INTO planilla_areas (area, version, filas) VALUES (%s, 0, '[]'::jsonb) "
                        "ON CONFLICT (area) DO NOTHING", (area,))
            cur.execute("SELECT version, filas FROM planilla_areas WHERE area = %s FOR UPDATE", (area,))
            version, actuales = cur.fetchone()
            filas = _aplicar(area, actuales or [], cambios)
            cur.execute("UPDATE planilla_areas SET version = %s, filas = %s, actualizado = now() WHERE area = %s",
                        (version + 1, Json(filas), area))
            return version + 1, filas

    return me.con_reintento(_escribir)
