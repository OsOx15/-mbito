"""Historial de análisis (`historial_analisis`): cada evaluación del motor queda guardada para acumular aprendizaje.

- Con DATABASE_URL (Render): en Neon, con la misma conexión que planillas, usuarios y el Oráculo. La tabla se crea
  con CREATE TABLE IF NOT EXISTS y no toca ninguna otra tabla ni dato.
- Sin DATABASE_URL (pruebas locales): en un archivo SQLite, resultados/historial_analisis.sqlite3.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

ARCHIVO_SQLITE = Path(__file__).resolve().parents[2] / "resultados" / "historial_analisis.sqlite3"
_candado = threading.Lock()
_tabla_ok = False

TABLA_PG = """
CREATE TABLE IF NOT EXISTS historial_analisis (
    id             BIGSERIAL PRIMARY KEY,
    creado         TIMESTAMPTZ NOT NULL DEFAULT now(),
    autor          TEXT NOT NULL DEFAULT '',
    origen         TEXT NOT NULL DEFAULT '',
    modo           TEXT NOT NULL DEFAULT '',
    formato        TEXT NOT NULL DEFAULT '',
    canal          TEXT NOT NULL DEFAULT '',
    tema           TEXT NOT NULL DEFAULT '',
    titulo         TEXT NOT NULL DEFAULT '',
    puntaje_global INTEGER,
    puntajes       JSONB NOT NULL DEFAULT '{}'::jsonb,
    pesos          JSONB NOT NULL DEFAULT '{}'::jsonb,
    reglas_restan  JSONB NOT NULL DEFAULT '[]'::jsonb,
    sugerencias    JSONB NOT NULL DEFAULT '[]'::jsonb
)
"""
TABLA_SQLITE = """
CREATE TABLE IF NOT EXISTS historial_analisis (
    id INTEGER PRIMARY KEY AUTOINCREMENT, creado TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, autor TEXT DEFAULT '',
    origen TEXT DEFAULT '', modo TEXT DEFAULT '', formato TEXT DEFAULT '', canal TEXT DEFAULT '', tema TEXT DEFAULT '',
    titulo TEXT DEFAULT '', puntaje_global INTEGER, puntajes TEXT DEFAULT '{}', pesos TEXT DEFAULT '{}',
    reglas_restan TEXT DEFAULT '[]', sugerencias TEXT DEFAULT '[]')
"""
COLUMNAS = ("autor", "origen", "modo", "formato", "canal", "tema", "titulo", "puntaje_global", "puntajes", "pesos",
            "reglas_restan", "sugerencias")
# nombre legible de cada regla que resta (para el resumen del Panel Admin)
REGLAS = {
    "sin_material": "Sin titular, copy ni imagen", "titular_largo": "Titular demasiado largo",
    "titular_corto": "Titular demasiado corto", "apertura_vaga": "Titular con apertura vaga",
    "clickbait": "Palabras de clickbait", "mayusculas": "Mayúsculas sostenidas", "exclamaciones": "Signos de exclamación",
    "emojis": "Emojis", "hashtags": "Demasiados hashtags", "sin_bajada": "Nota sin bajada",
    "bajada_repite": "La bajada repite el titular", "cuerpo_corto": "Cuerpo corto", "parrafos_largos": "Párrafos largos",
    "copy_largo": "Copy largo", "carrusel_corto": "Carrusel de menos de 3 slides", "carrusel_largo": "Carrusel de más de 10 slides",
    "imagen_chica": "Imagen con poca resolución", "poco_contraste": "Poco contraste",
    "real_bajo": "Rindió por debajo de la nota típica", "et_bajo": "El tema retiene poco",
    "ctr_bajo": "Poca recirculación del tema", "scroll_bajo": "Poco scroll en el tema",
    "retorno_bajo": "El tema no fideliza", "social_bajo": "El tema llega poco desde redes",
    "tema_rebota": "El tema viene rebotando", "sin_agenda": "Sin cruce con la agenda",
    "tema_poco_leido": "Las notas del tema se leen poco", "tema_nuevo": "Tema sin notas medidas",
    "atemporal": "Tema atemporal", "nombrar_evento": "No nombra el evento de agenda",
    "programar_evento": "Conviene programarla para el evento", "republicar_evento": "Conviene republicarla con el evento",
    "sin_cifra": "Sin cifra o dato concreto", "sin_intertitulos": "Sin intertítulos",
    "sin_tendencia": "Fuera de las tendencias del día", "titular_pregunta": "Titular en forma de pregunta",
}


def _neon():
    import momentos_entrevista as me

    return me if me.usa_base_de_datos() else None


def _pg(trabajo):
    me = _neon()

    def _hacer(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA_PG)
                _tabla_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _sqlite():
    ARCHIVO_SQLITE.parent.mkdir(exist_ok=True)
    con = sqlite3.connect(ARCHIVO_SQLITE, timeout=10)
    con.execute(TABLA_SQLITE)
    return con


def guardar(autor: str, origen: str, r: dict, pieza: dict) -> int | None:
    """Guarda el resultado del motor. Devuelve el id de la fila."""
    reglas = sorted({c for f in r["filtros"].values() for c in f.get("reglas_restan", []) if not c.startswith("ia_")})
    valores = (autor or "", origen or "", r["modo"], r["formato"], pieza.get("canal") or "", (pieza.get("tema") or "")[:120],
               (pieza.get("titulo") or "")[:200], r.get("global"),
               json.dumps({k: f.get("score") for k, f in r["filtros"].items()}),
               json.dumps(r.get("pesos_usados") or {}), json.dumps(reglas),
               json.dumps([{k: s[k] for k in ("accion", "filtros", "impacto")} for s in r.get("sugerencias", [])],
                          ensure_ascii=False))
    if _neon() is not None:
        def _ins(cur):
            cur.execute(f"INSERT INTO historial_analisis ({', '.join(COLUMNAS)}) VALUES "
                        "(%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s::jsonb) RETURNING id", valores)
            return cur.fetchone()[0]
        return _pg(_ins)
    with _candado, _sqlite() as con:
        cur = con.execute(f"INSERT INTO historial_analisis ({', '.join(COLUMNAS)}) VALUES ({', '.join('?' * 12)})",
                          valores)
        return cur.lastrowid


def _filas(n: int) -> list[tuple]:
    sql = ("SELECT modo, formato, puntaje_global, reglas_restan, puntajes FROM historial_analisis "
           "ORDER BY id DESC LIMIT {}")
    if _neon() is not None:
        def _sel(cur):
            cur.execute(sql.format("%s"), (n,))
            return cur.fetchall()
        return _pg(_sel)
    with _candado, _sqlite() as con:
        return con.execute(sql.format("?"), (n,)).fetchall()


def _json(v, defecto):
    if isinstance(v, (list, dict)):
        return v
    try:
        return json.loads(v or "")
    except (TypeError, ValueError):
        return defecto


def resumen(n: int = 5000) -> dict:
    """Promedio por formato, nueva vs. existente, promedio de cada filtro y las reglas que más veces restan."""
    filas = _filas(n)
    total = len(filas)
    por_formato: dict[str, list[int]] = {}
    por_modo: dict[str, list[int]] = {}
    por_filtro: dict[str, list[int]] = {}
    reglas: dict[str, int] = {}
    for modo, formato, g, rr, pj in filas:
        if g is not None:
            por_formato.setdefault(formato or "—", []).append(int(g))
            por_modo.setdefault(modo or "—", []).append(int(g))
        for k, v in (_json(pj, {}) or {}).items():
            if v is not None:
                por_filtro.setdefault(k, []).append(int(v))
        for c in _json(rr, []) or []:
            reglas[c] = reglas.get(c, 0) + 1
    prom = lambda xs: round(sum(xs) / len(xs)) if xs else None
    return {
        "total": total,
        "formatos": sorted(({"formato": k, "n": len(v), "promedio": prom(v)} for k, v in por_formato.items()),
                           key=lambda x: -x["n"]),
        "modos": {k: {"n": len(v), "promedio": prom(v)} for k, v in por_modo.items()},
        "filtros": {k: prom(v) for k, v in por_filtro.items()},
        "reglas": [{"clave": c, "regla": REGLAS.get(c, c), "veces": v, "pct": round(100 * v / total) if total else 0}
                   for c, v in sorted(reglas.items(), key=lambda x: -x[1])[:8]],
    }


def ultimos(n: int = 150) -> list[dict]:
    """Los últimos análisis guardados, para la tabla auditable del Panel Admin (solo lectura)."""
    cols = "id, creado, autor, origen, modo, formato, tema, titulo, puntaje_global, puntajes, reglas_restan, sugerencias"
    if _neon() is not None:
        def _sel(cur):
            fecha = "to_char(creado AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD HH24:MI')"
            cur.execute("SELECT " + cols.replace("creado", fecha, 1) + " FROM historial_analisis ORDER BY id DESC LIMIT %s",
                        (n,))
            return cur.fetchall()
        filas = _pg(_sel)
    else:
        with _candado, _sqlite() as con:
            filas = con.execute(f"SELECT {cols} FROM historial_analisis ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    out = []
    for f in filas:
        rr = _json(f[10], []) or []
        sug = _json(f[11], []) or []
        out.append({"id": f[0], "creado": str(f[1] or "")[:16], "autor": f[2] or "", "origen": f[3] or "", "modo": f[4] or "",
                    "formato": f[5] or "", "tema": f[6] or "", "titulo": f[7] or "", "global": f[8],
                    "puntajes": _json(f[9], {}) or {}, "reglas": [REGLAS.get(c, c) for c in rr], "sugerencias": sug,
                    "principal": (sug[0].get("accion") if sug and isinstance(sug[0], dict) else "")
                                 or (REGLAS.get(rr[0], rr[0]) if rr else "")})
    return out
