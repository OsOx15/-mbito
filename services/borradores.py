"""Borradores de Contenidos guardados en el servidor (los ve todo el equipo, sobreviven a cada despliegue).

- Con DATABASE_URL (Render): tabla `borradores_contenidos` en Neon.
- Sin DATABASE_URL (pruebas locales): archivo resultados/borradores_contenidos.json (no se sube al repo).

Un borrador es la instantánea completa del editor (textos, fotos, alineaciones, posiciones, orden, formato y
ficha) tal como la arma la herramienta. Mismo título en la misma plantilla = se actualiza.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent.parent / "resultados" / "borradores_contenidos.json"
MAXIMO_BYTES = 20_000_000  # con fotos; un carrusel típico pesa 1 a 5 MB
MAXIMO_POR_PLANTILLA = 60
_candado = threading.Lock()

TABLA = """
CREATE TABLE IF NOT EXISTS borradores_contenidos (
    id          BIGSERIAL PRIMARY KEY,
    plantilla   TEXT NOT NULL,
    titulo      TEXT NOT NULL,
    placas      INTEGER NOT NULL DEFAULT 0,
    autor       TEXT NOT NULL DEFAULT '',
    datos       JSONB NOT NULL,
    actualizado TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (plantilla, titulo)
)
"""


class ErrorBorrador(Exception):
    """Mensaje para mostrar tal cual en el editor."""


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
                _tabla_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _local_leer() -> list[dict]:
    if not ARCHIVO_LOCAL.exists():
        return []
    return json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8"))


def _local_escribir(lista: list[dict]) -> None:
    ARCHIVO_LOCAL.parent.mkdir(exist_ok=True)
    tmp = ARCHIVO_LOCAL.with_suffix(".tmp")
    tmp.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ARCHIVO_LOCAL)


def listar(plantilla: str) -> list[dict]:
    """Sin los datos: título, fecha, cantidad de placas y quién lo guardó. Los más nuevos primero."""
    if _base() is None:
        with _candado:
            filas = [b for b in _local_leer() if b["plantilla"] == plantilla]
        filas.sort(key=lambda b: b["actualizado"], reverse=True)
        return [{k: b[k] for k in ("id", "titulo", "placas", "autor", "actualizado")} for b in filas]

    def _leer(cur):
        cur.execute("SELECT id, titulo, placas, autor, to_char(actualizado AT TIME ZONE 'America/Argentina/Buenos_Aires', "
                    "'YYYY-MM-DD HH24:MI') FROM borradores_contenidos WHERE plantilla = %s ORDER BY actualizado DESC",
                    (plantilla,))
        return [dict(zip(("id", "titulo", "placas", "autor", "actualizado"), f)) for f in cur.fetchall()]

    return _con_tabla(_leer)


def obtener(plantilla: str, id_borrador: int) -> dict | None:
    if _base() is None:
        with _candado:
            return next((b["datos"] for b in _local_leer() if b["id"] == id_borrador and b["plantilla"] == plantilla),
                        None)

    def _leer(cur):
        cur.execute("SELECT datos FROM borradores_contenidos WHERE id = %s AND plantilla = %s", (id_borrador, plantilla))
        f = cur.fetchone()
        return f[0] if f else None

    return _con_tabla(_leer)


def guardar(plantilla: str, titulo: str, datos: dict, placas: int, autor: str) -> int:
    titulo = " ".join((titulo or "").split())[:80] or "Borrador"
    placas = max(0, min(int(placas or 0), 99))
    if _base() is None:
        with _candado:
            lista = _local_leer()
            previo = next((b for b in lista if b["plantilla"] == plantilla and b["titulo"] == titulo), None)
            if previo is None and sum(b["plantilla"] == plantilla for b in lista) >= MAXIMO_POR_PLANTILLA:
                raise ErrorBorrador(f"Ya hay {MAXIMO_POR_PLANTILLA} borradores: eliminá alguno viejo para guardar.")
            ahora = time.strftime("%Y-%m-%d %H:%M")
            if previo:
                previo.update(datos=datos, placas=placas, autor=autor, actualizado=ahora)
                nuevo_id = previo["id"]
            else:
                nuevo_id = max([0] + [b["id"] for b in lista]) + 1
                lista.append({"id": nuevo_id, "plantilla": plantilla, "titulo": titulo, "placas": placas,
                              "autor": autor, "datos": datos, "actualizado": ahora})
            _local_escribir(lista)
            return nuevo_id
    from psycopg2.extras import Json

    def _escribir(cur):
        cur.execute("SELECT count(*) FROM borradores_contenidos WHERE plantilla = %s AND titulo <> %s",
                    (plantilla, titulo))
        if cur.fetchone()[0] >= MAXIMO_POR_PLANTILLA:
            raise ErrorBorrador(f"Ya hay {MAXIMO_POR_PLANTILLA} borradores: eliminá alguno viejo para guardar.")
        cur.execute("INSERT INTO borradores_contenidos (plantilla, titulo, placas, autor, datos) VALUES (%s,%s,%s,%s,%s) "
                    "ON CONFLICT (plantilla, titulo) DO UPDATE SET placas = EXCLUDED.placas, autor = EXCLUDED.autor, "
                    "datos = EXCLUDED.datos, actualizado = now() RETURNING id",
                    (plantilla, titulo, placas, autor, Json(datos)))
        return cur.fetchone()[0]

    return _con_tabla(_escribir)


def eliminar(plantilla: str, id_borrador: int) -> None:
    if _base() is None:
        with _candado:
            _local_escribir([b for b in _local_leer() if not (b["id"] == id_borrador and b["plantilla"] == plantilla)])
        return
    _con_tabla(lambda cur: cur.execute("DELETE FROM borradores_contenidos WHERE id = %s AND plantilla = %s",
                                       (id_borrador, plantilla)))
