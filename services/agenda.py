"""Agenda de Audiovisual: 📅 Reuniones y 🎟️ Eventos (título, fecha, hora, lugar o link, participantes y notas).

- Con DATABASE_URL (Render): tabla nueva `agenda_audiovisual` en Neon. No toca la planilla de piezas.
- Sin DATABASE_URL (pruebas locales): archivo resultados/agenda_local.json (no se sube al repo).

`gcal_id` guarda el id del evento en Google Calendar cuando se sincroniza (ver services/google_calendar.py).
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent.parent / "resultados" / "agenda_local.json"
TIPOS = {"reunion": "📅 Reuniones", "evento": "🎟️ Eventos"}
CAMPOS = ("titulo", "fecha", "hora", "hora_fin", "lugar", "participantes", "notas")
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_candado = threading.Lock()

TABLA = """
CREATE TABLE IF NOT EXISTS agenda_audiovisual (
    id            BIGSERIAL PRIMARY KEY,
    tipo          TEXT NOT NULL,
    titulo        TEXT NOT NULL,
    fecha         DATE NOT NULL,
    hora          TEXT NOT NULL DEFAULT '',
    hora_fin      TEXT NOT NULL DEFAULT '',
    lugar         TEXT NOT NULL DEFAULT '',
    participantes TEXT NOT NULL DEFAULT '',
    notas         TEXT NOT NULL DEFAULT '',
    gcal_id       TEXT NOT NULL DEFAULT '',
    autor         TEXT NOT NULL DEFAULT '',
    actualizado   TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


class ErrorAgenda(ValueError):
    """Dato inválido: el mensaje se puede mostrar tal cual."""


def _base():
    import momentos_entrevista as me

    return me if me.usa_base_de_datos() else None


_tabla_ok = False


def _con_tabla(trabajo):
    me = _base()

    def _hacer(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA)
                cur.execute("CREATE INDEX IF NOT EXISTS agenda_audiovisual_fecha ON agenda_audiovisual (tipo, fecha)")
                _tabla_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _local() -> list[dict]:
    return json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8")) if ARCHIVO_LOCAL.exists() else []


def _escribir_local(items: list[dict]) -> None:
    ARCHIVO_LOCAL.parent.mkdir(exist_ok=True)
    tmp = ARCHIVO_LOCAL.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ARCHIVO_LOCAL)


def limpiar(d: dict) -> dict:
    """Valida y recorta lo que llega del navegador."""
    item = {k: " ".join(str(d.get(k) or "").split()) if k != "notas" else str(d.get(k) or "").strip() for k in CAMPOS}
    if not item["titulo"]:
        raise ErrorAgenda("Poné un título.")
    if not _FECHA.match(item["fecha"]):
        raise ErrorAgenda("Elegí la fecha.")
    for k in ("hora", "hora_fin"):
        if item[k] and not _HORA.match(item[k]):
            raise ErrorAgenda("La hora tiene que ser HH:MM.")
    limites = {"titulo": 120, "lugar": 300, "participantes": 400, "notas": 2000}
    for k, n in limites.items():
        item[k] = item[k][:n]
    return item


def listar(tipo: str) -> list[dict]:
    if _base() is None:
        with _candado:
            return sorted((x for x in _local() if x["tipo"] == tipo), key=lambda x: (x["fecha"], x["hora"]))

    def _leer(cur):
        cur.execute("SELECT id, tipo, titulo, to_char(fecha,'YYYY-MM-DD'), hora, hora_fin, lugar, participantes, notas, "
                    "gcal_id, autor FROM agenda_audiovisual WHERE tipo = %s ORDER BY fecha, hora, id", (tipo,))
        cols = ("id", "tipo", "titulo", "fecha", "hora", "hora_fin", "lugar", "participantes", "notas", "gcal_id", "autor")
        return [dict(zip(cols, f)) for f in cur.fetchall()]

    return _con_tabla(_leer)


def guardar(tipo: str, datos: dict, autor: str, id_item: int | None = None, gcal_id: str | None = None) -> int:
    """Crea (sin id) o actualiza un ítem. Devuelve su id."""
    if tipo not in TIPOS:
        raise ErrorAgenda("Tipo inválido.")
    item = limpiar(datos)
    if _base() is None:
        with _candado:
            items = _local()
            if id_item:
                x = next((x for x in items if x["id"] == id_item and x["tipo"] == tipo), None)
                if x is None:
                    raise ErrorAgenda("Ese ítem ya no existe.")
                x.update(item)
                if gcal_id is not None:
                    x["gcal_id"] = gcal_id
            else:
                id_item = max([0] + [x["id"] for x in items]) + 1
                items.append({"id": id_item, "tipo": tipo, **item, "gcal_id": gcal_id or "", "autor": autor,
                              "creado": time.strftime("%Y-%m-%d %H:%M")})
            _escribir_local(items)
            return id_item

    def _sql(cur):
        if id_item:
            cur.execute("UPDATE agenda_audiovisual SET titulo=%s, fecha=%s, hora=%s, hora_fin=%s, lugar=%s, "
                        "participantes=%s, notas=%s, gcal_id=COALESCE(%s, gcal_id), actualizado=now() "
                        "WHERE id=%s AND tipo=%s RETURNING id",
                        (*(item[k] for k in CAMPOS), gcal_id, id_item, tipo))
        else:
            cur.execute("INSERT INTO agenda_audiovisual (tipo, titulo, fecha, hora, hora_fin, lugar, participantes, "
                        "notas, gcal_id, autor) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                        (tipo, *(item[k] for k in CAMPOS), gcal_id or "", autor))
        f = cur.fetchone()
        if not f:
            raise ErrorAgenda("Ese ítem ya no existe.")
        return f[0]

    return _con_tabla(_sql)


def marcar_gcal(id_item: int, gcal_id: str) -> None:
    if _base() is None:
        with _candado:
            items = _local()
            for x in items:
                if x["id"] == id_item:
                    x["gcal_id"] = gcal_id
            _escribir_local(items)
        return
    _con_tabla(lambda cur: cur.execute("UPDATE agenda_audiovisual SET gcal_id=%s WHERE id=%s", (gcal_id, id_item)))


def eliminar(tipo: str, id_item: int) -> dict | None:
    """Borra el ítem y lo devuelve (para borrarlo también de Google Calendar si estaba sincronizado)."""
    if _base() is None:
        with _candado:
            items = _local()
            x = next((x for x in items if x["id"] == id_item and x["tipo"] == tipo), None)
            _escribir_local([y for y in items if y is not x])
            return x

    def _sql(cur):
        cur.execute("DELETE FROM agenda_audiovisual WHERE id=%s AND tipo=%s RETURNING id, gcal_id", (id_item, tipo))
        f = cur.fetchone()
        return {"id": f[0], "gcal_id": f[1]} if f else None

    return _con_tabla(_sql)


def ids_gcal(tipo: str) -> set[str]:
    return {x["gcal_id"] for x in listar(tipo) if x.get("gcal_id")}


def ics(tipo: str) -> str:
    """Exporta la agenda en formato .ics (se importa en Google Calendar, Outlook o el calendario del teléfono)."""
    def e(t: str) -> str:
        return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    ahora = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Ambito//Agenda Audiovisual//ES", "CALSCALE:GREGORIAN",
              f"X-WR-CALNAME:{e('Ámbito · ' + TIPOS[tipo][2:].strip())}", "X-WR-TIMEZONE:America/Argentina/Buenos_Aires"]
    for x in listar(tipo):
        f = x["fecha"].replace("-", "")
        lineas += ["BEGIN:VEVENT", f"UID:ambito-{tipo}-{x['id']}@ambito", f"DTSTAMP:{ahora}"]
        if x["hora"]:
            fin = x.get("hora_fin") or x["hora"]
            if fin <= x["hora"]:  # sin hora de fin: dura una hora
                h, m = map(int, x["hora"].split(":"))
                fin = f"{min(h + 1, 23):02d}:{m:02d}"
            lineas += [f"DTSTART;TZID=America/Argentina/Buenos_Aires:{f}T{x['hora'].replace(':', '')}00",
                       f"DTEND;TZID=America/Argentina/Buenos_Aires:{f}T{fin.replace(':', '')}00"]
        else:
            lineas.append(f"DTSTART;VALUE=DATE:{f}")
        lineas.append(f"SUMMARY:{e(x['titulo'])}")
        if x["lugar"]:
            lineas.append(f"LOCATION:{e(x['lugar'])}")
        desc = "\n".join(t for t in (f"Participantes: {x['participantes']}" if x["participantes"] else "", x["notas"]) if t)
        if desc:
            lineas.append(f"DESCRIPTION:{e(desc)}")
        lineas.append("END:VEVENT")
    lineas.append("END:VCALENDAR")
    return "\r\n".join(lineas) + "\r\n"
