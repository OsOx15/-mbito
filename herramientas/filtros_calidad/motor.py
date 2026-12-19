"""Motor de puntajes (Scoring Engine): corre los 4 filtros, pondera según el modo y arma las 3 sugerencias.

    from herramientas.filtros_calidad import motor
    r = motor.evaluar({"titulo": …, "bajada": …, "texto": …, "canal": …, "tema": …, "n_imagenes": 2}, "nueva",
                      origen="oraculo", autor="…")

`modo`: "nueva" (pre-publicación: prevenir y ajustar antes de salir) o "existente" (auditoría: qué replicar y qué
mejorar si se reutiliza). Los filtros son Python puro; los datos que cruzan (Marfeel, Agenda) se leen de lo ya
guardado y quedan en memoria 5 minutos, así que una evaluación tarda milisegundos. Todo análisis se guarda en
`historial_analisis` (ver historial.py).
"""
from __future__ import annotations

import datetime as dt
import logging
import threading
import time

from . import agenda_oportunidad, config, editorial, historial, marfeel, metricool
from .base import NOMBRES, ORDEN

CLAVE_INDICES = "filtros_marfeel_indices"
ETIQUETAS = {
    "nueva": ((80, "Lista para publicar", "ok"), (60, "Ajustar antes de salir", "aj"), (0, "Replantear antes de salir", "no")),
    "existente": ((80, "Replicar el formato", "ok"), (60, "Reutilizable con ajustes", "aj"), (0, "No reutilizar tal cual", "no")),
}
_cache: dict = {"t": 0.0, "datos": None}
_candado = threading.Lock()


def formato_de(canal: str, n_imagenes: int = 0, tipo: str = "") -> str:
    canal = canal or ""
    if "Reels" in canal:
        return "reel"
    if canal.startswith("X"):
        return "x"
    if canal.startswith("Web") or "nota" in (tipo or ""):
        return "nota_web"
    if n_imagenes > 1:
        return "carrusel"
    if n_imagenes == 1:
        return "placa"
    return "copy"


def etiqueta(g: int | None, modo: str) -> tuple[str, str]:
    if g is None:
        return "Sin puntaje", "aj"
    for minimo, nombre, clase in ETIQUETAS.get(modo, ETIQUETAS["nueva"]):
        if g >= minimo:
            return nombre, clase
    return ETIQUETAS["nueva"][-1][1:]


# ---------------------------------------------------------------- datos que cruzan los filtros

def _leer_config(clave: str) -> dict:
    try:
        from services import plantillas_config

        return (plantillas_config.leer(clave) or {}).get("config") or {}
    except Exception:
        logging.info("filtros: no se pudo leer %s", clave, exc_info=True)
        return {}


def _hoy() -> dt.date:
    try:
        from services import agenda_editorial

        return agenda_editorial.hoy()  # fecha de Buenos Aires
    except Exception:
        return dt.date.today()


def datos(forzar: bool = False) -> dict:
    """Benchmark y Radar de Marfeel, índices importados, criterios y eventos de la Agenda (5 min en memoria)."""
    with _candado:
        if not forzar and _cache["datos"] is not None and time.time() - _cache["t"] < 300:
            return _cache["datos"]
    d: dict = {"bench": {}, "ctx": {}, "indices": {}, "criterios": {}, "base_pv": {}, "eventos": [], "tendencias": []}
    try:
        from services import marfeel_client

        d["bench"] = marfeel_client.benchmark()
        rad = marfeel_client._radar_guardado()
        d["radar"] = rad
        valores = sorted((f[0] or 0) for u, f in (rad.get("urls") or {}).items()
                         if u.rsplit("/", 1)[-1].count("-") >= 3 and "/mexico/" not in u and "/contenidos/" not in u)
        d["base_pv"] = {"24h": valores[len(valores) // 2] if valores else None, "30d": d["bench"].get("p50")}
    except Exception:
        logging.info("filtros: sin benchmark de Marfeel", exc_info=True)
    d["ctx"] = _leer_config("cerebro_contexto")
    d["indices"] = _leer_config(CLAVE_INDICES)
    try:
        from services import marfeel_client

        d["et_id"] = bool(marfeel_client.metrica_et())
    except Exception:
        d["et_id"] = False
    try:
        from services import marfeel as cerebro_marfeel

        d["criterios"] = cerebro_marfeel.criterios()
    except Exception:
        pass
    hoy = _hoy()
    try:
        from services import agenda_editorial

        d["eventos"] = agenda_editorial.listar((hoy - dt.timedelta(days=2)).isoformat(),
                                               (hoy + dt.timedelta(days=30)).isoformat())
    except Exception:
        logging.info("filtros: sin eventos de la Agenda", exc_info=True)
    d["tendencias"] = [n.get("titulo", "") for n in (d["ctx"].get("mejores") or [])[:6]] + \
                      [n.get("titulo", "") for n in (d["bench"].get("mejores") or [])[:6]]
    d["hoy"] = hoy
    with _candado:
        _cache.update(t=time.time(), datos=d)
    return d


# ---------------------------------------------------------------- integración

def _pesos(conf: dict, modo: str, filtros: dict) -> dict:
    """Peso efectivo (%) de cada filtro: solo los prendidos y con puntaje; el de un filtro sin datos se reparte."""
    base = {k: conf["pesos"][modo].get(k, 0) for k in ORDEN
            if conf["activos"].get(k) and filtros.get(k, {}).get("score") is not None}
    total = sum(base.values())
    if not total:
        return {}
    return {k: round(100 * v / total, 1) for k, v in base.items()}


def sugerencias(filtros: dict, pesos: dict, global_: int | None, modo: str, maximo: int = 3) -> list[dict]:
    """Cruza los filtros activos y devuelve las acciones de mayor impacto en el puntaje global, sin repetir: las
    acciones de un mismo grupo (titular, bajada, cuerpo, imagen, momento, tema, formato) se unen en una sola."""
    grupos: dict[str, list[tuple[dict, str, float]]] = {}
    for k, f in filtros.items():
        if f.get("estado") != "activo":
            continue
        w = pesos.get(k, 0) / 100 or .1  # un filtro sin puntaje igual aporta sus ideas, con poco peso
        for it in f.get("debilidades", []) + f.get("oportunidades", []):
            if it.get("accion"):
                grupos.setdefault(it.get("grupo") or it["clave"], []).append((it, k, it["impacto"] * w))
    salida = []
    for grupo, items in grupos.items():
        items.sort(key=lambda x: -x[2])
        principal = items[0][0]
        accion = principal["accion"]
        vistas = {principal["clave"]}
        extra = []
        for it, _, v in items[1:]:  # hasta 2 ajustes más del mismo grupo, en una sola sugerencia
            if it["clave"] not in vistas and v >= 1.5 and len(extra) < 2:
                vistas.add(it["clave"])
                extra.append(it["accion"][0].lower() + it["accion"][1:].rstrip("."))
        if extra:
            accion = accion.rstrip(".") + ". Además: " + "; ".join(extra) + "."
        filtros_ = []
        for _, k, _ in items:
            if NOMBRES[k] not in filtros_:
                filtros_.append(NOMBRES[k])
        mejora = sum(v for _, _, v in items[:3])
        salida.append({"accion": accion, "por_que": principal["texto"], "filtros": filtros_, "grupo": grupo,
                       "impacto": max(1, round(min(mejora, 100 - (global_ or 0))))})
    salida.sort(key=lambda s: (-s["impacto"], -len(s["filtros"])))
    return salida[:maximo]


def _puntos(p: dict) -> int:
    """Cuántos puntos desarrollables trae la pieza: datos concretos y bloques de texto (párrafos o slides)."""
    import re

    texto = " ".join(str(p.get(k) or "") for k in ("bajada", "texto"))
    cifras = len(set(re.findall(r"\d[\d.,]*\s*%?", texto)))
    bloques = len([x for x in re.split(r"\n\s*\n", str(p.get("texto") or "")) if len(x.split()) >= 6])
    return max(cifras, bloques)


def veredicto(p: dict, filtros: dict, g: int | None) -> dict:
    """Formato ideal para distribuir la pieza: Carrusel, Placa única o Ambas, con el motivo en una frase."""
    from .base import tiene_cifra

    ag = filtros.get("agenda") or {}
    ev = next((d for d in ag.get("detalle") or [] if d.get("indice") == "Evento de la agenda"
               and d.get("valor") not in (None, "", "sin cruce")), None)
    agenda_fuerte = bool(ev) and (ag.get("score") or 0) >= 75
    mf = filtros.get("marfeel") or {}
    lectura = any(f.startswith(("El tema retiene", "Las notas del tema generan más lecturas", "Scroll Depth"))
                  for f in mf.get("fortalezas") or [])
    n = _puntos(p)
    tit = (p.get("titulo") or "").strip()
    corto = 0 < len(tit) <= 75 and tiene_cifra(tit)
    if g is not None and g >= 80 and agenda_fuerte:
        return {"formato": "Ambas", "motivo": f"Puntaje alto y pega con «{ev['valor'][:60]}» ({ev['referencia'].split(' ·')[0]}): "
                                              "placa para el impacto y carrusel para explicar el contexto."}
    if n >= 3 or lectura or agenda_fuerte:
        if lectura:
            motivo = "El tema sostiene la lectura en Marfeel: hay público para recorrer varios slides."
        elif n >= 3:
            motivo = (f"Tiene {n} datos o bloques para desarrollar: da para un recorrido de slides." if n <= 8 else
                      f"Trae muchos datos y bloques para desarrollar ({n}): da para un carrusel de 5 a 8 slides.")
        else:
            motivo = f"Pega con «{ev['valor'][:60]}»: el carrusel deja explicar el contexto del evento."
        return {"formato": "Carrusel", "motivo": motivo}
    if corto:
        return {"formato": "Placa única", "motivo": "La fuerza está en un dato de titular corto y directo: rinde como "
                                                     "lectura rápida en el feed y en Discover."}
    return {"formato": "Placa única", "motivo": "Mensaje único y con pocos datos para desarrollar: mejor una placa clara "
                                                 "que un carrusel que se quede corto."}


def evaluar(pieza: dict, modo: str = "nueva", origen: str = "", autor: str = "", guardar: bool = True) -> dict:
    """Corre los filtros sobre la pieza y devuelve el resultado completo (y lo guarda en el historial).
    pieza: titulo, bajada, texto, canal, tema, tipo, n_imagenes, medidas, url, medido (métricas reales), ia."""
    t0 = time.perf_counter()
    modo = modo if modo in config.MODOS else "nueva"
    p = dict(pieza)
    p["modo"] = modo
    p["formato"] = p.get("formato") or formato_de(p.get("canal", ""), int(p.get("n_imagenes") or 0), p.get("tipo", ""))
    conf = config.leer()
    d = datos()
    filtros = {}
    for k, correr in (("editorial", lambda: editorial.evaluar(p)),
                      ("marfeel", lambda: marfeel.evaluar(p, d)),
                      ("agenda", lambda: agenda_oportunidad.evaluar(p, d["eventos"], d["tendencias"], d.get("hoy"))),
                      ("metricool", lambda: metricool.evaluar(p))):
        try:
            filtros[k] = correr()
        except Exception:
            logging.exception("filtros: falló el filtro %s", k)
            from .base import resultado

            filtros[k] = resultado(k, None, "Este filtro no pudo correr ahora.")
        filtros[k]["activo"] = bool(conf["activos"].get(k)) and filtros[k]["estado"] == "activo"
    pesos = _pesos(conf, modo, filtros)
    g = round(sum(filtros[k]["score"] * w for k, w in pesos.items()) / 100) if pesos else None
    nombre, clase = etiqueta(g, modo)
    r = {"modo": modo, "formato": p["formato"], "global": g, "etiqueta": nombre, "clase": clase, "filtros": filtros,
         "pesos_usados": pesos, "pesos_config": conf["pesos"][modo], "activos": conf["activos"],
         "sugerencias": sugerencias({k: f for k, f in filtros.items() if f["activo"]}, pesos, g, modo),
         "veredicto": veredicto(p, filtros, g), "ms": round((time.perf_counter() - t0) * 1000)}
    if guardar:
        try:
            r["id_historial"] = historial.guardar(autor, origen, r, p)
        except Exception:
            logging.exception("filtros: no se pudo guardar el análisis en historial_analisis")
            r["id_historial"] = None
    return r


# ---------------------------------------------------------------- índices de Marfeel importados (CSV / JSON)

_COLUMNAS = {
    "seccion": ("seccion", "section", "categoria", "category"),
    "titulo": ("titulo", "title", "titular", "headline"),
    "url": ("url", "link", "pagina", "page"),
    "ctr": ("ctr", "recirculacion", "recirculation", "recirculationrate", "clickthrough", "ctrrecirculacion"),
    "scroll": ("scroll", "scrolldepth", "profundidad", "scrolldepthpct", "avgscrolldepth"),
    "et": ("et", "engagementtime", "engagedtime", "averageengagedtime", "tiempo", "tiempodelectura"),
    "retorno": ("retorno", "returnrate", "tasaderetorno", "recurrencia", "returning", "loyalty"),
    "social": ("social", "discover", "socialshare", "share", "discovershare", "redes"),
}


def _clave_col(s: str) -> str:
    from .base import normal

    return normal(s).replace(" ", "")


def _valor(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("%", "").replace("s", "").strip()
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def importar_indices(archivo: bytes, nombre: str, autor: str) -> dict:
    """Lee un CSV o JSON exportado de Marfeel Compass y guarda los 5 índices por nota/sección (máx. 800 filas)."""
    import csv
    import io
    import json

    texto = archivo.decode("utf-8-sig", errors="replace")
    if nombre.lower().endswith(".json") or texto.lstrip()[:1] in "[{":
        crudo = json.loads(texto)
        if isinstance(crudo, dict):
            crudo = next((v for v in crudo.values() if isinstance(v, list)), [crudo])
        filas_in = [f for f in crudo if isinstance(f, dict)]
    else:
        dialecto = csv.Sniffer().sniff(texto[:4000], delimiters=",;\t") if texto.strip() else csv.excel
        filas_in = list(csv.DictReader(io.StringIO(texto), dialect=dialecto))
    mapa = {}
    for col in (filas_in[0].keys() if filas_in else []):
        c = _clave_col(col)
        for campo, alias in _COLUMNAS.items():
            if campo not in mapa.values() and any(c == a or c.startswith(a) for a in alias):
                mapa[col] = campo
                break
    filas = []
    for f in filas_in[:800]:
        n = {campo: f.get(col) for col, campo in mapa.items()}
        fila = {k: str(n.get(k) or "").strip()[:160] for k in ("seccion", "titulo", "url")}
        for k in marfeel.INDICES:
            fila[k] = _valor(n.get(k))
        if (fila["titulo"] or fila["seccion"] or fila["url"]) and any(fila[k] is not None for k in marfeel.INDICES):
            filas.append(fila)
    if not filas:
        raise ValueError("No encontré filas con índices. El archivo necesita una columna de título, sección o URL y al "
                         "menos una de: CTR / recirculación, scroll, engagement time, retorno o social / Discover.")
    promedios = {}
    for k in marfeel.INDICES:
        vals = [f[k] for f in filas if f[k] is not None]
        promedios[k] = round(sum(vals) / len(vals), 2) if vals else None
    g = {"fecha": _ahora_art(), "fuente": nombre, "filas": filas, "promedios": promedios,
         "por_seccion": marfeel.por_seccion(filas), "columnas": sorted(set(mapa.values()))}
    from services import plantillas_config

    plantillas_config.guardar(CLAVE_INDICES, g, autor)
    datos(forzar=True)
    return g


def indices_guardados() -> dict:
    return _leer_config(CLAVE_INDICES)


def _ahora_art() -> str:
    try:
        from zoneinfo import ZoneInfo

        return dt.datetime.now(ZoneInfo("America/Argentina/Buenos_Aires")).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return time.strftime("%Y-%m-%d %H:%M")


def antiguedad(fecha: str) -> tuple[int | None, str]:
    """Días desde la última carga del reporte de Compass y un texto corto («hoy», «hace 3 días»)."""
    try:
        d = (_hoy() - dt.date.fromisoformat(str(fecha)[:10])).days
    except (TypeError, ValueError):
        return None, ""
    return d, "hoy" if d <= 0 else "ayer" if d == 1 else f"hace {d} días"


# columnas que espera el importador (el nombre exacto de la primera; también acepta los alias de _COLUMNAS)
COLUMNAS_EJEMPLO = [
    ("titulo", "Título de la nota", "texto", "Uno de los tres es obligatorio"),
    ("seccion", "Sección (economia, politica…)", "texto", "Recomendada: arma el promedio por tema"),
    ("url", "URL de la nota", "texto", ""),
    ("ctr_recirculacion", "CTR / recirculación", "% (ej. 12,4)", "Opcional"),
    ("scroll_depth", "Scroll depth promedio", "% (ej. 58)", "Opcional"),
    ("engagement_time", "Engagement time promedio", "segundos (ej. 41)", "Opcional"),
    ("tasa_de_retorno", "Tasa de retorno (usuarios recurrentes)", "% (ej. 33)", "Opcional"),
    ("discover_social", "Tráfico de Discover y redes", "% (ej. 9,5)", "Opcional"),
]
CSV_EJEMPLO = ("titulo,seccion,url,ctr_recirculacion,scroll_depth,engagement_time,tasa_de_retorno,discover_social\n"
               "\"El dólar blue cerró en alza\",economia,https://www.ambito.com/economia/dolar-blue-cerro-alza-n0000001,"
               "14.2,61.5,38,31.0,8.4\n"
               "\"Qué se vota en el Senado esta semana\",politica,https://www.ambito.com/politica/que-se-vota-senado-semana-n0000002,"
               "11.8,55.0,44,27.5,5.1\n")
