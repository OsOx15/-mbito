"""Cerebro Editorial: datos de Marfeel Compass + criterios editables de Ámbito.

Conexión online (API de Marfeel, token Bearer):
- Preferida: MARFEEL_API_EMAIL y MARFEEL_API_PASSWORD en Render → services/marfeel_client.py inicia sesión, guarda el token
  en memoria y lo renueva solo (ver ese módulo: límite de 1 consulta por minuto y benchmark de 30 días cacheado).
- Alternativa vieja: MARFEEL_API_TOKEN, MARFEEL_ACCOUNT_ID y MARFEEL_API_URL (o MARFEEL_ENDPOINT) en Render (tienen prioridad), o lo que un admin guarde en
  el Panel Admin (tabla plantillas_config, clave «marfeel»). El token de Marfeel vence a los 14 días: hay que renovarlo.
- El endpoint y el cuerpo del pedido son configurables (la API de reportes de Marfeel recibe la consulta en JSON);
  la respuesta se lee de forma flexible: se busca la lista de filas y se reconocen las columnas por nombre.

Respaldo sin credenciales: pegar el reporte (CSV o tabla copiada) o subir un .csv / .xlsx exportado de Compass.

Criterios (clave «cerebro_criterios», editables en pantalla): filtran el ruido (Home, Not Editorial, Unknown, Dólar,
Riesgo País…) salvo picos anormales y clasifican cada nota en Empujar YA, Ideal para video o Frenar.
"""
from __future__ import annotations

import io
import json
import logging
import math
import os
import re
import time
import unicodedata
from datetime import datetime, timezone

import requests

CLAVE_CONEXION = "marfeel"
CLAVE_CRITERIOS = "cerebro_criterios"
CLAVE_CONTEXTO = "cerebro_contexto"  # última foto del Radar (resumen chico) para calibrar al Oráculo
ENDPOINT_DEFECTO = "https://api.newsroom.bi/api/v1/reporting/query"

CRITERIOS_DEFECTO = {
    "reciente_h": 4,          # empujar: nota publicada hace menos de estas horas
    "et_empujar": 40,         # empujar: engagement time mínimo (s)
    "et_promedio": 25,        # promedio del diario (s): la nota tiene que superarlo
    "social_bajo": 10,        # empujar: % de lecturas que llegan de redes por debajo del cual se considera «baja distribución»
    "pv_video": 15000,        # video: páginas vistas acumuladas
    "et_video": 45,           # video: lectura sostenida (s)
    "et_frenar": 15,          # frenar: lectura por debajo de esto = rebote
    "caida_pct": -30,         # frenar: caída sostenida (% de variación)
    "pico_ruido_pv": 50000,   # el ruido (Home, Dólar…) solo aparece si supera este pico
    "ruido": "home, portada, dólar, dolar, riesgo país, riesgo pais, cotización, cotizacion, blue hoy, not editorial, unknown",
}
CATEGORIAS = {
    "empujar": ("Empujar YA en Redes / Carrusel", "redes", "CARRUSEL"),
    "video": ("Ideal para Video / Reel", "audiovisual", "REEL"),
    "frenar": ("Frenar / No invertir tiempo", "", ""),
}


from services.marfeel_client import ErrorMarfeel  # noqa: E402  (una sola clase de error para todo el Cerebro)


# ---------------------------------------------------------------- configuración guardada

def _leer(clave: str) -> dict:
    try:
        from services import plantillas_config

        return (plantillas_config.leer(clave) or {}).get("config") or {}
    except Exception:
        logging.exception("cerebro: no se pudo leer %s", clave)
        return {}


def _guardar(clave: str, valor: dict, autor: str) -> None:
    from services import plantillas_config

    plantillas_config.guardar(clave, valor, autor)


def criterios() -> dict:
    c = dict(CRITERIOS_DEFECTO)
    for k, v in _leer(CLAVE_CRITERIOS).items():
        if k in c and (isinstance(v, (int, float)) and k != "ruido" or k == "ruido" and isinstance(v, str)):
            c[k] = v
    return c


def guardar_criterios(c: dict, autor: str) -> None:
    limpio = {k: (str(c.get(k, d)) if k == "ruido" else float(c.get(k, d))) for k, d in CRITERIOS_DEFECTO.items()}
    _guardar(CLAVE_CRITERIOS, limpio, autor)


def conexion() -> dict:
    """{'token','cuenta','endpoint','cuerpo','origen'}: las variables de Render ganan sobre lo guardado."""
    g = _leer(CLAVE_CONEXION)
    token = os.getenv("MARFEEL_API_TOKEN", "").strip() or str(g.get("token", "")).strip()
    return {"token": token, "cuenta": os.getenv("MARFEEL_ACCOUNT_ID", "").strip() or str(g.get("cuenta", "")).strip(),
            "endpoint": (os.getenv("MARFEEL_API_URL", "").strip() or os.getenv("MARFEEL_ENDPOINT", "").strip()
                         or str(g.get("endpoint", "")).strip() or ENDPOINT_DEFECTO),
            "cuerpo": str(g.get("cuerpo", "")).strip(), "metrica_et": str(g.get("metrica_et", "")).strip(),
            "online": _cliente().hay_credenciales() or bool(token),
            "origen": ("Render (usuario API)" if _cliente().hay_credenciales() else
                       "Render" if os.getenv("MARFEEL_API_TOKEN", "").strip() else ("Panel Admin" if token else ""))}


def _cliente():
    from services import marfeel_client

    return marfeel_client


def guardar_conexion(token: str, cuenta: str, endpoint: str, cuerpo: str, autor: str, metrica_et: str | None = None) -> None:
    previo = _leer(CLAVE_CONEXION)
    if cuerpo.strip():
        json.loads(cuerpo)  # que sea JSON válido (ValueError si no)
    _guardar(CLAVE_CONEXION, {"token": token.strip() or previo.get("token", ""), "cuenta": cuenta.strip(),
                              "endpoint": endpoint.strip(), "cuerpo": cuerpo.strip(),
                              "metrica_et": (metrica_et if metrica_et is not None else previo.get("metrica_et", "")).strip()},
             autor)


def guardar_metrica_et(metrica_et: str, autor: str) -> None:
    """Cambia solo el id de la métrica de engagement time: el resto de la configuración guardada queda igual."""
    previo = dict(_leer(CLAVE_CONEXION) or {})
    previo["metrica_et"] = (metrica_et or "").strip()
    _guardar(CLAVE_CONEXION, previo, autor)


def estado() -> str:
    c = conexion()
    if _cliente().hay_credenciales():
        return ":material/check_circle: Conectado con el usuario de la API (Render) · token automático"
    if c["token"]:
        return f":material/check_circle: Token cargado ({c['origen']})" + (f" · cuenta {c['cuenta']}" if c["cuenta"] else "")
    return ":material/schedule: Pendiente de credenciales (mientras tanto, usá pegar o subir reporte)"


# ---------------------------------------------------------------- API online

def _cuerpo(c: dict) -> dict:
    if c["cuerpo"]:
        cuerpo = json.loads(c["cuerpo"].replace("{cuenta}", c["cuenta"]))
    else:  # consulta por defecto: artículos de las últimas 24 h con sus métricas principales
        cuerpo = {"granularity": "realtime", "limit": 200, "from": 0,
                  "dimensions": ["title", "url", "pageType", "publishTime"],
                  "metrics": ["pageViews", "averageEngagedTime", "socialPageViews", "trend"]}
        if c["cuenta"]:
            cuerpo["accountId"] = c["cuenta"]
    return cuerpo


def traer() -> list[dict]:
    """Pide el reporte a Marfeel y devuelve las notas normalizadas."""
    if _cliente().hay_credenciales():  # usuario de la API: notas de las últimas 24 h por páginas vistas
        et = _cliente().metrica_et()
        filas = _cliente().notas_recientes()
        if et:
            for f in filas:
                f["averageEngagedTime"] = f.pop(et, None)
        return normalizar([{"title": f.get("title"), "url": f.get("url"), "pageViews": f.get("pageViewsTotal"),
                            "uniqueUsers": f.get("uniqueUsers"),
                            **({"averageEngagedTime": f["averageEngagedTime"]} if et else {})} for f in filas])
    c = conexion()
    if not c["token"]:
        raise ErrorMarfeel("Todavía no hay token de Marfeel cargado.")
    try:
        r = requests.post(c["endpoint"], json=_cuerpo(c), timeout=25,
                          headers={"Authorization": f"Bearer {c['token']}", "Accept": "application/json"})
    except requests.RequestException as e:
        raise ErrorMarfeel(f"No se pudo llegar a Marfeel ({type(e).__name__}).") from None
    if r.status_code in (401, 403):
        raise ErrorMarfeel("Marfeel rechazó el token (vencido o sin el rol API habilitado). Generá uno nuevo.")
    if r.status_code == 404:
        raise ErrorMarfeel("Marfeel no encuentra ese endpoint: revisá la URL en el Panel Admin.")
    if r.status_code >= 400:
        raise ErrorMarfeel(f"Marfeel respondió con un error ({r.status_code}).")
    try:
        datos = r.json()
    except ValueError:
        raise ErrorMarfeel("Marfeel respondió algo que no es JSON.") from None
    filas = _buscar_filas(datos)
    if filas is None:
        raise ErrorMarfeel("La respuesta de Marfeel no trae una lista de notas reconocible: revisá el cuerpo del pedido.")
    return normalizar(filas)


def probar() -> str:
    t = time.time()
    notas = traer()
    return f"Conexión OK: {len(notas)} notas en {time.time() - t:.1f} s."


def _buscar_filas(d, profundidad: int = 0):
    """La primera lista de diccionarios dentro de la respuesta (rows, data, results…)."""
    if profundidad > 5:
        return None
    if isinstance(d, list) and d and all(isinstance(x, dict) for x in d[:5]):
        return d
    if isinstance(d, dict):
        for k in ("rows", "data", "results", "items", "articles", "pages"):
            if k in d:
                f = _buscar_filas(d[k], profundidad + 1)
                if f is not None:
                    return f
        for v in d.values():
            f = _buscar_filas(v, profundidad + 1)
            if f is not None:
                return f
    return None


# ---------------------------------------------------------------- respaldo: pegar o subir

def leer_reporte(texto: str = "", archivo: bytes | None = None, nombre: str = "") -> list[dict]:
    import pandas as pd

    if archivo is not None:
        if nombre.lower().endswith((".xlsx", ".xls")):
            df = pd.read_excel(io.BytesIO(archivo))
        else:
            df = pd.read_csv(io.BytesIO(archivo), sep=None, engine="python")
    else:
        texto = (texto or "").strip()
        if not texto:
            return []
        sep = "\t" if "\t" in texto.splitlines()[0] else None
        df = pd.read_csv(io.StringIO(texto), sep=sep, engine="python")
    df = df.dropna(how="all")
    return normalizar(df.to_dict("records"))


# ---------------------------------------------------------------- normalización de columnas

def _clave(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]", "", s)


ALIAS = {
    "titulo": ("title", "titulo", "headline", "name", "articletitle", "pagetitle", "nota"),
    "url": ("url", "canonical", "canonicalurl", "page", "path", "link", "pageurl"),
    "pv": ("pageviews", "pageview", "pvs", "pv", "views", "vistas", "paginasvistas", "visitas"),
    "et": ("averageengagedtime", "avgengagedtime", "engagementtime", "engagedtime", "avgengagementtime",
           "averageengagementtime", "et", "tiempo", "tiempodelectura", "tiempomedio", "engagement"),
    "publicado": ("publishtime", "publishdate", "publicationdate", "published", "publicado", "fecha", "fechapublicacion",
                  "datepublished", "firstpublished"),
    "edad_h": ("ageh", "agehours", "edadh", "horas", "hoursago"),
    "tipo": ("pagetype", "type", "contenttype", "tipo", "editorial", "category"),
    "social": ("socialshare", "social", "socialpct", "socialpageviews", "socialpv", "redes", "socialtraffic"),
    "tendencia": ("trend", "tendencia", "variation", "variacion", "delta", "change", "trendpct"),
    "seccion": ("section", "seccion", "vertical"),
    "usuarios": ("uniqueusers", "usuarios", "users", "usuariosunicos", "visitors"),
}
_MAPA = {a: campo for campo, alias in ALIAS.items() for a in alias}


def _num(v) -> float | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("%", "").replace("s", "").strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", s):  # mm:ss
        m, sg = s.split(":")
        return int(m) * 60 + int(sg)
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", s):  # 15.000 o 15.000,5
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _edad(v) -> float | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    try:
        if isinstance(v, (int, float)) and v > 1e9:  # epoch (s o ms)
            dt = datetime.fromtimestamp(v / 1000 if v > 1e11 else v, tz=timezone.utc)
        else:
            import pandas as pd

            txt = str(v).strip()
            try:  # ISO (2026-12-11 08:00, con o sin zona): lo más común en las exportaciones
                dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
            except ValueError:  # 11/12/2026 08:00: día primero, como en Argentina
                dt = pd.to_datetime(txt, dayfirst=True).to_pydatetime()
            if dt.tzinfo is None:  # sin zona: hora de Buenos Aires (UTC-3)
                from datetime import timedelta

                dt = dt.replace(tzinfo=timezone(timedelta(hours=-3)))
    except Exception:
        return None
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 3600)


def normalizar(filas: list[dict]) -> list[dict]:
    salida = []
    for f in filas:
        n = {}
        for k, v in f.items():
            campo = _MAPA.get(_clave(k))
            if campo and campo not in n:
                n[campo] = v
        titulo = str(n.get("titulo") or "").strip()
        url = str(n.get("url") or "").strip()
        if not titulo and not url:
            continue
        pv, et = _num(n.get("pv")), _num(n.get("et"))
        edad = _num(n.get("edad_h")) if n.get("edad_h") is not None else _edad(n.get("publicado"))
        social = _num(n.get("social"))
        if social is not None and pv and social > 100:  # vino como páginas vistas desde redes: pasa a %
            social = 100 * social / pv
        elif social is not None and social <= 1 and isinstance(n.get("social"), float):
            social *= 100
        salida.append({"titulo": titulo or url, "url": url, "pv": pv or 0.0, "et": et, "edad_h": edad,
                       "usuarios": _num(n.get("usuarios")),
                       "tipo": str(n.get("tipo") or "").strip(), "social": social,
                       "tendencia": _num(n.get("tendencia")), "seccion": str(n.get("seccion") or "").strip()})
    return salida


# ---------------------------------------------------------------- motor de criterios

def _es_ruido(n: dict, c: dict) -> bool:
    palabras = [p.strip() for p in _sin_tildes(c["ruido"]).split(",") if p.strip()]
    tipo = _sin_tildes(n["tipo"])
    if tipo and ("not editorial" in tipo or tipo in ("unknown", "home", "desconocido") or "noeditorial" in tipo):
        return True
    url = n["url"].split("?")[0].rstrip("/")
    if url and re.fullmatch(r"(https?://[^/]+)?", url):  # la portada
        return True
    texto = _sin_tildes(n["titulo"] + " " + n["url"])
    return any(p in texto for p in palabras)


def _es_portada(n: dict) -> bool:
    url = n["url"].split("?")[0].rstrip("/")
    return bool(re.fullmatch(r"(https?://[^/]+)?", url) and (url or _sin_tildes(n["titulo"]) in ("home", "portada")))


def _sin_tildes(s: str) -> str:
    return unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()


def clasificar(notas: list[dict], c: dict | None = None) -> dict:
    """{'empujar': [...], 'video': [...], 'frenar': [...], 'ruido': n, 'picos': [...], 'sin_accion': n, 'total': n}.
    Cada nota lleva 'motivo' y 'angulo' (para precargar Contenidos y la Planilla)."""
    c = c or criterios()
    out = {"empujar": [], "video": [], "frenar": [], "picos": [], "ruido": 0, "sin_accion": 0, "total": len(notas)}
    for n in notas:
        n = dict(n)
        if _es_portada(n):  # la Home siempre tiene mucho tráfico: nunca es una recomendación
            out["ruido"] += 1
            continue
        if _es_ruido(n, c):
            if n["pv"] > c["pico_ruido_pv"]:
                n["motivo"] = f"Ruido con pico anormal: {n['pv']:,.0f} pv (umbral {c['pico_ruido_pv']:,.0f})".replace(",", ".")
                out["picos"].append(n)
            else:
                out["ruido"] += 1
            continue
        et, edad, social, tend = n["et"], n["edad_h"], n["social"], n["tendencia"]
        puesto = False
        if (et is not None and et < c["et_frenar"]) or (tend is not None and tend <= c["caida_pct"]):
            n["motivo"] = (f"Rebote: {et:.0f} s de lectura" if et is not None and et < c["et_frenar"]
                           else f"Caída sostenida ({tend:+.0f} %)")
            out["frenar"].append(n)
            continue
        if (edad is not None and edad < c["reciente_h"] and et is not None and et > c["et_empujar"]
                and et > c["et_promedio"] and (social is None or social < c["social_bajo"])):
            soc = "sin dato de redes" if social is None else f"solo {social:.0f} % llega de redes"
            n["motivo"] = f"Publicada hace {edad:.1f} h · {et:.0f} s de lectura (promedio {c['et_promedio']:.0f} s) · {soc}"
            n["angulo"] = (f"Se lee mucho ({et:.0f} s) y casi no circula en redes: carrusel con las claves de la nota "
                           "para llevarla a Instagram.")
            out["empujar"].append(n)
            puesto = True
        if n["pv"] > c["pv_video"] and et is not None and et > c["et_video"]:
            m = dict(n)
            m["motivo"] = f"{n['pv']:,.0f} pv acumuladas · {et:.0f} s de lectura sostenida".replace(",", ".")
            m["angulo"] = (f"Tema con volumen ({n['pv']:,.0f} pv) y lectura larga: reel explicativo de 45-60 s con "
                           "el dato central.").replace(",", ".")
            out["video"].append(m)
            puesto = True
        if not puesto:
            out["sin_accion"] += 1
    for k in ("empujar", "video"):
        out[k].sort(key=lambda x: (x["et"] or 0) * (x["pv"] or 1), reverse=True)
    out["frenar"].sort(key=lambda x: x["pv"], reverse=True)
    return out


# ---------------------------------------------------------------- modo por volumen (sin tiempo de lectura)

SECCIONES = {"economia": "Economía", "politica": "Política", "mundo": "Mundo", "finanzas": "Finanzas",
             "negocios": "Negocios", "nacional": "Nacional", "informacion-general": "Información general",
             "lifestyle": "Lifestyle", "deportes": "Deportes", "espectaculos": "Espectáculos", "cultura": "Cultura",
             "tecnologia": "Tecnología", "opiniones": "Opinión", "agro": "Agro", "energia": "Energía",
             "anses": "ANSES", "municipios": "Municipios", "edicion-impresa": "Edición impresa",
             "ambito-nacional": "Nacional", "mundo-ambito": "Mundo", "ambito-biz": "Negocios"}


def seccion(url: str) -> str:
    """La sección de la nota leída de la URL (/economia/... → Economía)."""
    partes = [p for p in re.sub(r"^https?://[^/]+", "", str(url or "")).split("/") if p]
    if not partes:
        return ""
    p = partes[0].lower()
    return SECCIONES.get(p, p.replace("-", " ").capitalize() if len(partes) > 1 else "")


def es_nota(n: dict) -> bool:
    """Nota editorial de la edición Argentina: con slug, sin cotizaciones ni portadas de sección ni México."""
    url = n["url"].split("?")[0].rstrip("/")
    if not url or "/contenidos/" in url or "ambito.com/mexico" in url:
        return False
    if url.startswith("http") and "ambito.com" not in url:
        return False
    return url.rsplit("/", 1)[-1].count("-") >= 3 if url.startswith("http") else True


def hay_lectura(notas: list[dict]) -> bool:
    """True si el reporte trae tiempo de lectura (si no, se clasifica por volumen)."""
    return any(n.get("et") is not None for n in notas)


def clasificar_por_volumen(notas: list[dict], c: dict | None = None) -> dict:
    """Sin tiempo de lectura: {'top','empujar','video','ruido','total','editoriales','pv_bloque','mediana'}.
    - Top: las más leídas de las últimas 24 h.
    - Video / Reel: volumen alto (más de pv_video) y relectura (más de 1,15 páginas por usuario: vuelven o siguen).
    - Redes / Carrusel: interés fuerte (usuarios por encima de 1,5 veces la nota típica) que no entró al top 5:
      tracción probada que todavía se puede amplificar."""
    c = c or criterios()
    edit, ruido = [], 0
    for n in notas:
        n = dict(n)
        if _es_portada(n) or (_es_ruido(n, c) and n["pv"] <= c["pico_ruido_pv"]) or not es_nota(n):
            ruido += 1
            continue
        n["seccion"] = n.get("seccion") or seccion(n["url"])
        edit.append(n)
    edit.sort(key=lambda x: x["pv"] or 0, reverse=True)
    usuarios = sorted((n.get("usuarios") or n["pv"] or 0) for n in edit)
    mediana = usuarios[len(usuarios) // 2] if usuarios else 0
    milesf = lambda v: f"{v:,.0f}".replace(",", ".")
    out = {"top": [], "empujar": [], "video": [], "ruido": ruido, "total": len(notas), "editoriales": len(edit),
           "pv_bloque": sum(n["pv"] or 0 for n in edit), "mediana": mediana}
    for i, n in enumerate(edit[:10]):
        m = dict(n)
        m["motivo"] = f"#{i + 1} en lecturas de las últimas 24 h" + (f" · {m['seccion']}" if m["seccion"] else "")
        out["top"].append(m)
    usados = set()
    # video: entre las notas con más volumen del día (cuarto superior), las que la gente más vuelve a leer
    pvs = sorted(n["pv"] or 0 for n in edit)
    piso = max(pvs[int(len(pvs) * .75)] if pvs else 0, 1500)
    rels = sorted(n["pv"] / n["usuarios"] for n in edit if n.get("usuarios"))
    rel_med = rels[len(rels) // 2] if rels else 1.0
    candidatas = [(n["pv"] / n["usuarios"], n) for n in edit
                  if n.get("usuarios") and (n["pv"] or 0) >= piso and n["pv"] / n["usuarios"] >= max(1.05, rel_med * 1.05)]
    for rel, n in sorted(candidatas, key=lambda x: x[0] * (x[1]["pv"] or 0), reverse=True)[:6]:
        m = dict(n)
        m["motivo"] = (f"Mucho volumen y gente que vuelve a leerla ({rel:.2f} páginas por usuario)".replace(".", ",")
                       + (f" en {m['seccion']}" if m["seccion"] else "") + " · tema para explicar en video")
        m["angulo"] = (f"Tema con {milesf(n['pv'])} vistas y gente que vuelve a leerlo: reel explicativo de 45-60 s "
                       "con el dato central.")
        out["video"].append(m)
        usados.add(n["url"])
    for i, n in enumerate(edit):
        u = n.get("usuarios") or n["pv"] or 0
        if i < 5 or n["url"] in usados or not mediana or u < 1.5 * mediana or len(out["empujar"]) >= 8:
            continue
        m = dict(n)
        veces = u / mediana
        m["motivo"] = (f"Alto interés" + (f" en {m['seccion']}" if m["seccion"] else "")
                       + f": {veces:.1f} veces la nota típica de hoy".replace(".", ",")
                       + " · buen gancho para carrusel o placa")
        m["angulo"] = "Ya demostró interés en la web: carrusel con las claves de la nota para llevarla a Instagram."
        out["empujar"].append(m)
    return out


# ---------------------------------------------------------------- contexto para el Oráculo

def guardar_contexto(notas: list[dict], fuente: str, autor: str = "") -> None:
    """Guarda un resumen chico del último Radar (promedio real de lectura, notas que mejor rinden y las que rebotan)
    para que el Oráculo calibre sus puntajes con datos del diario. No guarda el reporte entero."""
    import time as _t

    c = criterios()
    r = clasificar(notas, c)
    editoriales = [n for n in notas if not _es_portada(n) and not _es_ruido(n, c) and n.get("et") is not None]
    peso = sum(n["pv"] or 0 for n in editoriales)
    et_medio = (sum((n["et"] or 0) * (n["pv"] or 0) for n in editoriales) / peso) if peso else None
    mejores = sorted([n for n in editoriales if n["et"] >= c["et_promedio"]], key=lambda n: n["et"] * (n["pv"] or 1),
                     reverse=True)[:6]
    corto = lambda n: {"titulo": n["titulo"][:110], "et": round(n["et"]) if n.get("et") is not None else None,
                       "pv": int(n["pv"] or 0), "social": round(n["social"]) if n.get("social") is not None else None,
                       "seccion": n.get("seccion", "")[:40]}
    foto = {"fecha": _t.strftime("%Y-%m-%d %H:%M"), "fuente": fuente, "notas": len(editoriales),
            "et_medio": round(et_medio, 1) if et_medio else None, "mejores": [corto(n) for n in mejores],
            "rebote": [corto(n) for n in r["frenar"][:4]]}
    _guardar(CLAVE_CONTEXTO, foto, autor or "radar")


def contexto_oraculo() -> str:
    """Texto con los umbrales activos de Compass, el benchmark real de 30 días (cacheado) y la última foto del Radar."""
    c = criterios()
    try:
        cli = _cliente()
        cli.actualizar_en_segundo_plano()  # solo si la foto tiene más de 12 h; no bloquea ni gasta consultas acá
        bench = cli.texto_benchmark()
    except Exception:
        logging.warning("cerebro: sin benchmark de Marfeel", exc_info=True)
        bench = ""
    lineas = [f"Umbrales activos de Marfeel Compass en Ámbito: promedio de engagement time del diario {c['et_promedio']} s; "
              f"una nota rinde bien desde {c['et_empujar']} s; por debajo de {c['et_frenar']} s es rebote; "
              f"lectura sostenida para video desde {c['et_video']} s y {c['pv_video']:,} páginas vistas; "
              f"distribución social baja por debajo de {c['social_bajo']} % de lecturas desde redes.".replace(",", ".")]
    if bench:
        lineas.append(bench)
    foto = _leer(CLAVE_CONTEXTO)
    if foto.get("notas"):
        medio = f"; engagement time medio ponderado medido: {foto['et_medio']} s" if foto.get("et_medio") else ""
        lineas.append(f"Último Radar ({foto.get('fecha', '')}, {foto['notas']} notas editoriales{medio}).")
        fmt = lambda n: (f"- «{n['titulo']}» · {n['et']} s · {n['pv']:,} pv".replace(",", ".")
                         + (f" · {n['social']} % redes" if n.get("social") is not None else ""))
        if foto.get("mejores"):
            lineas.append("Notas editoriales que mejor rinden ahora:")
            lineas += [fmt(n) for n in foto["mejores"]]
        if foto.get("rebote"):
            lineas.append("Notas con rebote o caída:")
            lineas += [fmt(n) for n in foto["rebote"]]
    return "\n".join(lineas)
