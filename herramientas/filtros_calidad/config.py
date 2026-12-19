"""Qué filtros están prendidos y cuánto pesa cada uno, por modo (pieza nueva o existente).

Se guarda en la tabla plantillas_config (Neon; en local, su archivo JSON) con la clave «filtros_calidad», igual que
las demás configuraciones del Panel Admin. Los pesos son porcentajes: entre los filtros prendidos suman 100.
"""
from __future__ import annotations

import copy

CLAVE = "filtros_calidad"
MODOS = ("nueva", "existente")
NOMBRE_MODO = {"nueva": "Pieza nueva", "existente": "Pieza existente"}
DEFECTO = {
    "activos": {"editorial": True, "marfeel": True, "agenda": True, "metricool": False},
    # nueva (pre-publicación): prevenir y ajustar antes de salir; existente (auditoría): qué replicar y qué mejorar
    "pesos": {"nueva": {"editorial": 45, "agenda": 30, "marfeel": 25, "metricool": 0},
              "existente": {"editorial": 30, "marfeel": 50, "agenda": 20, "metricool": 0}},
}


def leer() -> dict:
    c = copy.deepcopy(DEFECTO)
    try:
        from services import plantillas_config

        g = (plantillas_config.leer(CLAVE) or {}).get("config") or {}
    except Exception:
        g = {}
    for k, v in (g.get("activos") or {}).items():
        if k in c["activos"]:
            c["activos"][k] = bool(v)
    for m in MODOS:
        for k, v in ((g.get("pesos") or {}).get(m) or {}).items():
            if k in c["pesos"][m]:
                try:
                    c["pesos"][m][k] = max(0, min(100, int(v)))
                except (TypeError, ValueError):
                    pass
    c["activos"]["metricool"] = c["activos"]["metricool"] and _metricool_listo()
    return c


def _metricool_listo() -> bool:
    from . import metricool

    return metricool.disponible()


def errores(c: dict) -> list[str]:
    """Problemas que impiden guardar (vacío = válido)."""
    out = []
    activos = [k for k, v in c["activos"].items() if v]
    if not activos:
        return ["Tiene que quedar al menos un filtro prendido."]
    for m in MODOS:
        total = sum(int(c["pesos"][m].get(k, 0)) for k in activos)
        if total != 100:
            out.append(f"{NOMBRE_MODO[m]}: los pesos de los filtros prendidos suman {total} %, tienen que sumar 100 %.")
        for k in activos:
            if int(c["pesos"][m].get(k, 0)) == 0:
                out.append(f"{NOMBRE_MODO[m]}: un filtro prendido no puede pesar 0 % (apagalo si no querés que cuente).")
                break
    return out


def guardar(c: dict, autor: str) -> None:
    from services import plantillas_config

    if e := errores(c):
        raise ValueError(" ".join(e))
    plantillas_config.guardar(CLAVE, {"activos": c["activos"], "pesos": c["pesos"]}, autor)
