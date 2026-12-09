"""
Rúbrica del Jefe de Redacción (Analista Editorial): las preguntas con las que se audita cada propuesta.

Cada pregunta tiene un peso (1 = normal, 2 = importante, 3 = crítica), se puede activar o desactivar y tiene un
orden. Con DATABASE_URL (Neon) vive en la tabla analista_editorial_rubrica; sin ella, en
resultados/memoria_ia_local.json (para pruebas). Reutiliza el pool de conexiones de momentos_entrevista.
Se siembra con las seis preguntas iniciales la primera vez que se lee.
"""
from __future__ import annotations

import momentos_entrevista as me
import memoria_ia

PESO_MIN, PESO_MAX = 1, 3

PREGUNTAS_INICIALES = [
    "¿Las cifras y datos duros de las piezas son fieles a la nota (sin redondeos ni cambios)?",
    "¿Las piezas evitan el clickbait y las promesas que la nota no cumple?",
    "¿Cada pieza se entiende sola, sin haber leído la nota?",
    "¿El gancho para redes es claro y aparece en la primera línea?",
    "¿Las piezas son coherentes con el espíritu y la tesis de la nota?",
    "¿El contexto y la fuente (quién lo dijo, cuándo, de dónde sale el dato) son precisos?",
]

_tabla_lista = False


def _iniciales() -> list[dict]:
    return [{"pregunta": p, "peso": 1, "activa": True, "orden": i} for i, p in enumerate(PREGUNTAS_INICIALES, 1)]


def _limpiar(filas: list[dict]) -> list[dict]:
    """Normaliza las filas: texto sin espacios de más, peso entre 1 y 3, activa booleana."""
    salida = []
    for f in filas:
        pregunta = " ".join(str(f.get("pregunta") or "").split())
        if not pregunta:
            raise ValueError("Hay una pregunta vacía.")
        try:
            peso = int(f.get("peso", 1))
        except (TypeError, ValueError):
            raise ValueError("El peso tiene que ser un número de 1 a 3.") from None
        if not PESO_MIN <= peso <= PESO_MAX:
            raise ValueError("El peso tiene que ser un número de 1 a 3.")
        ident = f.get("id")
        salida.append({"id": int(ident) if ident not in (None, "") and ident == ident else None,
                       "pregunta": pregunta, "peso": peso, "activa": bool(f.get("activa", True))})
    return salida


# ---------------------------------------------------------------- base de datos

def _preparar(cur) -> None:
    """Crea la tabla una sola vez por proceso."""
    global _tabla_lista
    if _tabla_lista:
        return
    cur.execute("""CREATE TABLE IF NOT EXISTS analista_editorial_rubrica (
        id SERIAL PRIMARY KEY, pregunta TEXT NOT NULL, peso INTEGER NOT NULL DEFAULT 1,
        activa BOOLEAN NOT NULL DEFAULT TRUE, orden INTEGER NOT NULL DEFAULT 0)""")
    _tabla_lista = True


def _leer_base() -> list[dict]:
    def _leer(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute("SELECT id, pregunta, peso, activa, orden FROM analista_editorial_rubrica "
                        "ORDER BY orden, id")
            return cur.fetchall()

    return [dict(zip(("id", "pregunta", "peso", "activa", "orden"), f)) for f in me.con_reintento(_leer)]


def _sembrar_base() -> None:
    def _sembrar(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute("SELECT count(*) FROM analista_editorial_rubrica")
            if cur.fetchone()[0] == 0:
                for f in _iniciales():
                    cur.execute("INSERT INTO analista_editorial_rubrica (pregunta, peso, activa, orden) "
                                "VALUES (%s, %s, %s, %s)", (f["pregunta"], f["peso"], f["activa"], f["orden"]))

    me.con_reintento(_sembrar)


# ---------------------------------------------------------------- archivo local (sin DATABASE_URL)

def _leer_local() -> list[dict]:
    with memoria_ia._candado:
        datos = memoria_ia._leer_local()
        filas = datos.get("rubrica")
        if not filas:
            filas = [dict(f, id=i) for i, f in enumerate(_iniciales(), 1)]
            datos["rubrica"] = filas
            memoria_ia._escribir_local(datos)
        return sorted((dict(f) for f in filas), key=lambda f: (f["orden"], f["id"]))


# ---------------------------------------------------------------- API

def leer_rubrica() -> list[dict]:
    """Todas las preguntas (activas o no), ordenadas: [{id, pregunta, peso, activa, orden}]. Siembra las 6 iniciales."""
    if not me.usa_base_de_datos():
        return _leer_local()
    filas = _leer_base()
    if not filas:
        _sembrar_base()
        filas = _leer_base()
    return filas


def guardar_rubrica(filas: list[dict]) -> list[dict]:
    """Guarda la rúbrica completa en una transacción: actualiza por id, inserta las nuevas (sin id), borra las que
    ya no están y reasigna el orden de 1 a n según la lista. Devuelve las filas guardadas."""
    limpias = _limpiar(filas)
    if not limpias:
        raise ValueError("La rúbrica necesita al menos una pregunta.")
    for orden, f in enumerate(limpias, 1):
        f["orden"] = orden

    if not me.usa_base_de_datos():
        with memoria_ia._candado:
            datos = memoria_ia._leer_local()
            actuales = {f["id"] for f in datos.get("rubrica", [])}
            siguiente = max([*actuales, 0]) + 1
            for f in limpias:
                if f["id"] not in actuales:  # nueva (o con un id que ya no existe): id nuevo
                    f["id"] = siguiente
                    siguiente += 1
            datos["rubrica"] = limpias
            memoria_ia._escribir_local(datos)
        return _leer_local()

    def _escribir(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute("SELECT id FROM analista_editorial_rubrica")
            existentes = {fila[0] for fila in cur.fetchall()}
            quedan = []
            for f in limpias:
                if f["id"] in existentes:
                    cur.execute("UPDATE analista_editorial_rubrica SET pregunta=%s, peso=%s, activa=%s, orden=%s "
                                "WHERE id=%s", (f["pregunta"], f["peso"], f["activa"], f["orden"], f["id"]))
                    quedan.append(f["id"])
                else:
                    cur.execute("INSERT INTO analista_editorial_rubrica (pregunta, peso, activa, orden) "
                                "VALUES (%s, %s, %s, %s) RETURNING id",
                                (f["pregunta"], f["peso"], f["activa"], f["orden"]))
                    quedan.append(cur.fetchone()[0])
            cur.execute("DELETE FROM analista_editorial_rubrica WHERE id <> ALL(%s)", (quedan,))

    me.con_reintento(_escribir)
    return leer_rubrica()


def restablecer_rubrica() -> list[dict]:
    """Vuelve a las 6 preguntas iniciales (con sus pesos y orden originales). Las propuestas ya auditadas no cambian:
    guardan su propio snapshot."""
    if not me.usa_base_de_datos():
        with memoria_ia._candado:
            datos = memoria_ia._leer_local()
            datos["rubrica"] = [dict(f, id=i) for i, f in enumerate(_iniciales(), 1)]
            memoria_ia._escribir_local(datos)
        return _leer_local()

    def _reset(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute("DELETE FROM analista_editorial_rubrica")
            for f in _iniciales():
                cur.execute("INSERT INTO analista_editorial_rubrica (pregunta, peso, activa, orden) "
                            "VALUES (%s, %s, %s, %s)", (f["pregunta"], f["peso"], f["activa"], f["orden"]))

    me.con_reintento(_reset)
    return leer_rubrica()


def activas(filas: list[dict]) -> list[dict]:
    """Las preguntas activas, listas para auditar: [{id, pregunta, peso}]."""
    return [{"id": f["id"], "pregunta": f["pregunta"], "peso": f["peso"]} for f in filas if f.get("activa")]
