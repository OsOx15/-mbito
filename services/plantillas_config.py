"""Plantilla oficial de cada estética de Contenidos (la que define la diseñadora, con sus candados).

- Con DATABASE_URL (Render): tabla `plantillas_config` en Neon (una fila por plantilla).
- Sin DATABASE_URL (pruebas locales): archivo resultados/plantillas_config.json (no se sube al repo).

La configuración la arma la herramienta (posiciones, tamaños, márgenes, colores, recursos y candados); acá solo
se guarda y se devuelve. Solo la escriben admins y diseñadoras (lo verifica servidor.py).
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent.parent / "resultados" / "plantillas_config.json"
MAXIMO_BYTES = 8_000_000  # con recursos gráficos (tramas, comillas) en PNG
PLANTILLAS = {"jueves", "redes", "julito", "acasehace"}
_candado = threading.Lock()

TABLA = """
CREATE TABLE IF NOT EXISTS plantillas_config (
    plantilla   TEXT PRIMARY KEY,
    config      JSONB NOT NULL,
    autor       TEXT NOT NULL DEFAULT '',
    actualizado TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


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


def _local() -> dict:
    return json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8")) if ARCHIVO_LOCAL.exists() else {}


def leer(plantilla: str) -> dict | None:
    """{config, autor, actualizado} o None si la diseñadora todavía no guardó nada."""
    if _base() is None:
        with _candado:
            return _local().get(plantilla)

    def _leer(cur):
        cur.execute("SELECT config, autor, to_char(actualizado AT TIME ZONE 'America/Argentina/Buenos_Aires', "
                    "'YYYY-MM-DD HH24:MI') FROM plantillas_config WHERE plantilla = %s", (plantilla,))
        f = cur.fetchone()
        return {"config": f[0], "autor": f[1], "actualizado": f[2]} if f else None

    return _con_tabla(_leer)


def guardar(plantilla: str, config: dict, autor: str) -> None:
    if _base() is None:
        import time

        with _candado:
            d = _local()
            d[plantilla] = {"config": config, "autor": autor, "actualizado": time.strftime("%Y-%m-%d %H:%M")}
            ARCHIVO_LOCAL.parent.mkdir(exist_ok=True)
            tmp = ARCHIVO_LOCAL.with_suffix(".tmp")
            tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            tmp.replace(ARCHIVO_LOCAL)
        return
    from psycopg2.extras import Json

    _con_tabla(lambda cur: cur.execute(
        "INSERT INTO plantillas_config (plantilla, config, autor) VALUES (%s,%s,%s) ON CONFLICT (plantilla) "
        "DO UPDATE SET config = EXCLUDED.config, autor = EXCLUDED.autor, actualizado = now()",
        (plantilla, Json(config), autor)))
