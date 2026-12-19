"""Filtro 2 · Rendimiento Marfeel: cómo rinde el tema de la pieza en Ámbito según 5 índices de Marfeel Compass.

Índices: CTR / Recirculación, Scroll Depth %, Engagement Time, Tasa de retorno y Discover / Social Share.
Fuentes, todas ya guardadas (no consulta la API: responde en milisegundos):
- el benchmark de 30 días y la última foto del Radar que guarda el Cerebro (engagement time, redes, mejores notas y
  las que rebotan);
- los índices importados desde un CSV o JSON exportado de Compass (Panel Admin → Control de Filtros & Aprendizaje),
  que son los únicos que traen recirculación, scroll y retorno;
- en una pieza ya publicada, sus métricas reales (Radar, ranking o la consulta puntual del Oráculo).
Un índice sin datos no suma ni resta: figura como «sin dato». Si no hay ningún dato, el filtro queda sin puntaje y el
motor reparte su peso entre los demás.
"""
from __future__ import annotations

import math
import re

from .base import item, normal, raices, resultado

INDICES = {"ctr": "CTR / Recirculación", "scroll": "Scroll Depth %", "et": "Engagement Time",
           "retorno": "Tasa de retorno", "social": "Discover / Social Share"}


def _num(v):
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def _clamp(x: float, lo: float = 8, hi: float = 96) -> float:
    return max(lo, min(hi, x))


def _relativo(valor: float, ref: float) -> float:
    """50 = igual a la referencia; el doble ≈ 85; la mitad ≈ 15."""
    if not ref or valor is None:
        return 50.0
    return _clamp(50 + 35 * math.log2(max(valor, 0.01) / ref))


def _notas(datos: dict) -> list[dict]:
    """Todas las notas con métricas que se conocen, marcadas como buenas o malas."""
    out = []
    bench, ctx = datos.get("bench") or {}, datos.get("ctx") or {}
    for n in bench.get("mejores") or []:
        out.append({**n, "lado": "bien"})
    for n in ctx.get("mejores") or []:
        out.append({**n, "lado": "bien"})
    for n in ctx.get("rebote") or []:
        out.append({**n, "lado": "mal"})
    for n in (datos.get("indices") or {}).get("filas") or []:
        out.append({**n, "lado": ""})
    return out


def _es_nota(url: str) -> bool:
    u = (url or "").split("?")[0].rstrip("/")
    return "ambito.com/" in u and "/mexico" not in u and "/contenidos/" not in u and u.rsplit("/", 1)[-1].count("-") >= 3


def _seccion(url: str) -> str:
    partes = [x for x in re.sub(r"^https?://[^/]+", "", url or "").split("/") if x]
    return normal(partes[0].replace("-", " ")).strip() if len(partes) > 1 else ""


def _medidas(datos: dict) -> list[dict]:
    """Las notas con lecturas reales que ya guardó el Cerebro: Radar (24 h) y benchmark (30 días). De cada una:
    url, título, sección, páginas vistas, usuarios y páginas por usuario (relectura / recirculación)."""
    out, vistas = [], set()
    for ventana, urls in (("24 h", (datos.get("radar") or {}).get("urls")), ("30 días", (datos.get("bench") or {}).get("urls"))):
        for url, f in (urls or {}).items():
            f = list(f or []) + [None] * 4
            if not _es_nota(url) or (url, ventana) in vistas or not _num(f[0]):
                continue
            vistas.add((url, ventana))
            pv, us = _num(f[0]), _num(f[1])
            out.append({"url": url, "titulo": f[3] or "", "seccion": _seccion(url), "pv": pv, "usuarios": us,
                        "et": _num(f[2]), "ppu": pv / us if pv and us else None, "ventana": ventana})
    return out


def por_seccion(filas: list[dict]) -> dict:
    """Promedio de cada índice por sección del reporte de Compass: {seccion: {indice: valor, "n": filas}}."""
    acc: dict = {}
    for f in filas or []:
        sec = normal(f.get("seccion") or "").strip() or _seccion(f.get("url") or "")
        if not sec:
            continue
        a = acc.setdefault(sec, {"n": 0})
        a["n"] += 1
        for k in INDICES:
            v = _num(f.get(k))
            if v is not None:
                a.setdefault("_" + k, []).append(v)
    return {sec: {"n": a["n"], **{k: round(sum(a["_" + k]) / len(a["_" + k]), 2) for k in INDICES if a.get("_" + k)}}
            for sec, a in acc.items()}


def frescura(ind: dict) -> str:
    """«Compass actualizado hace 3 días» (o el aviso de que falta / está viejo)."""
    if not ind.get("filas"):
        return "Compass sin cargar: subí el reporte semanal en el Panel Admin"
    from .motor import antiguedad

    dias, txt = antiguedad(ind.get("fecha", ""))
    if dias is None:
        return "Compass cargado"
    return f"Compass actualizado {txt}" + (" · conviene renovarlo (1 vez por semana)" if dias > 7 else "")


def _n_notas(n: int) -> str:
    return "1 nota" if n == 1 else f"{n} notas"


def _mediana(vals: list[float]) -> float | None:
    vals = sorted(v for v in vals if v is not None)
    return vals[len(vals) // 2] if vals else None


def _similares(p: dict, clave: set, notas: list[dict]) -> tuple[list[dict], str]:
    """Cruce de la pieza con notas medidas: URL exacta, después palabras clave (2 o más en común) y, si no hay,
    la misma sección o tema (el benchmark histórico de esa categoría)."""
    url = (p.get("url") or "").split("?")[0].rstrip("/")
    if url:
        exactas = [n for n in notas if n["url"].split("?")[0].rstrip("/") == url]
        if exactas:
            return exactas, "la misma nota"
    por_palabras = [n for n in notas if len(clave & raices(n.get("titulo") or "")) >= 2]
    if por_palabras:
        return por_palabras, "palabras clave"
    secciones = {x for x in (normal(p.get("tema") or "").strip(), _seccion(p.get("url") or "")) if x}
    if secciones:
        por_seccion = [n for n in notas if n.get("seccion") and any(n["seccion"] in s or s in n["seccion"]
                                                                      for s in secciones)]
        if por_seccion:
            return por_seccion, "sección"
    return [], ""


def evaluar(p: dict, datos: dict) -> dict:
    piezas = " ".join(str(p.get(k) or "") for k in ("titulo", "bajada", "tema")) + " " + str(p.get("texto") or "")[:400]
    clave = raices(piezas)
    tema = normal(p.get("tema") or "").strip()
    crit = datos.get("criterios") or {}
    bench, ctx, ind = datos.get("bench") or {}, datos.get("ctx") or {}, datos.get("indices") or {}
    prom = ind.get("promedios") or {}

    def coincide(n: dict) -> bool:
        if tema and tema in normal(n.get("seccion") or ""):
            return True
        return len(clave & raices(n.get("titulo") or "")) >= 2

    similares = [n for n in _notas(datos) if coincide(n)]
    medidas = _medidas(datos)
    del_tema, via = _similares(p, clave, medidas)
    hay_import = bool(ind.get("filas"))
    partes: list[tuple[float, float]] = []  # (puntaje, peso)
    detalle, fort, deb, opo = [], [], [], []
    modo = p.get("modo") or "nueva"

    # ---- rendimiento real de la pieza publicada
    medido = p.get("medido") or {}
    if modo == "existente" and _num(medido.get("pv")):
        base = datos.get("base_pv") or {}
        ref = base.get("24h") if medido.get("periodo") == "últimas 24 h" else base.get("30d")
        if ref:
            veces = float(medido["pv"]) / ref
            s = _relativo(float(medido["pv"]), ref)
            partes.append((s, 3))
            if veces >= 1.3:
                fort.append(f"Rindió {veces:.1f}".replace(".", ",") + " veces la nota típica de Ámbito: el formato y el tema se pueden replicar.")
            elif veces < .7:
                deb.append(item("real_bajo", "titular", f"Rindió {veces:.1f}".replace(".", ",") + " veces la nota típica (menos de lo esperado).",
                                "Si la republicás, cambiá titular e imagen: el tema puede andar, la presentación no.",
                                round((70 - s) / 2 + 6, 1)))

    # ---- Engagement Time
    et_ref = _num(bench.get("et_medio")) or _num(ctx.get("et_medio")) or _num(prom.get("et")) or _num(crit.get("et_promedio"))
    et_pieza = _num(medido.get("et")) if modo == "existente" else None
    ets = [_num(n.get("et")) for n in similares if _num(n.get("et")) is not None]
    et_val = et_pieza if et_pieza is not None else (sum(ets) / len(ets) if ets else None)
    if et_val is not None and et_ref:
        s = _relativo(et_val, et_ref)
        partes.append((s, 2))
        detalle.append({"indice": INDICES["et"], "valor": f"{round(et_val)} s",
                        "referencia": f"{round(et_ref)} s promedio del diario"
                                      + ("" if et_pieza is not None else f" · {_n_notas(len(ets))} del tema")})
        if s >= 62:
            fort.append(f"El tema retiene: {round(et_val)} s de lectura contra {round(et_ref)} s del promedio.")
        elif s < 45:
            deb.append(item("et_bajo", "cuerpo", f"El tema retiene poco: {round(et_val)} s contra {round(et_ref)} s del "
                            "promedio de Ámbito.", "Sumá contexto, cifras y una voz experta para sostener la lectura.",
                            round((55 - s) / 2 + 4, 1)))
    else:
        et_ref = et_ref or 25.0
        real = _num(bench.get("et_medio")) or _num(prom.get("et"))
        if not datos.get("et_id") and not any(n.get("et") for n in medidas) and not hay_import:
            motivo = "falta cargar el id de la métrica en el Panel Admin"
        else:
            motivo = "no hay notas del tema con tiempo de lectura"
        detalle.append({"indice": INDICES["et"], "valor": f"ref. {round(et_ref)} s", "ref": True,
                        "referencia": ("promedio del diario" if real else "criterio del Cerebro")
                                      + f" · valor de referencia general, no suma ni resta ({motivo})"})

    # ---- índices importados (CTR, scroll, retorno) + social
    def indice(k: str, nombre: str, peso: float, grupo: str, accion_baja: str):
        vals = [_num(n.get(k)) for n in similares if _num(n.get(k)) is not None]
        ref = _num(prom.get(k))
        if k == "social":
            ref = ref or _num(crit.get("social_bajo"))
        origen_vals = _n_notas(len(vals))
        if not vals and ref and hay_import:
            # el tema no está en el reporte: promedio de su sección (benchmark histórico de la categoría)
            tabla = ind.get("por_seccion") or por_seccion(ind.get("filas") or [])
            secs = [x for x in (tema, _seccion(p.get("url") or "")) if x]
            fila = next((v for sec, v in tabla.items() for x in secs if (sec in x or x in sec) and v.get(k) is not None), None)
            if fila:
                vals = [fila[k]]
                origen_vals = f"promedio de la sección ({fila['n']} notas)"
        if vals and ref:
            v = sum(vals) / len(vals)
            s = _relativo(v, ref)
            partes.append((s, peso))
            sufijo = " %" if k in ("scroll", "social", "retorno", "ctr") else ""
            detalle.append({"indice": nombre, "valor": f"{v:.1f}{sufijo}".replace(".", ","),
                            "referencia": f"{ref:.1f}{sufijo} promedio del diario".replace(".", ",") + f" · {origen_vals}"})
            if s < 42:
                deb.append(item(f"{k}_bajo", grupo, f"{nombre} del tema por debajo del promedio de Ámbito.",
                                accion_baja, round((52 - s) / 2 + 3, 1)))
            elif s >= 65:
                fort.append(f"{nombre} del tema por encima del promedio de Ámbito.")
        elif k == "ctr" and del_tema and medidas:
            # sin import: la recirculación se aproxima con páginas por usuario (relectura y clics a otras notas)
            v = _mediana([n["ppu"] for n in del_tema])
            r = _mediana([n["ppu"] for n in medidas])
            if v and r:
                s = _relativo(v, r)
                partes.append((s, peso))
                detalle.append({"indice": nombre, "valor": f"{v:.2f}".replace(".", ",") + " pág./usuario",
                                "referencia": f"{r:.2f}".replace(".", ",") + " mediana del diario"
                                              + f" · aprox. con {_n_notas(len(del_tema))} ({via})"})
                if s < 42:
                    deb.append(item("ctr_bajo", grupo, "Las notas del tema casi no generan lecturas extra por usuario.",
                                    accion_baja, round((52 - s) / 2 + 3, 1)))
                elif s >= 60:
                    fort.append("Las notas del tema generan más lecturas por usuario que la nota típica: invitan a seguir leyendo.")
        else:
            if k == "ctr" and medidas and not del_tema:
                motivo = "Tema nuevo: no hay notas medidas del tema"
                r = _mediana([n["ppu"] for n in medidas])
                ref = ref if hay_import else None
                if r:
                    motivo += f" · el diario promedia {r:.2f}".replace(".", ",") + " pág./usuario"
            elif not hay_import and k != "social":
                motivo = "Falta subir el reporte semanal de Compass (Panel Admin → Control de Filtros)"
            elif k == "social":
                motivo = "Marfeel no informa redes por nota"
            else:
                motivo = "Tema nuevo: no hay notas medidas del tema"
            traf = bench.get("trafico") or {}
            if k == "social":
                # Marfeel no lo da por nota: siempre la referencia global del diario
                if traf:
                    v_txt = "ref. diario"
                    r_txt = (f"{traf.get('search', 0):.1f} % Discover/buscadores · {traf.get('social', 0):.1f} % redes"
                             .replace(".", ",") + " · valor de referencia general (Marfeel no lo informa por nota)")
                else:
                    v_txt = f"ref. {ref:.0f} %" if ref else "ref. diario"
                    r_txt = "umbral de redes del Cerebro · valor de referencia general (Marfeel no lo informa por nota)"
                detalle.append({"indice": nombre, "valor": v_txt, "ref": True, "referencia": r_txt})
                return
            if ref and hay_import:
                sufijo = " %" if k != "et" else " s"
                detalle.append({"indice": nombre, "valor": "ref. " + f"{ref:.1f}{sufijo}".replace(".", ","), "ref": True,
                                "referencia": "promedio del diario en Compass · el tema y su sección no figuran en el "
                                              "reporte, así que no suma ni resta"})
                return
            detalle.append({"indice": nombre, "valor": "sin dato", "referencia": motivo})

    indice("ctr", INDICES["ctr"], 1, "cuerpo", "Sumá enlaces a notas relacionadas y un cierre que invite a seguir leyendo.")
    indice("scroll", INDICES["scroll"], 1, "cuerpo", "Subí el dato principal al primer párrafo y cortá el texto con intertítulos.")
    indice("retorno", INDICES["retorno"], 1, "tema", "Convertilo en serie o seguimiento: el tema por sí solo no fideliza.")
    indice("social", INDICES["social"], 1, "formato", "Armale una versión para redes (placa o carrusel): el tema llega poco desde redes y Discover.")
    detalle.sort(key=lambda d: list(INDICES.values()).index(d["indice"]))
    if del_tema and modo != "existente":
        v24 = [n["pv"] for n in del_tema if n["ventana"] == "24 h"]
        base = datos.get("base_pv") or {}
        if v24 and base.get("24h"):
            v, ref, ventana = _mediana(v24), base["24h"], "24 h"
        else:
            v, ref, ventana = _mediana([n["pv"] for n in del_tema]), base.get("30d"), "30 días"
        if v and ref:
            s = _relativo(v, ref)
            partes.append((s, 2))
            detalle.append({"indice": "Lecturas de notas del tema", "valor": f"{round(v):,} pv".replace(",", "."),
                            "referencia": f"{round(ref):,} nota típica del diario ({ventana})".replace(",", ".")
                                          + f" · {_n_notas(len(del_tema))} por {via}"})
            if s >= 62:
                ej = max(del_tema, key=lambda n: n["pv"] or 0)
                fort.append(f"El tema se lee {v / ref:.1f} veces más que la nota típica (ej.: «{ej['titulo'][:70]}»).".replace(".", ",", 1))
            elif s < 40:
                deb.append(item("tema_poco_leido", "tema", f"Las notas del tema se leen menos que la nota típica ({round(v):,} pv).".replace(",", "."),
                                "Buscale un ángulo de servicio o de impacto en el bolsillo: así como está, el tema convoca poco.",
                                round((50 - s) / 2 + 3, 1)))

    # ---- historial del tema: notas que rindieron bien o rebotaron
    buenas = [n for n in similares if n.get("lado") == "bien"]
    malas = [n for n in similares if n.get("lado") == "mal"]
    if buenas or malas:
        s = _clamp(55 + 12 * len(buenas) - 16 * len(malas), 12, 92)
        partes.append((s, 2))
        if buenas:
            fort.append(f"Hay {len(buenas)} nota(s) del mismo tema entre las que mejor rinden (ej.: «{buenas[0]['titulo'][:70]}»).")
        if malas:
            deb.append(item("tema_rebota", "tema", f"{len(malas)} nota(s) del mismo tema rebotaron hace poco.",
                            "Buscale un ángulo distinto (servicio, impacto en el bolsillo o un dato nuevo) para no "
                            "repetir lo que ya no funcionó.", round(8 + 4 * len(malas), 1)))
    elif clave and (_notas(datos) or medidas) and not del_tema:
        opo.append(item("tema_nuevo", "tema", "El tema no aparece entre las notas medidas recientemente.",
                        "Puede ser una oportunidad: si es exclusivo o anticipa algo, destacalo en el titular.", 3))

    if not partes:
        if medidas:
            explic = (f"Tema nuevo: no aparece entre las {len(medidas)} notas medidas por Marfeel (ni por palabras clave "
                      "ni por sección), así que no hay rendimiento previo para comparar.")
        else:
            explic = ("Todavía no hay datos de Marfeel guardados: hace falta que el Cerebro traiga el Radar o el benchmark, "
                      "o importar los índices en el Panel Admin.")
        return resultado("marfeel", None, explic + f" {frescura(ind)}.", fort, deb, opo, detalle)
    score = sum(s * w for s, w in partes) / sum(w for _, w in partes)
    con_dato = sum(1 for d in detalle if d["valor"] != "sin dato" and not d.get("ref") and d["indice"] in INDICES.values())
    explic = (f"{con_dato} de 5 índices con dato propio del tema" + (f" · {_n_notas(len(similares))} del mismo tema" if similares else "")
              + (f" · cruce con {_n_notas(len(del_tema))} medidas por {via}" if del_tema else "")
              + (" · incluye el rendimiento real de la pieza" if modo == "existente" and medido.get("pv") else "")
              + f" · {frescura(ind)}.")
    return resultado("marfeel", score, explic, fort, deb, opo, detalle)
