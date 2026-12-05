"""
Planilla compartida: guarda la pauta en la base de datos (Neon, plan gratuito) para que todo el
equipo vea los mismos cambios.

- Con DATABASE_URL: tabla `planilla_compartida` (una sola fila con toda la planilla en JSON).
- Sin DATABASE_URL (pruebas locales): archivo planilla/datos_locales.json.

Cada guardado lleva el número de versión que tenía quien edita. Si en el medio guardó otra
persona, no se pisa: se devuelve lo último y la planilla suma los dos cambios antes de reintentar.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent / "datos_locales.json"
_candado = threading.Lock()

TABLA = """
CREATE TABLE IF NOT EXISTS planilla_compartida (
    id          INTEGER PRIMARY KEY,
    version     INTEGER NOT NULL,
    datos       JSONB NOT NULL,
    actualizado TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


def clave_planilla() -> str:
    """Clave para guardar la planilla: se deriva de APP_PASSWORD (no la expone) y la app la pone en la
    planilla recién después de entrar con la contraseña."""
    secreto = os.getenv("APP_PASSWORD", "")
    return hmac.new(secreto.encode(), b"planilla-ambito", hashlib.sha256).hexdigest() if secreto else ""


@contextmanager
def _transaccion(conectar):
    """Una transacción y la conexión se cierra al terminar (Neon gratis tiene pocas conexiones)."""
    con = conectar()
    try:
        with con, con.cursor() as cur:
            yield cur
    finally:
        con.close()


def _base():
    from momentos_entrevista import _conectar, usa_base_de_datos  # liviano: no carga librerías pesadas

    return _conectar if usa_base_de_datos() else None


def leer() -> tuple[int, dict | None]:
    """Devuelve (versión, datos). Versión 0 = todavía no se guardó nada."""
    conectar = _base()
    if conectar is None:
        with _candado:
            if not ARCHIVO_LOCAL.exists():
                return 0, None
            d = json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8"))
            return d["version"], d["datos"]
    with _transaccion(conectar) as cur:
        cur.execute(TABLA)
        cur.execute("SELECT version, datos FROM planilla_compartida WHERE id = 1")
        fila = cur.fetchone()
    return (fila[0], fila[1]) if fila else (0, None)


def guardar(version: int, datos: dict) -> tuple[bool, int, dict | None]:
    """Guarda si nadie guardó desde `version`. Devuelve (ok, versión actual, datos actuales si no se pudo)."""
    conectar = _base()
    if conectar is None:
        with _candado:
            actual, previos = 0, None
            if ARCHIVO_LOCAL.exists():
                d = json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8"))
                actual, previos = d["version"], d["datos"]
            if actual != version:
                return False, actual, previos
            ARCHIVO_LOCAL.write_text(json.dumps({"version": actual + 1, "datos": datos}, ensure_ascii=False),
                                     encoding="utf-8")
            return True, actual + 1, None
    from psycopg2.extras import Json

    with _transaccion(conectar) as cur:  # una transacción: la fila queda bloqueada hasta guardar
        cur.execute(TABLA)
        cur.execute("SELECT version, datos FROM planilla_compartida WHERE id = 1 FOR UPDATE")
        fila = cur.fetchone()
        actual = fila[0] if fila else 0
        if actual != version:
            return False, actual, fila[1] if fila else None
        if fila:
            cur.execute("UPDATE planilla_compartida SET version = %s, datos = %s, actualizado = now() WHERE id = 1",
                        (actual + 1, Json(datos)))
        else:
            cur.execute("INSERT INTO planilla_compartida (id, version, datos) VALUES (1, %s, %s) "
                        "ON CONFLICT (id) DO NOTHING", (actual + 1, Json(datos)))
            if cur.rowcount == 0:  # otra persona guardó la primera versión al mismo tiempo
                cur.execute("SELECT version, datos FROM planilla_compartida WHERE id = 1")
                fila = cur.fetchone()
                return False, fila[0], fila[1]
    return True, actual + 1, None
