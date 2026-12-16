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
import time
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


# Estados: 1 En edición, 2 En revisión, 3 Aprobado, 4 Publicado. «Por empezar» (0) y «Frenado» (5) ya no se usan:
# las piezas que los tengan pasan a «En edición» al leer y al guardar (migración segura: no se borra ni se pisa
# ningún otro dato; los números de estado no cambian, así los clientes viejos siguen entendiendo la planilla).
ESTADOS_VALIDOS = range(1, 5)


_ESTADO_TXT = {"en edicion": 1, "edicion": 1, "por empezar": 1, "frenado": 1, "en revision": 2, "revision": 2,
               "a revisar": 2, "listo": 3, "lista": 3, "aprobado": 3, "aprobada": 3, "publicado": 4, "publicada": 4}


def _estado(st) -> int:
    """Número de estado, tolerante a texto («En revisión», «en revision», «Listo»…). Lo desconocido va a En edición
    (visible): así ninguna pieza queda fuera de los grupos ni se pierde un estado escrito a mano al guardar."""
    try:
        n = int(str(st).strip())
        return n if n in ESTADOS_VALIDOS else 1
    except (TypeError, ValueError):
        pass
    import unicodedata

    t = " ".join("".join(c for c in unicodedata.normalize("NFD", str(st or "")) if unicodedata.category(c) != "Mn")
                 .lower().split())
    if t in _ESTADO_TXT:
        return _ESTADO_TXT[t]
    return 2 if "revis" in t else 4 if "public" in t else 3 if ("list" in t or "aprob" in t) else 1


def parsear_responsables(valor) -> list[str]:
    """«MAZ» → ["MAZ"]; «ÁLVARO, BAUTI» → ["ÁLVARO", "BAUTI"]; vacío → []. Acepta también una lista."""
    partes = valor if isinstance(valor, list) else str(valor or "").split(",")
    vistos: list[str] = []
    for x in partes:
        n = " ".join(str(x).split()).upper()
        if n and n not in vistos:
            vistos.append(n)
    return vistos


def formatear_responsables(lista) -> str:
    """La forma en que se guarda en el campo «ed» de cada pieza: nombres separados por coma ("" = sin asignar)."""
    return ", ".join(parsear_responsables(lista))


def normalizar(datos: dict | None) -> dict | None:
    """Migra en el lugar las piezas en «Por empezar» o «Frenado» a «En edición». Si un navegador con la versión vieja
    guardó «ÁLVARO, BAUTI» como si fuera una persona del equipo, lo separa en dos. Devuelve los mismos datos."""
    if isinstance(datos, dict) and isinstance(datos.get("D"), list):
        for p in datos["D"]:
            if isinstance(p, dict) and p.get("st") not in ESTADOS_VALIDOS:
                p["st"] = _estado(p.get("st"))
        if isinstance(datos.get("eds"), list) and any("," in str(e) for e in datos["eds"]):
            datos["eds"] = parsear_responsables([n for e in datos["eds"] for n in str(e).split(",")])
    return datos


def _base():
    """Módulo con el pool de conexiones si hay base de datos (None = modo archivo local)."""
    import momentos_entrevista as me  # liviano: no carga librerías pesadas

    return me if me.usa_base_de_datos() else None


_cache = {"version": None, "datos": None, "hasta": 0.0}  # lectura reciente (solo modo Neon)
_candado_cache = threading.Lock()
_TTL_CACHE = 45.0  # segundos
_tabla_ok = False  # el CREATE TABLE IF NOT EXISTS corre solo la primera vez (como _tabla_lista en momentos_entrevista)


def _cache_poner(version: int, datos: dict | None) -> None:
    with _candado_cache:
        _cache.update(version=version, datos=datos, hasta=time.monotonic() + _TTL_CACHE)


def _cache_invalidar() -> None:
    with _candado_cache:
        _cache.update(version=None, datos=None, hasta=0.0)


def leer(forzar: bool = False) -> tuple[int, dict | None]:
    """Devuelve (versión, datos). Versión 0 = todavía no se guardó nada. forzar=True ignora la lectura en memoria."""
    me = _base()
    if me is None:
        with _candado:
            if not ARCHIVO_LOCAL.exists():
                return 0, None
            d = json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8"))
            return d["version"], normalizar(d["datos"])
    with _candado_cache:
        if not forzar and _cache["version"] is not None and time.monotonic() < _cache["hasta"]:
            return _cache["version"], _cache["datos"]

    def _consultar(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA)
                _tabla_ok = True
            cur.execute("SELECT version, datos FROM planilla_compartida WHERE id = 1")
            return cur.fetchone()

    fila = me.con_reintento(_consultar)
    resultado = (fila[0], normalizar(fila[1])) if fila else (0, None)
    _cache_poner(*resultado)
    return resultado


def guardar(version: int, datos: dict) -> tuple[bool, int, dict | None]:
    """Guarda si nadie guardó desde `version`. Devuelve (ok, versión actual, datos actuales si no se pudo)."""
    normalizar(datos)  # un navegador con la versión vieja de la planilla no vuelve a meter estados que ya no existen
    me = _base()
    if me is None:
        with _candado:
            actual, previos = 0, None
            if ARCHIVO_LOCAL.exists():
                d = json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8"))
                actual, previos = d["version"], d["datos"]
            if actual != version:
                return False, actual, normalizar(previos)
            ARCHIVO_LOCAL.write_text(json.dumps({"version": actual + 1, "datos": datos}, ensure_ascii=False),
                                     encoding="utf-8")
            return True, actual + 1, None
    from psycopg2.extras import Json

    def _escribir(con):
        global _tabla_ok
        with con.cursor() as cur:  # una transacción: la fila queda bloqueada hasta guardar
            if not _tabla_ok:
                cur.execute(TABLA)
                _tabla_ok = True
            cur.execute("SELECT version, datos FROM planilla_compartida WHERE id = 1 FOR UPDATE")
            fila = cur.fetchone()
            actual = fila[0] if fila else 0
            if actual != version:
                return False, actual, normalizar(fila[1]) if fila else None
            if fila:
                cur.execute("UPDATE planilla_compartida SET version = %s, datos = %s, actualizado = now() WHERE id = 1",
                            (actual + 1, Json(datos)))
            else:
                cur.execute("INSERT INTO planilla_compartida (id, version, datos) VALUES (1, %s, %s) "
                            "ON CONFLICT (id) DO NOTHING", (actual + 1, Json(datos)))
                if cur.rowcount == 0:  # otra persona guardó la primera versión al mismo tiempo
                    cur.execute("SELECT version, datos FROM planilla_compartida WHERE id = 1")
                    fila = cur.fetchone()
                    return False, fila[0], normalizar(fila[1])
        return True, actual + 1, None

    ok, actual, previos = me.con_reintento(_escribir)
    if ok:
        _cache_poner(actual, datos)  # la próxima lectura ya sale de memoria con lo recién guardado
    else:
        _cache_invalidar()  # conflicto: alguien guardó antes, hay que releer
    return ok, actual, previos


def agregar_pieza(formato: str, titulo: str, notas: str = "", estado: int = 1, serie: str = "", area: str = "") -> str:
    """Suma una pieza nueva a la planilla compartida, por defecto en «En edición» (estado 1), y devuelve su id (P-NNN).

    Usa los mismos valores iniciales que «+ Pieza nueva» de la planilla. `estado` (0 a 5) y `serie` son opcionales.
    Si otra persona guardó en el medio (conflicto de versión), vuelve a leer y reintenta hasta 3 veces.
    """
    titulo = " ".join((titulo or "").split())
    if not titulo:
        raise ValueError("La pieza necesita un título.")
    if estado not in range(6):
        raise ValueError("Estado de pieza inválido.")
    estado = _estado(estado)  # 0 y 5 (ya no se usan) entran en «En edición»
    for _ in range(3):
        version, contenido = leer(True)
        if not contenido or not isinstance(contenido.get("D"), list):
            raise RuntimeError("La planilla todavía no tiene datos guardados: abrila una vez antes de enviar piezas.")
        piezas = contenido["D"]
        numero = max([0] + [int(p["id"][2:]) for p in piezas if str(p.get("id", ""))[2:].isdigit()]) + 1
        id_pieza = f"P-{numero:03d}"
        piezas.append({"id": id_pieza, "t": titulo, "f": formato, "se": serie, "fi": "", "ed": "", "st": estado, "m": "",
                       "e": "", "p": "", "n": notas.strip(), "le": ""})
        if area in ("audiovisual", "redes", "redaccion"):  # opcional: la pieza nace en esa área de Planillas
            piezas[-1]["az"] = area
        ok, _, _ = guardar(version, contenido)
        if ok:
            return id_pieza
    raise RuntimeError("No se pudo guardar en la planilla: otra persona está editando. Probá de nuevo.")


_CAMPOS_EDITABLES = {"t", "f", "se", "fi", "ed", "st", "m", "e", "p", "n", "le"}


def actualizar_pieza(id_pieza: str, st_min: int | None = None, **campos) -> dict:
    """Cambia campos de una pieza existente (por ejemplo st=1, n="...") y devuelve la pieza actualizada.
    `st_min` sube el estado hasta ese valor solo si la pieza está por debajo (nunca la baja).

    Mismo patrón que agregar_pieza: lee, modifica y guarda con la versión leída; ante un conflicto relee y reintenta
    hasta 3 veces. Levanta KeyError si la pieza no existe y ValueError si algún campo no se puede editar.
    """
    invalidos = set(campos) - _CAMPOS_EDITABLES
    if invalidos:
        raise ValueError(f"Campos que no se pueden editar: {', '.join(sorted(invalidos))}")
    if ("st" in campos and campos["st"] not in range(6)) or (st_min is not None and st_min not in range(6)):
        raise ValueError("Estado de pieza inválido.")
    if "st" in campos:
        campos["st"] = _estado(campos["st"])
    for _ in range(3):
        version, contenido = leer(True)
        if not contenido or not isinstance(contenido.get("D"), list):
            raise RuntimeError("La planilla todavía no tiene datos guardados: abrila una vez antes de enviar piezas.")
        pieza = next((p for p in contenido["D"] if p.get("id") == id_pieza), None)
        if pieza is None:
            raise KeyError(id_pieza)
        pieza.update(campos)
        if st_min is not None and int(pieza.get("st", 0)) < st_min:
            pieza["st"] = st_min
        ok, _, _ = guardar(version, contenido)
        if ok:
            return dict(pieza)
    raise RuntimeError("No se pudo guardar en la planilla: otra persona está editando. Probá de nuevo.")


def eliminar_pieza(id_pieza: str) -> dict:
    """Borra una pieza de la planilla (la que pidió Julito, después de la confirmación). Mismo patrón de versión que
    actualizar_pieza: si otra persona guardó en el medio, relee y reintenta. Devuelve la pieza borrada."""
    for _ in range(3):
        version, contenido = leer(True)
        if not contenido or not isinstance(contenido.get("D"), list):
            raise RuntimeError("La planilla todavía no tiene datos guardados.")
        pieza = next((p for p in contenido["D"] if p.get("id") == id_pieza), None)
        if pieza is None:
            raise KeyError(id_pieza)
        contenido["D"] = [p for p in contenido["D"] if p.get("id") != id_pieza]
        ok, _, _ = guardar(version, contenido)
        if ok:
            return dict(pieza)
    raise RuntimeError("No se pudo guardar en la planilla: otra persona está editando. Probá de nuevo.")
