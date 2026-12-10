"""
Memoria editorial de los analistas (Audio y Editorial): reglas vivas y ejemplos aprobados por el equipo.

- Reglas: texto que el equipo edita en «Reglas y criterio Ámbito». Cada guardado agrega una fila (queda el historial)
  y se lee la última. Se inyectan al system de Gemini en cada análisis.
- Ejemplos: cuando alguien corrige lo que propuso la IA, el par «propuesta → versión aprobada» se guarda y los
  últimos se muestran al modelo como ejemplos de criterio (quedan los 30 más nuevos por herramienta y vertical).

Con DATABASE_URL (Neon) todo vive en cuatro tablas; sin ella, en resultados/memoria_ia_local.json (para pruebas).
Reutiliza el pool de conexiones de momentos_entrevista. Los nombres de tabla salen de una lista blanca.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime

import momentos_entrevista as me

ARCHIVO_LOCAL = me.SALIDAS / "memoria_ia_local.json"
MAX_POR_VERTICAL = 30

# lista blanca: nunca se arma una tabla con texto que venga de afuera
_TABLAS = {
    "audio": ("analista_audio_reglas", "analista_audio_ejemplos"),
    "editorial": ("analista_editorial_reglas", "analista_editorial_ejemplos"),
    "imagen": ("imagen_reglas_visuales", "imagen_ejemplos_visuales"),  # perfiles por temática (JSON), Contenidos
}

REGLAS_EDITORIAL_INICIALES = """# Criterio editorial para redes (Analista Editorial)

- Rigor ante todo: nada que no esté en la nota. Ni datos, ni cifras, ni nombres, ni fechas inventadas.
- Cero clickbait: el gancho promete lo que la nota cumple. Sin exageraciones ni preguntas vacías.
- Las citas textuales son literales de la nota, entre comillas y con su autor. Si no hay una cita fuerte, se escribe una frase propia y se marca como tal.
- Las cifras van como figuran en la nota, con su unidad, su fuente y su fecha cuando la nota las da.
- Sin emojis, sin signos de exclamación y sin hashtags genéricos.
- Mayúsculas y minúsculas editoriales estándar: la primera letra en mayúscula, nombres propios y siglas como corresponde; nada en versalitas ni todo en mayúsculas.
- Frases cortas y directas para diseño: la volanta nombra el tema en pocas palabras y la frase dice lo central.
- El tono se adapta a la vertical (financiero sobrio, comercial institucional, Conecta cercano, Impulsa corporativo-emprendedor, Enfoques de análisis), pero el rigor es el mismo en todas.
"""

_candado = threading.RLock()
_tablas_listas = False


def _tabla(herramienta: str, cual: int) -> str:
    """Nombre de tabla seguro: cual 0 = reglas, 1 = ejemplos."""
    if herramienta not in _TABLAS:
        raise ValueError(f"herramienta desconocida: {herramienta!r}")
    return _TABLAS[herramienta][cual]


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- base de datos

def _preparar(cur) -> None:
    """Crea las cuatro tablas una sola vez por proceso."""
    global _tablas_listas
    if _tablas_listas:
        return
    for h in _TABLAS:
        cur.execute(f"""CREATE TABLE IF NOT EXISTS {_tabla(h, 0)} (
            id SERIAL PRIMARY KEY, contenido TEXT NOT NULL, origen TEXT,
            creado TIMESTAMPTZ DEFAULT now())""")
        cur.execute(f"""CREATE TABLE IF NOT EXISTS {_tabla(h, 1)} (
            id SERIAL PRIMARY KEY, clave TEXT UNIQUE, vertical TEXT NOT NULL DEFAULT '', campo TEXT,
            original_ia TEXT NOT NULL, aprobado_equipo TEXT NOT NULL,
            creado TIMESTAMPTZ DEFAULT now())""")
    _tablas_listas = True


# ---------------------------------------------------------------- archivo local (sin DATABASE_URL)

def _leer_local() -> dict:
    base = {"reglas": {h: [] for h in _TABLAS}, "ejemplos": {h: [] for h in _TABLAS}}
    if ARCHIVO_LOCAL.exists():
        try:
            base.update(json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            pass
    for parte in ("reglas", "ejemplos"):
        for h in _TABLAS:
            base[parte].setdefault(h, [])
    return base


def _escribir_local(datos: dict) -> None:
    ARCHIVO_LOCAL.parent.mkdir(exist_ok=True)
    ARCHIVO_LOCAL.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- reglas

def _reglas_iniciales(herramienta: str) -> str:
    """Con qué se siembra la tabla la primera vez."""
    if herramienta == "audio":
        return me.leer_reglas()  # reglas_editoriales (Neon, ya sembrada desde reglas_editoriales.md)
    if herramienta == "imagen":
        from services.image_generator import perfiles_iniciales_json
        return perfiles_iniciales_json()
    return REGLAS_EDITORIAL_INICIALES


def leer_reglas(herramienta: str) -> str:
    """Última versión de las reglas de la herramienta; si todavía no hay ninguna, la inicial (y la siembra)."""
    t = _tabla(herramienta, 0)
    if not me.usa_base_de_datos():
        with _candado:
            datos = _leer_local()
            filas = datos["reglas"][herramienta]
            if filas:
                return filas[-1]["contenido"]
            inicial = _reglas_iniciales(herramienta)
            datos["reglas"][herramienta].append({"contenido": inicial, "origen": "inicial", "creado": _ahora()})
            _escribir_local(datos)
            return inicial

    def _leer(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute(f"SELECT contenido FROM {t} ORDER BY id DESC LIMIT 1")
            return cur.fetchone()

    fila = me.con_reintento(_leer)
    if fila:
        return fila[0]
    inicial = _reglas_iniciales(herramienta)

    def _sembrar(con):
        with con.cursor() as cur:
            cur.execute(f"INSERT INTO {t} (contenido, origen) VALUES (%s, %s)", (inicial, "inicial"))

    me.con_reintento(_sembrar)
    return inicial


def guardar_reglas(herramienta: str, texto: str, origen: str = "equipo") -> None:
    """Agrega una versión nueva de las reglas (las anteriores quedan como historial)."""
    t = _tabla(herramienta, 0)
    texto = texto.strip() + "\n"
    if not me.usa_base_de_datos():
        with _candado:
            datos = _leer_local()
            datos["reglas"][herramienta].append({"contenido": texto, "origen": origen, "creado": _ahora()})
            _escribir_local(datos)
        return

    def _escribir(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute(f"INSERT INTO {t} (contenido, origen) VALUES (%s, %s)", (texto, origen))

    me.con_reintento(_escribir)


# ---------------------------------------------------------------- ejemplos aprobados

def leer_ejemplos(herramienta: str, vertical: str = "", n: int = 5) -> list[dict]:
    """Los últimos `n` ejemplos aprobados. Con vertical: primero los de esa vertical, completados con generales."""
    t = _tabla(herramienta, 1)
    campos = ("vertical", "campo", "original_ia", "aprobado_equipo")
    if not me.usa_base_de_datos():
        with _candado:
            filas = list(reversed(_leer_local()["ejemplos"][herramienta]))  # más nuevos primero
        propios = [f for f in filas if vertical and f.get("vertical", "") == vertical][:n] if vertical else []
        resto = [f for f in filas if f not in propios][: max(n - len(propios), 0)]
        return [{k: f.get(k, "") for k in campos} for f in (propios + resto)[:n]]

    def _leer(con):
        with con.cursor() as cur:
            _preparar(cur)
            salida = []
            if vertical:
                cur.execute(f"SELECT vertical, campo, original_ia, aprobado_equipo FROM {t} "
                            "WHERE vertical = %s ORDER BY creado DESC, id DESC LIMIT %s", (vertical, n))
                salida = cur.fetchall()
            if len(salida) < n:
                cur.execute(f"SELECT vertical, campo, original_ia, aprobado_equipo FROM {t} "
                            "WHERE vertical <> %s ORDER BY creado DESC, id DESC LIMIT %s", (vertical, n - len(salida)))
                salida = salida + cur.fetchall()
            return salida

    return [dict(zip(campos, fila)) for fila in me.con_reintento(_leer)]


def guardar_ejemplo(herramienta: str, clave: str, vertical: str, campo: str, original: str, aprobado: str) -> bool:
    """Guarda «propuesta IA → versión aprobada». Si no hubo cambios no guarda nada. Devuelve si guardó."""
    original, aprobado = (original or "").strip(), (aprobado or "").strip()
    if not aprobado or original == aprobado:
        return False
    t = _tabla(herramienta, 1)
    vertical = vertical or ""
    if not me.usa_base_de_datos():
        with _candado:
            datos = _leer_local()
            filas = datos["ejemplos"][herramienta]
            filas[:] = [f for f in filas if f.get("clave") != clave]  # upsert por clave: se reemplaza y queda al final
            filas.append({"clave": clave, "vertical": vertical, "campo": campo, "original_ia": original,
                          "aprobado_equipo": aprobado, "creado": _ahora()})
            propios = [f for f in filas if f.get("vertical", "") == vertical]
            sobran = propios[:-MAX_POR_VERTICAL] if len(propios) > MAX_POR_VERTICAL else []
            filas[:] = [f for f in filas if not any(f is s for s in sobran)]
            _escribir_local(datos)
        return True

    def _escribir(con):
        with con.cursor() as cur:
            _preparar(cur)
            cur.execute(
                f"INSERT INTO {t} (clave, vertical, campo, original_ia, aprobado_equipo) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (clave) DO UPDATE SET aprobado_equipo = EXCLUDED.aprobado_equipo, "
                "vertical = EXCLUDED.vertical, campo = EXCLUDED.campo, creado = now()",
                (clave, vertical, campo, original, aprobado))
            cur.execute(
                f"DELETE FROM {t} WHERE vertical = %s AND id NOT IN "
                f"(SELECT id FROM {t} WHERE vertical = %s ORDER BY creado DESC, id DESC LIMIT %s)",
                (vertical, vertical, MAX_POR_VERTICAL))

    me.con_reintento(_escribir)
    return True


# ---------------------------------------------------------------- texto para el system

def bloque_memoria(reglas: str, ejemplos: list[dict]) -> str:
    """Reglas vivas y ejemplos aprobados, listos para sumar al system_instruction."""
    partes = []
    if (reglas or "").strip():
        partes.append(f"<reglas_vivas>\n{reglas.strip()}\n</reglas_vivas>")
    if ejemplos:
        filas = []
        for e in ejemplos:
            campo = f" ({e['campo']})" if e.get("campo") else ""
            filas.append(f"Propuesta IA{campo}: {e['original_ia']}\n→ Versión aprobada por el equipo: {e['aprobado_equipo']}")
        partes.append("<ejemplos_aprobados>\nEl equipo corrigió propuestas anteriores así; imitá ese criterio:\n\n"
                      + "\n\n".join(filas) + "\n</ejemplos_aprobados>")
    return "\n\n".join(partes)
