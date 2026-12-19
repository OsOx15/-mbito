"""Piezas comunes de los filtros: la forma del resultado y el manejo de texto (palabras clave, cifras, emojis).

Cada filtro devuelve el mismo dict:
    {"filtro", "nombre", "score" (0-100 o None si no tiene datos), "estado" ("activo" | "pendiente"),
     "explicacion_corta", "fortalezas" [str], "debilidades" [item], "oportunidades" [item],
     "detalle" [{"indice", "valor", "referencia"}], "reglas_restan" [clave]}
Un item de debilidad u oportunidad es {"clave", "grupo", "texto", "accion", "impacto"}: `impacto` son los puntos que
el filtro sumaría si se aplica la acción, y `grupo` agrupa acciones parecidas de filtros distintos (titular, bajada,
cuerpo, imagen, momento, tema, formato) para que el integrador no repita la misma sugerencia dos veces.
"""
from __future__ import annotations

import re
import unicodedata

NOMBRES = {"editorial": "Editorial", "marfeel": "Rendimiento Marfeel", "agenda": "Agenda y oportunidad",
           "metricool": "Redes (Metricool)"}
ORDEN = ("editorial", "marfeel", "agenda", "metricool")

PALABRAS_VACIAS = set("""
a al algo algun alguna algunas alguno algunos ante antes aqui asi aun bajo bien cada como con contra cual cuales
cuando de del desde donde dos el ella ellas ellos en entre era eran es esa esas ese eso esos esta estaba estan estar
este esto estos fue fueron ha habia han hasta hay la las le les lo los mas me mientras muy nada ni no nos nuestra
nuestro o otra otras otro otros para pero poco por porque que quien se sea segun ser si sin sobre su sus tambien
tan tanto te tiene tienen todo todos tras tu un una uno unos ya yo hace hacer puede pueden sera seran cual
ademas nuevo nueva nuevos nuevas dia dias ano anos hoy semana mes mientras despues ahora vez veces mismo misma
claves clave cuanto cuanta cuantos cuantas cosas cosa saber todo ver mira
""".split())


def resultado(filtro: str, score: int | None, explicacion: str, fortalezas=None, debilidades=None,
              oportunidades=None, detalle=None, estado: str = "activo") -> dict:
    deb = list(debilidades or [])
    return {"filtro": filtro, "nombre": NOMBRES.get(filtro, filtro),
            "score": None if score is None else max(0, min(100, int(round(score)))), "estado": estado,
            "explicacion_corta": explicacion, "fortalezas": list(fortalezas or []), "debilidades": deb,
            "oportunidades": list(oportunidades or []), "detalle": list(detalle or []),
            "reglas_restan": [d["clave"] for d in deb if d.get("clave")]}


def item(clave: str, grupo: str, texto: str, accion: str, impacto: float) -> dict:
    return {"clave": clave, "grupo": grupo, "texto": texto, "accion": accion, "impacto": round(float(impacto), 1)}


def sin_tildes(t: str) -> str:
    t = unicodedata.normalize("NFKD", t or "")
    return "".join(c for c in t if not unicodedata.combining(c))


def normal(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", sin_tildes((t or "").lower()))


def raices(t: str) -> set[str]:
    """Palabras significativas reducidas a su raíz (primeras 6 letras) para cruzar temas sin depender de plurales ni
    conjugaciones: «inflación» e «inflacionaria» cruzan; «el», «para» o «claves» no."""
    return {p[:6] for p in normal(t).split() if len(p) > 3 and p not in PALABRAS_VACIAS and not p.isdigit()}


def cruce(a: set[str], b: set[str]) -> set[str]:
    return a & b


CIFRA = re.compile(r"\d|\b(un|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|cien|mil|millon|millones)\b",
                   re.IGNORECASE)
EMOJI = re.compile("[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F000-\U0001F2FF\U00002B00-\U00002BFF]")


def tiene_cifra(t: str) -> bool:
    return bool(re.search(r"\d", t or "")) or bool(CIFRA.search(sin_tildes(t or "").lower()))


def palabras(t: str) -> int:
    return len((t or "").split())
