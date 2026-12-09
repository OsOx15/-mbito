"""
Registro mínimo de las notas de ámbito.com que se analizaron en el Analista Editorial.

Guarda solo lo necesario para no perder el hilo: url, título, sección, fecha de la nota, cuándo se analizó y a qué
piezas de la Planilla pasó (P-NNN). Nunca guarda el feed ni el texto de la nota.

Con DATABASE_URL (Neon) vive en la tabla analista_editorial_notas; sin ella, en resultados/memoria_ia_local.json
(clave "notas", para pruebas). Mismo patrón que rubrica.py. Un fallo de la base nunca rompe la pantalla: se
registra en el log y se sigue.
"""
from __future__ import annotations

import logging
from datetime import datetime

import memoria_ia
import momentos_entrevista as me

log = logging.getLogger("ambito.notas")

_tabla_lista = False


def _preparar(cur) -> None:
    """Crea la tabla una sola vez por proceso."""
    global _tabla_lista
    if _tabla_lista:
        return
    cur.execute("""CREATE TABLE IF NOT EXISTS analista_editorial_notas (
        url TEXT PRIMARY KEY, titulo TEXT, seccion TEXT, fecha TEXT,
        analizada_en TIMESTAMPTZ DEFAULT now(), planilla_ids TEXT DEFAULT '')""")
    _tabla_lista = True


def _agregar_id(actuales: str, id_pieza: str) -> str:
    ids = [i for i in (actuales or "").split(",") if i]
    if id_pieza and id_pieza not in ids:
        ids.append(id_pieza)
    return ",".join(ids)


def registrar(meta: dict | None, id_pieza: str = "") -> bool:
    """Upsert de la nota (meta = {url, titulo, seccion, fecha}). Con id_pieza suma ese P-NNN a planilla_ids.
    Devuelve True si guardó. Nunca levanta: ante cualquier error lo deja en el log."""
    try:
        url = ((meta or {}).get("url") or "").strip()
        if not url:
            return False
        titulo = str(meta.get("titulo") or "")[:500]
        seccion = str(meta.get("seccion") or "")[:120]
        fecha = str(meta.get("fecha") or "")[:40]
        if not me.usa_base_de_datos():
            with memoria_ia._candado:
                datos = memoria_ia._leer_local()
                notas = datos.setdefault("notas", {})
                previa = notas.get(url, {})
                notas[url] = {"titulo": titulo, "seccion": seccion, "fecha": fecha,
                              "analizada_en": previa.get("analizada_en") or datetime.now().isoformat(timespec="seconds"),
                              "planilla_ids": _agregar_id(previa.get("planilla_ids", ""), id_pieza)}
                memoria_ia._escribir_local(datos)
            return True

        def _guardar(con):
            with con.cursor() as cur:
                _preparar(cur)
                cur.execute(
                    "INSERT INTO analista_editorial_notas (url, titulo, seccion, fecha, planilla_ids) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (url) DO UPDATE SET titulo = EXCLUDED.titulo, "
                    "seccion = EXCLUDED.seccion, fecha = EXCLUDED.fecha", (url, titulo, seccion, fecha, ""))
                if id_pieza:
                    cur.execute("SELECT planilla_ids FROM analista_editorial_notas WHERE url = %s", (url,))
                    fila = cur.fetchone()
                    cur.execute("UPDATE analista_editorial_notas SET planilla_ids = %s WHERE url = %s",
                                (_agregar_id(fila[0] if fila else "", id_pieza), url))

        me.con_reintento(_guardar)
        return True
    except Exception:
        log.exception("Analista Editorial: no se pudo registrar la nota de ámbito.com")
        return False
