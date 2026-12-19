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
                fort.append(f"Rindió {veces:.1f} veces la nota típica de Ámbito: el formato y el tema se pueden replicar.")
            elif veces < .7:
                deb.append(item("real_bajo", "titular", f"Rindió {veces:.1f} veces la nota típica (menos de lo esperado).",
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
                                      + ("" if et_pieza is not None else f" · {len(ets)} notas del tema")})
        if s >= 62:
            fort.append(f"El tema retiene: {round(et_val)} s de lectura contra {round(et_ref)} s del promedio.")
        elif s < 45:
            deb.append(item("et_bajo", "cuerpo", f"El tema retiene poco: {round(et_val)} s contra {round(et_ref)} s del "
                            "promedio de Ámbito.", "Sumá contexto, cifras y una voz experta para sostener la lectura.",
                            round((55 - s) / 2 + 4, 1)))
    else:
        detalle.append({"indice": INDICES["et"], "valor": "sin dato",
                        "referencia": f"{round(et_ref)} s promedio del diario" if et_ref else ""})

    # ---- índices importados (CTR, scroll, retorno) + social
    def indice(k: str, nombre: str, peso: float, grupo: str, accion_baja: str):
        vals = [_num(n.get(k)) for n in similares if _num(n.get(k)) is not None]
        ref = _num(prom.get(k))
        if k == "social":
            ref = ref or _num(crit.get("social_bajo"))
        if vals and ref:
            v = sum(vals) / len(vals)
            s = _relativo(v, ref)
            partes.append((s, peso))
            sufijo = " %" if k in ("scroll", "social", "retorno", "ctr") else ""
            detalle.append({"indice": nombre, "valor": f"{v:.1f}{sufijo}".replace(".", ","),
                            "referencia": f"{ref:.1f}{sufijo} referencia".replace(".", ",") + f" · {len(vals)} notas"})
            if s < 42:
                deb.append(item(f"{k}_bajo", grupo, f"{nombre} del tema por debajo del promedio de Ámbito.",
                                accion_baja, round((52 - s) / 2 + 3, 1)))
            elif s >= 65:
                fort.append(f"{nombre} del tema por encima del promedio de Ámbito.")
        else:
            detalle.append({"indice": nombre, "valor": "sin dato", "referencia": ""})

    indice("ctr", INDICES["ctr"], 1, "cuerpo", "Sumá enlaces a notas relacionadas y un cierre que invite a seguir leyendo.")
    indice("scroll", INDICES["scroll"], 1, "cuerpo", "Subí el dato principal al primer párrafo y cortá el texto con intertítulos.")
    indice("retorno", INDICES["retorno"], 1, "tema", "Convertilo en serie o seguimiento: el tema por sí solo no fideliza.")
    indice("social", INDICES["social"], 1, "formato", "Armale una versión para redes (placa o carrusel): el tema llega poco desde redes y Discover.")
    detalle.sort(key=lambda d: list(INDICES.values()).index(d["indice"]))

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
    elif clave and _notas(datos):
        opo.append(item("tema_nuevo", "tema", "El tema no aparece entre las notas medidas recientemente.",
                        "Puede ser una oportunidad: si es exclusivo o anticipa algo, destacalo en el titular.", 3))

    if not partes:
        return resultado("marfeel", None, "Todavía no hay datos de Marfeel para cruzar con esta pieza: se necesitan "
                         "el benchmark o el Radar del Cerebro, o los índices importados en el Panel Admin.",
                         fort, deb, opo, detalle)
    score = sum(s * w for s, w in partes) / sum(w for _, w in partes)
    con_dato = sum(1 for d in detalle if d["valor"] != "sin dato")
    explic = (f"{con_dato} de 5 índices con dato" + (f" · {len(similares)} notas del mismo tema" if similares else "")
              + (" · incluye el rendimiento real de la pieza" if modo == "existente" and medido.get("pv") else "") + ".")
    return resultado("marfeel", score, explic, fort, deb, opo, detalle)
