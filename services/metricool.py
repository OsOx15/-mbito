"""Metricool (Instagram): métricas reales de las publicaciones, guardadas en Neon y cruzadas con el Oráculo.

Tres vías de entrada, todas terminan en `ingestar()`:
- API de Metricool (`sincronizar`): GET /v2/analytics/posts/instagram con el token en X-Mc-Auth y userId/blogId.
- CSV exportado de Metricool (`importar_archivo`), para planes sin API.
- Webhook POST /api/metricool/ingestar (servidor.py), para un cron, Make o Zapier.

Qué se guarda (solo datos livianos):
- Tabla `metricool_posts` (CREATE TABLE IF NOT EXISTS; en local, SQLite en resultados/metricool.sqlite3): una fila por
  publicación (sin duplicar por id o URL), sus métricas y el vínculo con `historial_analisis`.
- plantillas_config «metricool_conexion» (token, userId, blogId, días) y «metricool_estado» (última sincronización).
  Las variables de Render METRICOOL_API_TOKEN, METRICOOL_USER_ID y METRICOOL_BLOG_ID ganan sobre lo guardado.

No toca ninguna otra tabla. El cruce solo lee `historial_analisis`.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import threading
from pathlib import Path

BASE_API = "https://app.metricool.com/api"
CLAVE_CONEXION = "metricool_conexion"
CLAVE_ESTADO = "metricool_estado"
ARCHIVO_SQLITE = Path(__file__).resolve().parents[1] / "resultados" / "metricool.sqlite3"
ZONA = "America/Argentina/Buenos_Aires"
_candado = threading.Lock()
_tabla_ok = False

TABLA_PG = """
CREATE TABLE IF NOT EXISTS metricool_posts (
    id            TEXT PRIMARY KEY,
    red           TEXT NOT NULL DEFAULT 'instagram',
    fecha         TIMESTAMPTZ,
    url           TEXT NOT NULL DEFAULT '',
    texto         TEXT NOT NULL DEFAULT '',
    tipo          TEXT NOT NULL DEFAULT '',
    alcance       DOUBLE PRECISION,
    impresiones   DOUBLE PRECISION,
    me_gusta      DOUBLE PRECISION,
    comentarios   DOUBLE PRECISION,
    guardados     DOUBLE PRECISION,
    compartidos   DOUBLE PRECISION,
    interacciones DOUBLE PRECISION,
    origen        TEXT NOT NULL DEFAULT '',
    analisis_id   BIGINT,
    vinculo       TEXT NOT NULL DEFAULT '',
    similitud     DOUBLE PRECISION,
    actualizado   TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
TABLA_SQLITE = """
CREATE TABLE IF NOT EXISTS metricool_posts (
    id TEXT PRIMARY KEY, red TEXT DEFAULT 'instagram', fecha TEXT, url TEXT DEFAULT '', texto TEXT DEFAULT '',
    tipo TEXT DEFAULT '', alcance REAL, impresiones REAL, me_gusta REAL, comentarios REAL, guardados REAL,
    compartidos REAL, interacciones REAL, origen TEXT DEFAULT '', analisis_id INTEGER, vinculo TEXT DEFAULT '',
    similitud REAL, actualizado TEXT DEFAULT CURRENT_TIMESTAMP)
"""
METRICAS = ("alcance", "impresiones", "me_gusta", "comentarios", "guardados", "compartidos", "interacciones")
COLUMNAS = ("id", "red", "fecha", "url", "texto", "tipo", *METRICAS, "origen")
ORIGENES = {"api": "API", "webhook": "Automático / Webhook", "csv": "Manual CSV"}

# alias de columnas del export de Metricool (español e inglés) y de los campos de la API
_ALIAS = {
    "id": ("id", "postid", "mediaid", "idpublicacion", "identificador"),
    "fecha": ("fecha", "date", "publishedat", "published", "datetime", "created", "fechadepublicacion", "timestamp"),
    "url": ("url", "link", "enlace", "permalink", "posturl"),
    "texto": ("texto", "text", "content", "contenido", "copy", "caption", "descripcion", "description", "titulo"),
    "tipo": ("tipo", "type", "mediatype", "formato", "format"),
    "alcance": ("alcance", "reach"),
    "impresiones": ("impresiones", "impressions", "impressionstotal", "views", "visualizaciones", "reproducciones"),
    "me_gusta": ("megusta", "likes", "like"),
    "comentarios": ("comentarios", "comments"),
    "guardados": ("guardados", "saved", "saves", "guardado"),
    "compartidos": ("compartidos", "shares", "shared", "compartido"),
    "interacciones": ("interacciones", "interactions", "engagementtotal", "totalinteractions"),
}

COLUMNAS_EJEMPLO = [
    ("fecha", "Fecha de publicación", "AAAA-MM-DD o DD/MM/AAAA (con hora opcional)", "Obligatoria"),
    ("texto", "Copy de la publicación", "texto", "Obligatorio si no hay link"),
    ("link", "Link de la publicación", "https://www.instagram.com/p/…", "Recomendado: evita duplicados"),
    ("tipo", "Tipo", "Carrusel, Imagen, Reel", "Opcional"),
    ("alcance", "Alcance", "número", "Recomendado"),
    ("impresiones", "Impresiones", "número", "Opcional"),
    ("me_gusta", "Me gusta", "número", "Opcional"),
    ("comentarios", "Comentarios", "número", "Opcional"),
    ("guardados", "Guardados", "número", "Recomendado"),
    ("compartidos", "Compartidos", "número", "Recomendado"),
    ("interacciones", "Interacciones totales", "número", "Opcional (si falta, se suman las anteriores)"),
]
CSV_EJEMPLO = ("fecha,texto,link,tipo,alcance,impresiones,me_gusta,comentarios,guardados,compartidos,interacciones\n"
               "2026-12-14 10:30,\"El dólar blue cerró la semana en alza: las claves\",https://www.instagram.com/p/EJEMPLO1/,"
               "Carrusel,48210,61340,2210,84,512,390,3196\n"
               "2026-12-15 18:00,\"Qué se vota en el Senado esta semana\",https://www.instagram.com/p/EJEMPLO2/,"
               "Imagen,21500,26020,940,51,88,64,1143\n")


class ErrorMetricool(Exception):
    pass


# ---------------------------------------------------------------- configuración

def _leer(clave: str) -> dict:
    try:
        from services import plantillas_config

        return (plantillas_config.leer(clave) or {}).get("config") or {}
    except Exception:
        logging.info("metricool: no se pudo leer %s", clave, exc_info=True)
        return {}


def _guardar(clave: str, valor: dict, autor: str) -> None:
    from services import plantillas_config

    plantillas_config.guardar(clave, valor, autor)


def conexion() -> dict:
    """Credenciales vigentes. Las variables de Render ganan sobre lo guardado en el Panel Admin."""
    g = _leer(CLAVE_CONEXION)
    env = {k: os.getenv(v, "").strip() for k, v in (("token", "METRICOOL_API_TOKEN"), ("user_id", "METRICOOL_USER_ID"),
                                                     ("blog_id", "METRICOOL_BLOG_ID"))}
    c = {k: env[k] or str(g.get(k) or "").strip() for k in env}
    c["desde_render"] = {k: bool(env[k]) for k in env}
    try:
        c["dias"] = int(g.get("dias") or 30)
    except (TypeError, ValueError):
        c["dias"] = 30
    return c


def hay_credenciales() -> bool:
    c = conexion()
    return bool(c["token"] and c["user_id"] and c["blog_id"])


def guardar_conexion(token: str, user_id: str, blog_id: str, dias: int, autor: str) -> None:
    """Guarda lo cargado en el Panel Admin. Un token vacío conserva el anterior (el campo no lo muestra)."""
    g = _leer(CLAVE_CONEXION)
    nuevo = {"token": (token or "").strip() or g.get("token", ""), "user_id": (user_id or "").strip(),
             "blog_id": (blog_id or "").strip(), "dias": int(dias) if dias in (7, 14, 30, 60, 90) else 30}
    _guardar(CLAVE_CONEXION, nuevo, autor)


def estado() -> dict:
    return _leer(CLAVE_ESTADO)


def ahora_art() -> str:
    try:
        from zoneinfo import ZoneInfo

        return dt.datetime.now(ZoneInfo(ZONA)).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return dt.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- API de Metricool

def _pedir(ruta: str, params: dict, timeout: int = 25):
    import requests

    c = conexion()
    faltan = [n for k, n in (("token", "API Token"), ("user_id", "User ID"), ("blog_id", "Blog ID")) if not c[k]]
    if faltan:
        raise ErrorMetricool("Falta cargar: " + ", ".join(faltan) + ".")
    try:
        r = requests.get(BASE_API + ruta, headers={"X-Mc-Auth": c["token"], "Accept": "application/json"},
                         params={"userId": c["user_id"], "blogId": c["blog_id"], **params}, timeout=timeout)
    except requests.RequestException as e:
        raise ErrorMetricool(f"No se pudo llegar a Metricool ({type(e).__name__}). Probá de nuevo en un rato.") from e
    if r.status_code in (401, 403):
        raise ErrorMetricool("Metricool rechazó las credenciales: revisá el API Token, el User ID y el Blog ID "
                             "(el token está en Metricool → Configuración de la cuenta → API; la API requiere el plan "
                             "Advanced o superior).")
    if r.status_code == 404:
        raise ErrorMetricool("Metricool no encontró la marca: revisá el Blog ID (aparece en la URL al abrir la marca).")
    if r.status_code >= 400:
        raise ErrorMetricool(f"Metricool respondió con error {r.status_code}.")
    try:
        return r.json()
    except ValueError as e:
        raise ErrorMetricool("Metricool respondió algo que no es JSON.") from e


def _rango(dias: int) -> dict:
    hoy = dt.date.today()
    return {"from": f"{(hoy - dt.timedelta(days=dias)).isoformat()}T00:00:00", "to": f"{hoy.isoformat()}T23:59:59",
            "timezone": ZONA}


def _lista(d) -> list[dict]:
    if isinstance(d, list):
        return [x for x in d if isinstance(x, dict)]
    if isinstance(d, dict):
        for k in ("data", "posts", "items", "results"):
            if isinstance(d.get(k), list):
                return [x for x in d[k] if isinstance(x, dict)]
    return []


def probar() -> str:
    """Valida las credenciales con un pedido chico (los posts de Instagram de los últimos 2 días)."""
    d = _pedir("/v2/analytics/posts/instagram", _rango(2), timeout=15)
    n = len(_lista(d))
    return f"Conectado con Metricool: la API respondió ({n} publicaciones de Instagram en los últimos 2 días)."


def sincronizar(dias: int | None = None, origen: str = "api", autor: str = "") -> dict:
    dias = dias or conexion()["dias"]
    posts = _lista(_pedir("/v2/analytics/posts/instagram", _rango(dias), timeout=40))
    r = ingestar(posts, origen, autor)
    r["dias"] = dias
    return r


# ---------------------------------------------------------------- normalización

def _clave(s: str) -> str:
    from herramientas.filtros_calidad.base import normal

    return normal(str(s)).replace(" ", "")


def _num(v):
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        for k in ("value", "total", "count"):
            if k in v:
                return _num(v[k])
        return None
    s = re.sub(r"[^\d,.\-]", "", str(v))
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif s.count(".") > 1 or (s.count(".") == 1 and len(s.split(".")[1]) == 3 and len(s) > 4):
        s = s.replace(".", "")  # 48.210 = miles
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _fecha(v) -> str | None:
    """Fecha ISO con zona. Sin zona se toma como hora de Argentina."""
    if isinstance(v, dict):
        v = v.get("dateTime") or v.get("date") or v.get("value")
    art = dt.timezone(dt.timedelta(hours=-3))
    if isinstance(v, (int, float)) and v > 10**9:
        return dt.datetime.fromtimestamp(v / 1000 if v > 10**11 else v, art).isoformat(timespec="minutes")
    s = str(v or "").strip().replace("Z", "+00:00")
    if not s:
        return None
    d = None
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        m = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?:[ T,]+(\d{1,2}):(\d{2}))?", s)
        if m:
            try:
                d = dt.datetime(int(m[3]), int(m[2]), int(m[1]), int(m[4] or 0), int(m[5] or 0))
            except ValueError:
                d = None
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=art)
    return d.isoformat(timespec="minutes")


def _normalizar(crudo: dict, origen: str) -> dict | None:
    """Un post de la API, del CSV o del webhook, llevado a las columnas de la tabla."""
    plano = {}
    for k, v in crudo.items():
        if isinstance(v, dict) and not any(x in v for x in ("dateTime", "value", "total", "count")):
            for k2, v2 in v.items():
                plano.setdefault(_clave(k2), v2)
        else:
            plano.setdefault(_clave(k), v)
    p = {}
    for campo, alias in _ALIAS.items():
        for a in alias:
            if a in plano and plano[a] not in (None, ""):
                p[campo] = plano[a]
                break
    fila = {"red": "instagram", "fecha": _fecha(p.get("fecha")), "url": str(p.get("url") or "").strip()[:400],
            "texto": re.sub(r"\s+", " ", str(p.get("texto") or "")).strip()[:2000], "tipo": str(p.get("tipo") or "")[:40],
            "origen": ORIGENES.get(origen, origen)}
    for m in METRICAS:
        fila[m] = _num(p.get(m))
    if fila["interacciones"] is None:
        partes = [fila[m] for m in ("me_gusta", "comentarios", "guardados", "compartidos") if fila[m] is not None]
        fila["interacciones"] = sum(partes) if partes else None
    if not (fila["url"] or fila["texto"]) or not fila["fecha"]:
        return None
    if all(fila[m] is None for m in METRICAS):
        return None
    base = str(p.get("id") or "").strip() or fila["url"] or (fila["fecha"][:16] + fila["texto"][:80])
    fila["id"] = "ig:" + hashlib.sha1(base.lower().rstrip("/").encode("utf-8")).hexdigest()[:20]
    return fila


def leer_archivo(archivo: bytes, nombre: str) -> list[dict]:
    texto = archivo.decode("utf-8-sig", errors="replace")
    if nombre.lower().endswith(".json") or texto.lstrip()[:1] in "[{":
        return _lista(json.loads(texto)) or ([json.loads(texto)] if texto.lstrip()[:1] == "{" else [])
    if not texto.strip():
        return []
    try:
        dialecto = csv.Sniffer().sniff(texto[:4000], delimiters=",;\t")
    except csv.Error:
        dialecto = csv.excel
    return list(csv.DictReader(io.StringIO(texto), dialect=dialecto))


def importar_archivo(archivo: bytes, nombre: str, autor: str = "", origen: str = "csv") -> dict:
    filas = leer_archivo(archivo, nombre)
    r = ingestar(filas, origen, autor, fuente=nombre)
    if not r["leidas"]:
        raise ErrorMetricool("No encontré publicaciones con métricas. El archivo necesita la fecha, el copy o el link, "
                             "y al menos una métrica (alcance, guardados, compartidos, interacciones…).")
    return r


# ---------------------------------------------------------------- base de datos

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


def _guardar_posts(filas: list[dict]) -> tuple[int, int]:
    """Inserta o actualiza por id (sin duplicar). Conserva el vínculo con el análisis. Devuelve (nuevas, actualizadas)."""
    if not filas:
        return 0, 0
    ids = [f["id"] for f in filas]
    vals = [tuple(f.get(c) for c in COLUMNAS) for f in filas]
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNAS if c != "id")
    if _neon() is not None:
        def _hacer(cur):
            cur.execute("SELECT id FROM metricool_posts WHERE id = ANY(%s)", (ids,))
            ya = {r[0] for r in cur.fetchall()}
            cur.executemany(f"INSERT INTO metricool_posts ({', '.join(COLUMNAS)}) VALUES ({', '.join(['%s'] * len(COLUMNAS))}) "
                            f"ON CONFLICT (id) DO UPDATE SET {sets}, actualizado = now()", vals)
            return len(set(ids) - ya), len(set(ids) & ya)
        return _pg(_hacer)
    with _candado, _sqlite() as con:
        marcas = ",".join("?" * len(ids))
        ya = {r[0] for r in con.execute(f"SELECT id FROM metricool_posts WHERE id IN ({marcas})", ids)}
        con.executemany(f"INSERT INTO metricool_posts ({', '.join(COLUMNAS)}) VALUES ({', '.join('?' * len(COLUMNAS))}) "
                        f"ON CONFLICT (id) DO UPDATE SET {sets}, actualizado = CURRENT_TIMESTAMP", vals)
        return len(set(ids) - ya), len(set(ids) & ya)


CAMPOS_LECTURA = ("id", "fecha", "url", "texto", "tipo", *METRICAS, "origen", "analisis_id", "vinculo", "similitud")


def posts(n: int = 400) -> list[dict]:
    cols = ", ".join(CAMPOS_LECTURA)
    if _neon() is not None:
        def _sel(cur):
            fecha = "to_char(fecha AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD HH24:MI')"
            cur.execute(f"SELECT {cols.replace('fecha', fecha, 1)} FROM metricool_posts "
                        "ORDER BY fecha DESC NULLS LAST LIMIT %s", (n,))
            return cur.fetchall()
        filas = _pg(_sel)
    else:
        with _candado, _sqlite() as con:
            filas = con.execute(f"SELECT {cols} FROM metricool_posts ORDER BY fecha DESC LIMIT ?", (n,)).fetchall()
    out = []
    for f in filas:
        d = dict(zip(CAMPOS_LECTURA, f))
        d["fecha"] = str(d["fecha"] or "").replace("T", " ")[:16]
        out.append(d)
    return out


def _set_vinculo(pid: str, analisis_id, vinculo: str, similitud) -> None:
    if _neon() is not None:
        _pg(lambda cur: cur.execute("UPDATE metricool_posts SET analisis_id = %s, vinculo = %s, similitud = %s WHERE id = %s",
                                    (analisis_id, vinculo, similitud, pid)))
        return
    with _candado, _sqlite() as con:
        con.execute("UPDATE metricool_posts SET analisis_id = ?, vinculo = ?, similitud = ? WHERE id = ?",
                    (analisis_id, vinculo, similitud, pid))


def vincular(pid: str, analisis_id: int | None) -> None:
    """Vínculo manual desde el Panel Admin. None = «sin análisis» (el cruce automático no lo vuelve a tocar)."""
    _set_vinculo(pid, analisis_id, "manual", None)


# ---------------------------------------------------------------- ingesta, cruce y contraste

def ingestar(crudos: list[dict], origen: str, autor: str = "", fuente: str = "") -> dict:
    filas, vistos = [], set()
    for c in crudos[:2000]:
        if not isinstance(c, dict):
            continue
        f = _normalizar(c, origen)
        if f and f["id"] not in vistos:
            vistos.add(f["id"])
            filas.append(f)
    nuevas, act = _guardar_posts(filas)
    vinculados = cruzar() if filas else 0
    est = {"fecha": ahora_art(), "origen": ORIGENES.get(origen, origen), "leidas": len(filas), "nuevas": nuevas,
           "actualizadas": act, "fuente": fuente}
    if filas:
        _guardar(CLAVE_ESTADO, est, autor or est["origen"])
    return {**est, "vinculados": vinculados}


def _parse(s: str):
    try:
        return dt.datetime.fromisoformat(str(s).replace(" ", "T")[:16])
    except ValueError:
        return None


def _similitud(a: str, b: str) -> float:
    from herramientas.filtros_calidad.base import raices

    ra, rb = raices(a), raices(b)
    if not ra or not rb:
        return 0.0
    return len(ra & rb) / min(len(ra), len(rb))


def candidatos(post: dict, analisis: list[dict], n: int = 5) -> list[tuple[float, dict]]:
    """Análisis parecidos por titular/copy y hechos entre 14 días antes y 2 días después de publicar."""
    fp = _parse(post["fecha"])
    out = []
    for a in analisis:
        fa = _parse(a["creado"])
        if fp and fa and not (-2 <= (fp - fa).total_seconds() / 86400 <= 14):
            continue
        s = _similitud(post["texto"] or post["url"], " ".join((a["titulo"], a["tema"])))
        if s > 0:
            out.append((round(s, 2), a))
    return sorted(out, key=lambda x: -x[0])[:n]


def cruzar(umbral: float = 0.5) -> int:
    """Vincula cada publicación sin vínculo manual con el análisis más parecido. Devuelve cuántas quedaron vinculadas."""
    from herramientas.filtros_calidad import historial

    analisis = historial.ultimos(1500)
    n = 0
    for p in posts(800):
        if p["vinculo"] == "manual":
            n += p["analisis_id"] is not None
            continue
        c = candidatos(p, analisis, 1)
        if c and c[0][0] >= umbral:
            if p["analisis_id"] != c[0][1]["id"]:
                _set_vinculo(p["id"], c[0][1]["id"], "auto", c[0][0])
            n += 1
        elif p["analisis_id"] is not None:
            _set_vinculo(p["id"], None, "", None)
    return n


# peso de cada métrica en el rendimiento real (cada una relativa al promedio del período)
PESOS_REAL = {"alcance": 0.35, "guardados": 0.25, "compartidos": 0.2, "interacciones": 0.2}


def rendimiento(lista: list[dict]) -> dict[str, dict]:
    """Índice real de cada post (1,0 = promedio del período) y su nivel Alto / Medio / Bajo."""
    prom = {}
    for m in PESOS_REAL:
        v = [p[m] for p in lista if p.get(m)]
        prom[m] = sum(v) / len(v) if v else None
    out = {}
    for p in lista:
        tot = pes = 0.0
        for m, w in PESOS_REAL.items():
            if prom[m] and p.get(m) is not None:
                tot += w * (p[m] / prom[m])
                pes += w
        if not pes:
            continue
        idx = round(tot / pes, 2)
        out[p["id"]] = {"indice": idx, "nivel": "Alto" if idx >= 1.2 else "Bajo" if idx < 0.8 else "Medio"}
    return out


def _nivel_pred(g) -> str | None:
    if g is None:
        return None
    return "Alto" if g >= 80 else "Bajo" if g < 60 else "Medio"


def contraste(dias: int = 90) -> dict:
    """Todo lo que muestra «Contraste: Puntaje vs. Resultado Real en IG»."""
    from herramientas.filtros_calidad import historial

    lista = posts(800)
    limite = dt.datetime.now() - dt.timedelta(days=dias)
    periodo = [p for p in lista if (_parse(p["fecha"]) or dt.datetime.now()) >= limite] or lista
    rend = rendimiento(periodo)
    analisis = {a["id"]: a for a in historial.ultimos(1500)}
    filas = []
    for p in periodo:
        r = rend.get(p["id"])
        a = analisis.get(p["analisis_id"]) if p["analisis_id"] is not None else None
        pred = _nivel_pred(a["global"]) if a else None
        resultado = None
        if a and r and pred:
            if pred == r["nivel"] or (pred == "Alto" and r["indice"] >= 1.0) or (pred == "Bajo" and r["indice"] < 1.0):
                resultado = "Acierto"
            else:
                resultado = "Desvío"
        filas.append({"post": p, "analisis": a, "real": r, "pred": pred, "resultado": resultado})
    con = [f for f in filas if f["resultado"]]
    altos = [f for f in con if f["pred"] == "Alto"]
    precision = round(100 * sum(1 for f in altos if f["real"]["indice"] >= 1.0) / len(altos)) if altos else None
    aciertos = round(100 * sum(1 for f in con if f["resultado"] == "Acierto") / len(con)) if con else None
    return {"filas": filas, "vinculados": len(con), "total": len(periodo), "altos": len(altos), "precision": precision,
            "aciertos": aciertos, "insights": _insights(con), "estado": estado()}


def _insights(con: list[dict]) -> list[str]:
    """Qué reglas y qué filtros del Oráculo coinciden (o no) con el rendimiento real en Instagram."""
    if len(con) < 4:
        return []
    out = []
    # reglas: rendimiento de las piezas donde restó vs. donde no
    reglas: dict[str, list[float]] = {}
    for f in con:
        for r in f["analisis"]["reglas"]:
            reglas.setdefault(r, []).append(f["real"]["indice"])
    prom_tot = sum(f["real"]["indice"] for f in con) / len(con)
    for regla, vals in sorted(reglas.items(), key=lambda x: -len(x[1])):
        if len(vals) < 2:
            continue
        sin = [f["real"]["indice"] for f in con if regla not in f["analisis"]["reglas"]]
        m_con = sum(vals) / len(vals)
        m_sin = sum(sin) / len(sin) if sin else prom_tot
        if m_con < m_sin - 0.15:
            out.append(f"«{regla}» acierta: las {len(vals)} piezas penalizadas rindieron {round(100 * (1 - m_con / m_sin))} % "
                       "menos que el resto. Conviene mantener o subir su peso.")
        elif m_con > m_sin + 0.1:
            out.append(f"«{regla}» no coincide con Instagram: las {len(vals)} piezas penalizadas rindieron "
                       f"{round(100 * (m_con / m_sin - 1))} % más que el resto. Revisar si debe restar en redes.")
        if len(out) >= 4:
            break
    # filtros: correlación entre su puntaje y el rendimiento real
    from herramientas.filtros_calidad.base import NOMBRES

    for k, nombre in NOMBRES.items():
        pares = [(f["analisis"]["puntajes"].get(k), f["real"]["indice"]) for f in con
                 if f["analisis"]["puntajes"].get(k) is not None]
        if len(pares) < 4:
            continue
        r = _pearson(pares)
        if r is None:
            continue
        if r >= 0.3:
            out.append(f"El filtro {nombre} anticipa bien el rendimiento en Instagram (correlación {r:+.2f}): "
                       "se puede darle más peso.")
        elif r <= 0:
            out.append(f"El filtro {nombre} no anticipa el rendimiento en Instagram (correlación {r:+.2f}): "
                       "conviene bajarle el peso para piezas de redes.")
    return out[:6]


def _pearson(pares: list[tuple[float, float]]) -> float | None:
    n = len(pares)
    mx = sum(x for x, _ in pares) / n
    my = sum(y for _, y in pares) / n
    sx = sum((x - mx) ** 2 for x, _ in pares) ** 0.5
    sy = sum((y - my) ** 2 for _, y in pares) ** 0.5
    if not sx or not sy:
        return None
    return round(sum((x - mx) * (y - my) for x, y in pares) / (sx * sy), 2)


# ---------------------------------------------------------------- webhook

def secreto_valido(dado: str) -> bool:
    import hmac

    esperado = os.getenv("METRICOOL_WEBHOOK_SECRET", "").strip()
    return bool(esperado) and hmac.compare_digest(esperado.encode(), (dado or "").strip().encode())


def ingestar_webhook(cuerpo: bytes, tipo: str) -> dict:
    """Con cuerpo (JSON o CSV): lo guarda. Sin cuerpo: sincroniza por API si hay credenciales."""
    if cuerpo and cuerpo.strip():
        nombre = "webhook.json" if "json" in (tipo or "") or cuerpo.lstrip()[:1] in b"[{" else "webhook.csv"
        crudos = leer_archivo(cuerpo, nombre)
        return ingestar(crudos, "webhook", "Automático / Webhook", fuente=nombre)
    if not hay_credenciales():
        raise ErrorMetricool("Sin datos en el pedido y sin credenciales de la API de Metricool para sincronizar.")
    return sincronizar(origen="webhook", autor="Automático / Webhook")
