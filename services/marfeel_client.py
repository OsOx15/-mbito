"""Cliente de la Reporting API de Marfeel Compass (https://api.newsroom.bi).

Autenticación: con MARFEEL_API_EMAIL y MARFEEL_API_PASSWORD (Render o .env) se hace POST /api/user/signin y se obtiene un
token Bearer (vale hasta 14 días). El token queda en memoria con su vencimiento y se renueva solo si la API responde 401/403
o cuando está por vencer. Nunca se escribe en logs ni en la base.

Límite de Marfeel: 1 consulta por minuto y 500 filas por respuesta, compartido por toda la cuenta. Por eso:
- las consultas se espacian solas (61 s entre una y otra en este servidor);
- un «Exceeded rate limit» (llega con 429 o incluso con 200) se reintenta una vez si quien llama acepta esperar;
- el benchmark de 30 días se pide pocas veces (cada 12 h, en segundo plano) y se guarda en Neon (plantillas_config,
  clave «marfeel_benchmark»): el Oráculo y Julito leen esa foto y no gastan consultas.

Métricas confirmadas contra la API de Ámbito: uniqueUsers, pageViewsTotal, pageViewsPerUser, newArticles.
Dimensiones: url, title, mediumInternal. Las métricas que la API no reconoce se descartan en silencio, así que el tiempo de
lectura (engagement time) se configura aparte: MARFEEL_METRICA_ET en Render o el campo del Panel Admin, con el id que
muestra Compass → Explore → «Get JSON API».
"""
from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time

import sys

import requests

BASE = "https://api.newsroom.bi"
SIGNIN = BASE + "/api/user/signin"
QUERY = BASE + "/api/dashboard/query"
CLAVE_BENCHMARK = "marfeel_benchmark"
CLAVE_RADAR = "marfeel_radar_urls"   # métricas por URL del último Radar (24 h), para no gastar cuota al analizar un link
INTERVALO = 61          # s entre consultas (límite de la cuenta: 1 por minuto)
VIGENCIA_BENCH = 12 * 3600

_lock_token = threading.Lock()
_lock_ritmo = threading.Lock()
_lock_bench = threading.Lock()
_token: dict = {"valor": "", "vence": 0.0}
_ultima = {"t": 0.0}
_bench_corriendo = {"si": False}
_radar_mem: dict = {"t": 0.0, "fecha": "", "urls": {}}


class ErrorMarfeel(RuntimeError):
    """Mensaje mostrable tal cual (nunca incluye credenciales ni el token)."""


class LimiteMarfeel(ErrorMarfeel):
    """Marfeel permite 1 consulta por minuto para toda la cuenta."""

    def __init__(self, espera: int):
        super().__init__(f"Marfeel permite 1 consulta por minuto para toda la cuenta: probá de nuevo en {espera} s.")
        self.espera = espera


# ---------------------------------------------------------------- credenciales y token

def _credenciales() -> tuple[str, str]:
    return os.getenv("MARFEEL_API_EMAIL", "").strip(), os.getenv("MARFEEL_API_PASSWORD", "").strip()


def hay_credenciales() -> bool:
    e, p = _credenciales()
    return bool(e and p)


def metrica_et() -> str:
    """Id de la métrica de engagement time (vacío si todavía no se configuró)."""
    v = os.getenv("MARFEEL_METRICA_ET", "").strip()
    if v:
        return v
    try:
        from services import plantillas_config

        return str(((plantillas_config.leer("marfeel") or {}).get("config") or {}).get("metrica_et", "")).strip()
    except Exception:
        return ""


def _vencimiento(token: str) -> float:
    """El «exp» del JWT; si no se puede leer, 13 días desde ahora."""
    try:
        carga = token.split(".")[1]
        carga += "=" * (-len(carga) % 4)
        exp = float(json.loads(base64.urlsafe_b64decode(carga)).get("exp") or 0)
        if exp > 1e11:
            exp /= 1000
        if exp > time.time():
            return exp
    except Exception:
        pass
    return time.time() + 13 * 86400


def _signin() -> str:
    email, clave = _credenciales()
    if not (email and clave):
        raise ErrorMarfeel("Faltan MARFEEL_API_EMAIL y MARFEEL_API_PASSWORD en Render.")
    try:
        r = requests.post(SIGNIN, json={"email": email, "password": clave}, timeout=25,
                          headers={"Accept": "application/json"})
    except requests.RequestException as e:
        raise ErrorMarfeel(f"No se pudo llegar a Marfeel ({type(e).__name__}).") from None
    if r.status_code in (400, 401, 403, 404):
        raise ErrorMarfeel("Marfeel rechazó el usuario o la contraseña de la API (revisá que tenga el rol API).")
    if r.status_code >= 400:
        raise ErrorMarfeel(f"Marfeel respondió con un error al iniciar sesión ({r.status_code}).")
    try:
        d = r.json()
    except ValueError:
        raise ErrorMarfeel("Marfeel respondió algo que no es JSON al iniciar sesión.") from None
    token = (d.get("token") or (d.get("data") or {}).get("token") or "") if isinstance(d, dict) else ""
    if not token:
        raise ErrorMarfeel("Marfeel no devolvió el token de la API.")
    _token.update(valor=token, vence=_vencimiento(token))
    logging.info("Marfeel: token renovado (vence en %.1f días)", (_token["vence"] - time.time()) / 86400)
    return token


def token(forzar: bool = False) -> str:
    with _lock_token:
        if forzar or not _token["valor"] or _token["vence"] - time.time() < 3600:
            return _signin()
        return _token["valor"]


# ---------------------------------------------------------------- consultas

def _limitado(r: requests.Response) -> bool:
    if r.status_code == 429:
        return True
    try:
        d = r.json()
    except ValueError:
        return False
    return isinstance(d, dict) and "rate limit" in str(d.get("msg", "")).lower()


def _turno(espera_max: float) -> None:
    """Respeta el intervalo entre consultas. Si habría que esperar más de espera_max, avisa en vez de bloquear."""
    falta = _ultima["t"] + INTERVALO - time.time()
    if falta > espera_max:
        raise LimiteMarfeel(int(falta) + 1)
    if falta > 0:
        time.sleep(falta)


def consulta(metricas: list[str], agrupar: list[str] | None = None, dias: int = 30, filtros: list | None = None,
             orden: str | None = None, limite: int | None = None, granularidad: str = "none",
             espera_max: float = 0, timeout: float = 60) -> list[dict]:
    """POST /api/dashboard/query con el cuerpo estándar. Devuelve la respuesta (una entrada por métrica).
    espera_max: segundos que quien llama acepta esperar su turno (0 en pantalla; 150 en segundo plano)."""
    cuerpo = {"dates": {"period": "preset", "preset": f"last{dias}days"} if dias in (7, 30) else
              {"last": {"number": dias, "dimension": "day"}},
              "filters": list(filtros or []), "groupBy": list(agrupar or []), "metrics": list(metricas),
              "order": {"metric": orden or metricas[0], "sort": "DESC"}, "granularity": granularidad,
              "discardOld": False}
    if limite:
        cuerpo.update(limit=min(int(limite), 500), **{"from": 0})
    renovado = reintentado = False
    while True:
        with _lock_ritmo:
            _turno(espera_max)
            tok = token()
            try:
                r = requests.post(QUERY, json=cuerpo, timeout=timeout,
                                  headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"})
            except requests.RequestException as e:
                raise ErrorMarfeel(f"No se pudo llegar a Marfeel ({type(e).__name__}).") from None
            finally:
                _ultima["t"] = time.time()
        if r.status_code in (401, 403) and not renovado:  # token vencido o revocado: uno nuevo y otra vez
            renovado = True
            token(forzar=True)
            espera_max = max(espera_max, INTERVALO + 5)
            continue
        if _limitado(r):
            if espera_max >= INTERVALO and not reintentado:
                reintentado = True
                continue
            raise LimiteMarfeel(INTERVALO)
        if r.status_code == 204:
            return []
        if r.status_code in (401, 403):
            raise ErrorMarfeel("Marfeel rechazó el acceso de la API aun con un token nuevo (revisá el rol API).")
        if r.status_code >= 400:
            raise ErrorMarfeel(f"Marfeel respondió con un error ({r.status_code}).")
        try:
            d = r.json()
        except ValueError:
            raise ErrorMarfeel("Marfeel respondió algo que no es JSON.") from None
        if not isinstance(d, list):
            raise ErrorMarfeel("La respuesta de Marfeel no tiene el formato esperado.")
        return d


def totales(resp: list[dict]) -> dict:
    """{métrica: total}."""
    return {m.get("metric"): m.get("total") for m in resp if isinstance(m, dict)}


def filas(resp: list[dict]) -> list[dict]:
    """Une las métricas de una consulta agrupada: una fila por grupo con sus dimensiones (url, title…) y métricas."""
    por_clave: dict[str, dict] = {}
    for m in resp:
        nombre = m.get("metric")
        for v in ((m.get("actualData") or {}).get("values") or []):
            f = por_clave.setdefault(v.get("key"), {i.get("type"): i.get("value") for i in v.get("items") or []})
            f[nombre] = v.get("total")
    return list(por_clave.values())


# ---------------------------------------------------------------- Radar (notas de las últimas 24 h)

def notas_recientes(espera_max: float = 0) -> list[dict]:
    """Filas crudas para el Radar: url, title, pageViewsTotal (y engagement time si está configurado)."""
    et = metrica_et()
    met = ["pageViewsTotal", "uniqueUsers"] + ([et] if et else [])
    res = filas(consulta(met, ["url", "title"], dias=1, orden="pageViewsTotal", limite=300, espera_max=espera_max))
    try:
        _guardar_radar(res, et)
    except Exception:
        logging.warning("Marfeel: no se pudo guardar el índice de URLs del Radar", exc_info=True)
    return res


# ---------------------------------------------------------------- métricas de una URL (caché primero)

def norm_url(url: str) -> str:
    """https://www.ambito.com/seccion/slug sin parámetros, ancla ni barra final (en minúscula)."""
    u = str(url or "").strip().split("#")[0].split("?")[0].rstrip("/").lower()
    u = u.replace("http://", "https://", 1)
    if u.startswith("https://ambito.com"):
        u = u.replace("https://ambito.com", "https://www.ambito.com", 1)
    return u


def _compacto(f: dict, et: str) -> list:
    v = lambda x: round(float(x), 1) if isinstance(x, (int, float)) else None
    return [v(f.get("pageViewsTotal")), v(f.get("uniqueUsers")), v(f.get(et)) if et else None,
            str(f.get("title") or "")[:140]]


def _guardar_radar(res: list[dict], et: str) -> None:
    urls = {norm_url(f.get("url")): _compacto(f, et) for f in res if "ambito.com" in str(f.get("url") or "")}
    _radar_mem.update(t=time.time(), fecha=time.strftime("%Y-%m-%d %H:%M"), urls=urls)
    from services import plantillas_config

    plantillas_config.guardar(CLAVE_RADAR, {"fecha": _radar_mem["fecha"], "et": bool(et), "urls": urls}, "radar")


def _radar_guardado() -> dict:
    if _radar_mem["urls"] and time.time() - _radar_mem["t"] < 1800:
        return {"fecha": _radar_mem["fecha"], "urls": _radar_mem["urls"]}
    try:
        from services import plantillas_config

        g = (plantillas_config.leer(CLAVE_RADAR) or {}).get("config") or {}
        if g.get("urls"):
            _radar_mem.update(t=time.time(), fecha=g.get("fecha", ""), urls=g["urls"])
        return g
    except Exception:
        return {}


def _armar(fila: list, fuente: str, periodo: str, fecha: str) -> dict:
    pv, usuarios, et, titulo = (list(fila) + [None, None, None, ""])[:4]
    return {"fuente": fuente, "periodo": periodo, "fecha": fecha, "pv": pv, "usuarios": usuarios, "et": et,
            "titulo": titulo or ""}


def cupo_libre() -> bool:
    """True si en este servidor no se usó la consulta del último minuto."""
    return time.time() - _ultima["t"] >= INTERVALO and not _lock_ritmo.locked()


def metricas_url(url: str, en_vivo: bool = True) -> dict | None:
    """Métricas reales de una nota de ambito.com sin gastar cuota si se puede:
    1) el Radar de las últimas 24 h (memoria o Neon), 2) el ranking de 30 días del benchmark, 3) solo si no está en
    caché y hay cupo libre en este minuto, una consulta en vivo de 8 s. Cualquier error → None (respaldo silencioso)."""
    clave = norm_url(url)
    if "ambito.com/" not in clave:
        return None
    try:
        rad = _radar_guardado()
        if fila := (rad.get("urls") or {}).get(clave):
            return _armar(fila, "Radar Marfeel · caché", "últimas 24 h", rad.get("fecha", ""))
        b = benchmark()
        if fila := (b.get("urls") or {}).get(clave):
            return _armar(fila, "Ranking Marfeel · caché", "últimos 30 días", b.get("fecha", ""))
    except Exception:
        logging.info("Marfeel: caché de URLs ilegible", exc_info=True)
    if not (en_vivo and hay_credenciales() and cupo_libre()):
        return None
    try:
        et = metrica_et()
        t = totales(consulta(["pageViewsTotal", "uniqueUsers"] + ([et] if et else []),
                             filtros=[{"filter": "url", "op": "eq", "value": [url.split("#")[0].split("?")[0]]}],
                             dias=30, timeout=8, espera_max=0))
        if not t.get("pageViewsTotal"):
            return None
        return _armar([t.get("pageViewsTotal"), t.get("uniqueUsers"), t.get(et) if et else None, ""],
                      "Marfeel en vivo", "últimos 30 días", time.strftime("%Y-%m-%d %H:%M"))
    except Exception:
        logging.info("Marfeel: consulta en vivo de la URL sin respuesta", exc_info=True)
        return None


def texto_metricas(m: dict | None) -> str:
    """«12.345 páginas vistas · 9.870 usuarios · 48 s de lectura (Radar Marfeel, últimas 24 h)»."""
    if not m or not m.get("pv"):
        return ""
    partes = [f"{_miles(m['pv'])} páginas vistas"]
    if m.get("usuarios"):
        partes.append(f"{_miles(m['usuarios'])} usuarios")
    if m.get("et"):
        partes.append(f"{round(float(m['et']))} s de lectura")
    return " · ".join(partes) + f" ({m['fuente']}, {m['periodo']}" + (f", {m['fecha']}" if m.get("fecha") else "") + ")"


# ---------------------------------------------------------------- benchmark editorial (30 días, cacheado)

def _es_editorial(url: str, titulo: str) -> bool:
    from services import marfeel

    if "ambito.com" not in (url or ""):
        return False  # recomendador de Marfeel, otros dominios
    n = {"url": url or "", "titulo": titulo or "", "tipo": ""}
    if marfeel._es_portada(n) or marfeel._es_ruido(n, marfeel.criterios()):
        return False
    if "/contenidos/" in url:  # cotizaciones y páginas de servicio
        return False
    ultimo = url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    return ultimo.count("-") >= 3  # una nota tiene slug; «/economia» o «/mexico» son portadas de sección


def _es_mexico(url: str) -> bool:
    return "ambito.com/mexico/" in (url or "")


def _pct(valores: list[float], p: float) -> float:
    v = sorted(valores)
    if not v:
        return 0.0
    i = min(len(v) - 1, max(0, round(p * (len(v) - 1))))
    return float(v[i])


def calcular_benchmark() -> dict:
    """Pide a Marfeel el benchmark de 30 días (3 consultas, ~2 min por el límite). Pensado para segundo plano."""
    et = metrica_et()
    t = totales(consulta(["uniqueUsers", "pageViewsTotal", "pageViewsPerUser", "newArticles"] + ([et] if et else []),
                         espera_max=150))
    top = filas(consulta(["pageViewsTotal", "uniqueUsers"] + ([et] if et else []), ["url", "title"], orden="pageViewsTotal",
                         limite=300, espera_max=150))
    medio = filas(consulta(["pageViewsTotal"], ["mediumInternal"], orden="pageViewsTotal", espera_max=150))
    todas = [f for f in top if _es_editorial(str(f.get("url") or ""), str(f.get("title") or ""))]
    editoriales = [f for f in todas if not _es_mexico(str(f.get("url") or ""))]  # el equipo trabaja la edición Argentina
    mexico = [float(f.get("pageViewsTotal") or 0) for f in todas if _es_mexico(str(f.get("url") or ""))]
    pvs = [float(f.get("pageViewsTotal") or 0) for f in editoriales]
    total_medio = sum(float(f.get("pageViewsTotal") or 0) for f in medio) or 1
    limpiar = lambda s: str(s or "").replace(" | Ámbito", "").replace("| Ámbito", "").strip()[:120]
    return {
        "fecha": time.strftime("%Y-%m-%d %H:%M"), "dias": 30,
        "usuarios": t.get("uniqueUsers"), "pv": t.get("pageViewsTotal"), "pv_por_usuario": t.get("pageViewsPerUser"),
        "notas_nuevas": t.get("newArticles"), "et_medio": t.get(et) if et else None,
        "pv_por_nota_nueva": round((t.get("pageViewsTotal") or 0) / t["newArticles"]) if t.get("newArticles") else None,
        "editoriales_top": len(editoriales), "mexico_top": len(mexico), "mexico_p50": round(_pct(mexico, .5)),
        "p50": round(_pct(pvs, .5)), "p90": round(_pct(pvs, .9)), "minimo_top": round(min(pvs)) if pvs else None,
        "mejores": [{"titulo": limpiar(f.get("title")), "url": str(f.get("url") or "")[:200],
                     "pv": int(f.get("pageViewsTotal") or 0), "et": f.get(et) if et else None}
                    for f in editoriales[:12]],
        "urls": {norm_url(f.get("url")): _compacto(f, et) for f in top if "ambito.com/" in str(f.get("url") or "")},
        "trafico": {str(f.get("mediumInternal") or "otro"): round(100 * float(f.get("pageViewsTotal") or 0) / total_medio, 1)
                    for f in medio[:8]},
    }


def benchmark() -> dict:
    """La última foto guardada (puede estar vacía)."""
    try:
        from services import plantillas_config

        return (plantillas_config.leer(CLAVE_BENCHMARK) or {}).get("config") or {}
    except Exception:
        logging.warning("Marfeel: no se pudo leer el benchmark guardado", exc_info=True)
        return {}


def _viejo(b: dict) -> bool:
    try:
        return time.time() - time.mktime(time.strptime(b["fecha"], "%Y-%m-%d %H:%M")) > VIGENCIA_BENCH
    except Exception:
        return True


def actualizar_benchmark(forzar: bool = False, autor: str = "marfeel") -> dict:
    """Recalcula y guarda (bloquea ~2 min). Si ya hay una actualización corriendo, devuelve lo guardado."""
    if not hay_credenciales():
        raise ErrorMarfeel("Faltan MARFEEL_API_EMAIL y MARFEEL_API_PASSWORD en Render.")
    if not _lock_bench.acquire(blocking=False):
        return benchmark()
    try:
        b = benchmark()
        if not forzar and b and not _viejo(b):
            return b
        _bench_corriendo["si"] = True
        nuevo = calcular_benchmark()
        from services import plantillas_config

        plantillas_config.guardar(CLAVE_BENCHMARK, nuevo, autor)
        return nuevo
    finally:
        _bench_corriendo["si"] = False
        _lock_bench.release()


def actualizar_en_segundo_plano(forzar: bool = False, autor: str = "marfeel") -> bool:
    """Lanza la actualización sin bloquear la pantalla. True si arrancó."""
    if not hay_credenciales() or _bench_corriendo["si"] or (not forzar and not _viejo(benchmark())):
        return False

    def _correr():
        try:
            actualizar_benchmark(forzar, autor)
        except Exception:
            logging.warning("Marfeel: no se pudo actualizar el benchmark", exc_info=True)

    threading.Thread(target=_correr, name="marfeel-benchmark", daemon=True).start()
    return True


def actualizando() -> bool:
    return _bench_corriendo["si"]


def _miles(n) -> str:
    return f"{int(n):,}".replace(",", ".") if n is not None else "—"


def texto_benchmark(b: dict | None = None, mejores: int = 6) -> str:
    """Resumen para el prompt del Oráculo y para Julito (vacío si no hay foto)."""
    b = b if b is not None else benchmark()
    if not b.get("pv"):
        return ""
    lineas = [f"Benchmark real de Ámbito en Marfeel Compass (últimos {b.get('dias', 30)} días, actualizado {b.get('fecha', '')}): "
              f"{_miles(b.get('usuarios'))} usuarios únicos, {_miles(b.get('pv'))} páginas vistas, "
              f"{b.get('pv_por_usuario') or '—'} páginas por usuario, {_miles(b.get('notas_nuevas'))} notas nuevas."]
    if b.get("et_medio"):
        lineas.append(f"Engagement time medio del sitio: {round(float(b['et_medio']))} s.")
    if b.get("p50"):
        lineas.append(f"Entre las {b.get('editoriales_top')} notas editoriales más leídas del período (sin Home, dólar ni "
                      f"cotizaciones), la mediana es {_miles(b['p50'])} páginas vistas y el 10 % superior pasa las "
                      f"{_miles(b['p90'])}; entrar a ese ranking exige unas {_miles(b.get('minimo_top'))}. "
                      "(Los totales de arriba son de todo el sitio; el ranking es solo de la edición Argentina.)")
    if b.get("mexico_top"):
        lineas.append(f"Aparte, la edición México metió {b['mexico_top']} notas entre las más leídas (mediana "
                      f"{_miles(b.get('mexico_p50'))} pv): no se usan para calibrar piezas de Argentina.")
    if b.get("trafico"):
        lineas.append("De dónde llegan las lecturas: " + ", ".join(f"{k} {v} %" for k, v in b["trafico"].items()) + ".")
    if b.get("mejores"):
        lineas.append("Notas editoriales que mejor rindieron:")
        lineas += [f"- «{n['titulo']}» · {_miles(n['pv'])} pv" + (f" · {round(float(n['et']))} s" if n.get("et") else "")
                   for n in b["mejores"][:mejores]]
    return "\n".join(lineas)


def comparar(m: dict | None) -> str:
    """Compara lo medido en Marfeel con la nota típica de Ámbito del mismo período (Radar o ranking guardados)."""
    mc = sys.modules[__name__]
    try:
        if m and m.get("pv"):
            if m.get("periodo") == "últimas 24 h":
                valores = sorted(f[0] or 0 for u, f in ((mc._radar_guardado() or {}).get("urls") or {}).items()
                                 if u.rsplit("/", 1)[-1].count("-") >= 3 and "/mexico/" not in u and "/contenidos/" not in u)
                base, cual = (valores[len(valores) // 2] if valores else 0), "la nota típica de hoy"
            else:
                base, cual = mc.benchmark().get("p50") or 0, "la mediana del ranking de 30 días"
            if base:
                veces = m["pv"] / base
                return (f"Esta nota lleva {mc._miles(m['pv'])} vistas ({m['periodo']}): "
                        + (f"{veces:.1f}".replace(".", ",") + f" veces {cual}" if veces >= 1 else f"{veces * 100:.0f} % de {cual}")
                        + f" ({mc._miles(base)}).")
        b = mc.benchmark()
        if b.get("p50"):
            return (f"Puntaje estimado, calibrado con lo que rinde en Ámbito: una nota editorial del ranking de "
                    f"30 días tiene una mediana de {mc._miles(b['p50'])} vistas.")
    except Exception:
        logging.info("Marfeel: sin comparación", exc_info=True)
    return ""
