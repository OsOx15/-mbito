"""Modo contingencia: respuestas armadas con reglas locales, sin IA, para cuando ningún motor responde (cupo agotado,
Google caído o sin GEMINI_API_KEY). Nunca inventa: solo reordena y recorta lo que trae el texto, y mide lo medible.

- analista_editorial(nota): placas, carrusel de 5, dato duro y copys con frases de la propia nota.
- armado(plantilla, texto, cantidad): reparte el texto en placas para General redes o Jueves de CEOs.
- oraculo(...): puntajes 0-100 por reglas (largo del titular, cifras, densidad, temas de Ámbito, contraste e imagen),
  con fortalezas y debilidades.
Todo lo que sale de acá lleva la marca «respaldo» para que la pantalla avise que es una versión de contingencia.
"""
from __future__ import annotations

import io
import re

AVISO = "Modo respaldo activo: la IA no respondió y esto se armó con reglas locales a partir de tu texto. Revisalo."

_CIFRA = re.compile(r"(US\$|u\$s|\$|€)\s?[\d.,]+(\s?(millones|mil millones|billones|M|bn))?|\d[\d.,]*\s?(%|por ciento|puntos|"
                    r"millones|mil millones|billones|toneladas|años|días)", re.I)
_TEMAS = ("dólar", "dolar", "inflación", "inflacion", "bcra", "banco central", "reservas", "tasa", "plazo fijo", "riesgo país",
          "bonos", "acciones", "merval", "fmi", "deuda", "salario", "jubilacion", "jubilación", "impuesto", "milei", "caputo",
          "congreso", "elecciones", "exportaciones", "importaciones", "petróleo", "vaca muerta", "cosecha", "empresas",
          "inversión", "inversion", "mercado", "precios", "tarifas", "economía", "economia", "gobierno")


def frases(texto: str) -> list[str]:
    """Oraciones limpias de la nota, en orden."""
    texto = re.sub(r"\s+", " ", (texto or "").replace("\r", " ")).strip()
    partes = re.split(r"(?<=[.!?…])\s+(?=[«\"“A-ZÁÉÍÓÚÑ¿¡0-9])", texto)
    vistas, out = set(), []
    for p in partes:
        p = p.strip(" -–—•")
        clave = p.lower()[:80]
        if len(p) >= 25 and clave not in vistas:
            vistas.add(clave)
            out.append(p)
    return out


def _corto(t: str, n: int) -> str:
    t = t.strip()
    if len(t) <= n:
        return t
    corte = t[:n - 1].rsplit(" ", 1)[0].rstrip(",;:")
    return corte + "…"


def _cifra(t: str) -> str:
    m = _CIFRA.search(t or "")
    return m.group(0).strip() if m else ""


def _clave(frase: str) -> str:
    """Palabra clave literal: la cifra, si hay; si no, el tema de Ámbito que aparezca; si no, nada."""
    c = _cifra(frase)
    if c and c in frase:
        return c
    baja = frase.lower()
    for tema in _TEMAS:
        i = baja.find(tema)
        if i >= 0:
            return frase[i:i + len(tema)]
    return ""


def _ranking(fr: list[str]) -> list[str]:
    """Las frases con cifras y temas fuertes primero (sin perder el orden de la nota entre iguales)."""
    def peso(t: str) -> int:
        return 2 * bool(_cifra(t)) + sum(1 for x in _TEMAS if x in t.lower()) + (1 if "«" in t or "\"" in t else 0)
    return sorted(fr, key=lambda t: -peso(t))


# ---------------------------------------------------------------- Analista Editorial

def analista_editorial(nota: str) -> dict:
    from analista_editorial.ia import MAX_FRASE, MAX_TEXTO_SLIDE, MAX_TITULO_SLIDE, ROLES

    fr = frases(nota) or [_corto(nota, MAX_FRASE)]
    top = _ranking(fr)
    while len(top) < 5:
        top.append(top[-1])
    placas = []
    for i, f in enumerate(top[:3]):
        frase = _corto(f, MAX_FRASE)
        clave = _clave(frase)
        placas.append({"volanta": ["Lo central", "El dato", "Contexto"][i], "frase": frase,
                       "palabra_clave": clave, "es_cita_textual": False, "atribucion": ""})
    orden = [fr[0]] + [f for f in top if f != fr[0]][:3] + [fr[-1]]
    while len(orden) < 5:
        orden.append(orden[-1])
    carrusel = []
    for i, (rol, f) in enumerate(zip(ROLES, orden[:5]), 1):
        titulo = _corto(f, MAX_TITULO_SLIDE)
        carrusel.append({"slide": i, "rol": rol, "titulo": titulo,
                         "palabra_clave": _clave(titulo) if i == 1 else "", "texto": _corto(f, MAX_TEXTO_SLIDE)})
    con_cifra = next((f for f in fr if _cifra(f)), "")
    return {
        "tesis": _corto(fr[0], 240),
        "placas": placas,
        "carrusel": carrusel,
        "dato_duro": {"cifra": _cifra(con_cifra),
                      "contexto": _corto(con_cifra, 220) if con_cifra else "La nota no trae una cifra destacada."},
        "copy": {"instagram": _corto(" ".join(fr[:2]), 600), "x": _corto(fr[0], 270)},
        "respaldo": True,
    }


# ---------------------------------------------------------------- Contenidos: repartir el texto en placas

def armado(plantilla: str, texto: str, cantidad: int | None = None) -> dict:
    fr = frases(texto) or [texto.strip()]
    jueves = "jueves" in (plantilla or "").lower()
    n = max(2, min(cantidad or 5, 10))
    if jueves:
        cuerpo = fr[1:n - 1] or fr[:1]
        placas = [{"tipo": "portada", "cita": _corto(fr[0], 180), "texto": ""}]
        placas += [{"tipo": "cita" if ("«" in f or "\"" in f) else "contexto", "cita": _corto(f, 180), "texto": ""}
                   for f in cuerpo[:n - 2]]
        placas.append({"tipo": "cierre", "cita": "", "texto": _corto(fr[-1], 200)})
        return {"respuesta": AVISO, "ficha": {"nombre": "", "cargo": "", "empresa": ""}, "placas": placas[:n],
                "respaldo": True}
    titular = _corto(fr[0], 110)
    clave = _clave(titular)
    if clave:
        titular = titular.replace(clave, f"//{clave}//", 1)
    medio = _ranking(fr[1:])[:max(0, n - 2)]
    return {"respuesta": AVISO, "titular": titular, "bajada": _corto(fr[1], 200) if len(fr) > 1 else "",
            "paginas": [{"a": _corto(f.split(",")[0], 60), "c": _corto(f, 220)} for f in medio],
            "cierre": {"t": "En síntesis", "b": _corto(fr[-1], 200)}, "respaldo": True}


# ---------------------------------------------------------------- Oráculo

def medir_imagen(datos: bytes) -> dict:
    """Ancho, alto y contraste (desvío de luminancia 0-128) de una imagen ya achicada."""
    from PIL import Image, ImageStat

    with Image.open(io.BytesIO(datos)) as im:
        gris = im.convert("L")
        return {"ancho": im.width, "alto": im.height, "contraste": ImageStat.Stat(gris).stddev[0]}


def oraculo(medidas: list[dict], canal: str, titulo: str = "", bajada: str = "", texto: str = "",
            exitosos: list[str] | None = None) -> dict:
    """Puntajes por reglas. `medidas` sale de medir_imagen; `exitosos`, títulos que superaron el promedio."""
    from services import oraculo as orc

    fort, deb = [], []
    tit = (titulo or "").strip()
    cuerpo = " ".join(x for x in (bajada, texto) if x).strip()
    palabras = len(cuerpo.split())
    # gancho: cifra y largo del titular (o, sin texto, contraste de la primera imagen)
    gancho = 50
    if tit:
        if _cifra(tit):
            gancho += 18
            fort.append(("El titular trae una cifra concreta", "Las cifras en el titular frenan el scroll y son el "
                                                             "patrón de las notas que más retienen en Ámbito."))
        else:
            deb.append(("El titular no tiene una cifra ni un dato duro", "Puede pasar desapercibido en el feed.",
                        "Sumá la cifra central al titular (monto, porcentaje o variación)."))
        largo = len(tit)
        if 45 <= largo <= 95:
            gancho += 10
        elif largo > 110:
            gancho -= 12
            deb.append(("Titular largo", f"Con {largo} caracteres se corta en celular y pierde fuerza.",
                        "Llevalo a menos de 95 caracteres, con la consecuencia al principio."))
    # retención: profundidad del texto y densidad por imagen
    retencion = 50
    if palabras:
        if palabras >= 350:
            retencion += 18
            fort.append(("Texto con profundidad suficiente", "Una nota de este largo puede sostener más de 40 s de "
                                                            "lectura, el umbral de buen rendimiento en Compass."))
        elif palabras < 150:
            retencion -= 15
            deb.append(("Texto muy corto", "Difícil superar los 40 s de lectura: riesgo de rebote rápido.",
                        "Sumá contexto, una explicación paso a paso o una tabla comparativa."))
    if medidas:
        bajo = [i + 1 for i, m in enumerate(medidas) if m["contraste"] < 38]
        if bajo:
            retencion -= 8
            gancho -= 6 if 1 in bajo else 0
            deb.append((f"Poco contraste en {'el slide' if len(bajo) == 1 else 'los slides'} {', '.join(map(str, bajo))}",
                        "Con poco contraste el texto se lee mal en celular.",
                        "Subí el contraste entre texto y fondo o usá el bloque oscuro del sistema de Ámbito."))
        else:
            fort.append(("Buen contraste visual", "Las placas se leen bien en celular, condición para que el "
                                                  "slide 1 retenga."))
        if len(medidas) >= 3:
            retencion += 6
        prop = medidas[0]["alto"] / max(medidas[0]["ancho"], 1)
        if "Reels" in canal and prop < 1.6:
            deb.append(("Formato no vertical para Reels / TikTok", "Se ve chico y con bordes en pantalla completa.",
                        "Usá 1080 × 1920 (9:16)."))
    # social: cifras, listas, utilidad
    social = 45 + (12 if _cifra(tit + " " + cuerpo) else 0) + (10 if re.search(r"\b(cómo|cuánto|qué conviene|claves|"
                                                                                   r"paso a paso|comparamos|guía)\b", (tit + " " + cuerpo).lower()) else 0)
    social += 8 if len(medidas) >= 3 else 0
    # afinidad: temas de Ámbito y parecido con lo que rindió bien
    base = (tit + " " + cuerpo).lower()
    temas = [t for t in _TEMAS if t in base]
    afinidad = 45 + min(30, 8 * len(temas))
    if temas:
        fort.append((f"Tema núcleo de Ámbito ({', '.join(temas[:3])})", "Coincide con las secciones que más "
                                                                         "lectura sostienen en el diario."))
    if exitosos:
        comunes = {w for e in exitosos for w in re.findall(r"\w{5,}", e.lower())} & set(re.findall(r"\w{5,}", base))
        if comunes:
            afinidad += 8
    pts = {"gancho": gancho, "retencion": retencion, "social": social, "afinidad": afinidad}
    pts = {k: max(5, min(95, int(v))) for k, v in pts.items()}
    glob = orc.puntaje_global(pts, canal)
    if not fort:
        fort.append(("Pieza en tema de agenda", "Tiene material para trabajar; la IA no pudo afinar más el análisis."))
    if not deb:
        deb.append(("Análisis limitado", "Sin la IA no se evaluaron el tono ni la jerarquía visual.",
                    "Volvé a analizar en unos minutos para el diagnóstico completo."))
    return {
        "resumen": "Evaluación de contingencia por reglas locales (la IA no respondió): mide titular, cifras, largo, "
                   "contraste y temas de Ámbito. Volvé a analizar en unos minutos para el diagnóstico completo.",
        "tema": ", ".join(temas[:2]) or "",
        "puntajes": pts, "global": glob, "veredicto": orc.semaforo(glob),
        "fortalezas": [{"punto": p, "por_que": q} for p, q in fort[:4]],
        "debilidades": [{"punto": p, "riesgo": r, "ajuste": a} for p, r, a in deb[:4]],
        "diagnostico": [], "recomendaciones": [a for _, _, a in deb[:4]], "propuestas": [],
        "rasgos": f"respaldo local · {len(medidas)} imágenes · {palabras} palabras · cifra en titular: "
                  f"{'sí' if _cifra(tit) else 'no'}",
        "respaldo": True,
    }
