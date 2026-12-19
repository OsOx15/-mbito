"""Filtro 4 · Redes (Metricool): preparado, apagado por defecto.

Cuando se conecte la API de Metricool, este filtro va a medir alcance, retención, guardados y compartidos de las piezas
del mismo tema y formato en las redes de Ámbito. La interfaz ya es la de los demás filtros: el motor lo muestra como
«Próximamente» y no lo suma al puntaje global hasta que tenga datos.
"""
from __future__ import annotations

from .base import resultado

METRICAS = ("Alcance", "Retención", "Guardados", "Compartidos")


def disponible() -> bool:
    """True cuando haya credenciales de Metricool (todavía no se usan)."""
    import os

    return bool(os.getenv("METRICOOL_API_TOKEN", "").strip())


def evaluar(p: dict, datos: dict | None = None) -> dict:
    detalle = [{"indice": m, "valor": "próximamente", "referencia": ""} for m in METRICAS]
    return resultado("metricool", None, "Próximamente: alcance, retención, guardados y compartidos de las redes de "
                     "Ámbito (Metricool).", detalle=detalle, estado="pendiente")
