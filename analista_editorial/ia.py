"""
Analista Editorial: una sola llamada a Gemini que lee la nota completa y devuelve la tesis, tres placas,
un carrusel de cinco slides, el dato duro y el copy para Instagram y X.

Sin interfaz acá: la pantalla está en pagina.py. Todo lo pesado (google-genai, python-docx) se carga bajo demanda.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import momentos_entrevista as me  # liviano: palabras() y frase_en_texto() para chequear las citas

CARPETA_RESULTADOS = me.SALIDAS
MAX_FRASE = 125
MAX_TITULO_SLIDE = 60
MAX_TEXTO_SLIDE = 160
MAX_X = 280
MAX_CARACTERES_NOTA = 150_000  # una nota larguísima igual entra; más que esto casi seguro no es una nota

SIN_VERTICAL = "Sin especificar"
VERTICALES = [SIN_VERTICAL, "Financiero General", "Comercial", "Conecta", "Impulsa", "Enfoques"]
ROLES = ["Portada gancho", "Clave 1", "Clave 2", "Dato / contexto", "Cierre editorial"]

REGISTROS = {
    "Financiero General": "sobrio y económico: dato duro antes que adjetivo",
    "Comercial": "institucional, de marcas: claro y sin estridencias",
    "Conecta": "cercano: la mirada de quien se encuentra con otros",
    "Impulsa": "corporativo-emprendedor: el impulso, la cifra al frente",
    "Enfoques": "de análisis y opinión: la mirada en foco, con matices",
}

_TEXTO = {"type": "string"}
ESQUEMA = {
    "type": "object",
    "properties": {
        "tesis": {"type": "string", "description": "La idea central y el espíritu de la nota en 1 o 2 frases (para la "
                                                    "community manager, no se publica)."},
        "placas": {
            "type": "array", "minItems": 3, "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "volanta": {"type": "string", "description": "Corta, con mayúscula inicial."},
                    "frase": {"type": "string", "description": f"Hasta {MAX_FRASE} caracteres."},
                    "es_cita_textual": {"type": "boolean"},
                    "atribucion": {"type": "string", "description": "Quién lo dijo, si es cita; si no, vacío."},
                },
                "required": ["volanta", "frase", "es_cita_textual", "atribucion"],
            },
        },
        "carrusel": {
            "type": "array", "minItems": 5, "maxItems": 5,
            "items": {
                "type": "object",
                "properties": {
                    "slide": {"type": "integer"},
                    "rol": {"type": "string", "enum": ROLES},
                    "titulo": {"type": "string", "description": f"Hasta {MAX_TITULO_SLIDE} caracteres."},
                    "texto": {"type": "string", "description": f"Hasta {MAX_TEXTO_SLIDE} caracteres."},
                },
                "required": ["slide", "rol", "titulo", "texto"],
            },
        },
        "dato_duro": {
            "type": "object",
            "properties": {"cifra": _TEXTO, "contexto": _TEXTO},
            "required": ["cifra", "contexto"],
        },
        "copy": {
            "type": "object",
            "properties": {"instagram": _TEXTO, "x": {"type": "string", "description": f"Hasta {MAX_X} caracteres."}},
            "required": ["instagram", "x"],
        },
    },
    "required": ["tesis", "placas", "carrusel", "dato_duro", "copy"],
}

SISTEMA = f"""Sos editor/a senior de redes de Ámbito, medio argentino de economía, política y negocios cuyo lema es \
«El valor de la información». Escribís en español rioplatense neutro, con el tono de Ámbito: riguroso, claro, sin solemnidad.

Tu trabajo: leer la nota COMPLETA, captar su tesis y su espíritu real (no resumir el primer párrafo) y preparar el \
material para las redes. Reglas:
- "tesis": la idea central de la nota en 1 o 2 frases. Es para la community manager; no se publica.
- "placas": exactamente 3, distintas entre sí, cada una con una volanta corta (mayúscula inicial) y una frase de \
hasta {MAX_FRASE} caracteres. Las citas textuales deben ser LITERALES de la nota, con "es_cita_textual" en true y \
la atribución. Si no hay una cita fuerte, escribí una frase propia y marcá "es_cita_textual" en false (atribución vacía).
- "carrusel": exactamente 5 slides, con estos roles y en este orden: {", ".join(ROLES)}. Textos breves para \
diseño: título de hasta {MAX_TITULO_SLIDE} caracteres y texto de hasta {MAX_TEXTO_SLIDE}.
- "dato_duro": la cifra protagonista tal cual figura en la nota (con su unidad) y su contexto (qué mide, fuente y \
fecha si la nota los da). Si la nota no tiene cifras, dejá "cifra" vacía y decilo en "contexto".
- "copy": "instagram" (riguroso, sin clickbait) y "x" (hasta {MAX_X} caracteres).
- En todo el material: sin emojis, sin signos de exclamación y sin hashtags genéricos. Nunca inventes datos, cifras, \
nombres ni fechas que no estén en la nota.
- Si te indican una vertical, adaptá el registro: Financiero General, sobrio y económico; Comercial, institucional y \
de marcas; Conecta, cercano; Impulsa, corporativo-emprendedor; Enfoques, de análisis y opinión."""


# ---------------------------------------------------------------- entrada

def leer_archivo(nombre: str, datos: bytes) -> str:
    """El texto de una nota subida como .docx o .txt."""
    sufijo = Path(nombre).suffix.lower()
    if sufijo == ".docx":
        from docx import Document  # solo hace falta si suben un Word

        doc = Document(io.BytesIO(datos))
        partes = [p.text for p in doc.paragraphs]
        for tabla in doc.tables:
            partes += [celda.text for fila in tabla.rows for celda in fila.cells]
        return "\n".join(p for p in partes if p.strip())
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return datos.decode("utf-8", errors="replace")


def id_analisis(nota: str, vertical: str) -> str:
    return hashlib.sha1(f"{vertical}\n{nota}".encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- análisis

def analizar_nota(nota: str, vertical: str = SIN_VERTICAL, memoria: str = "") -> tuple[dict, list[str]]:
    """Una llamada a Gemini. Devuelve (resultado, avisos): los avisos dicen qué se pasó de largo o no es literal."""
    import gemini_ia

    nota = nota.strip()
    if not nota:
        raise ValueError("Pegá la nota o subí un archivo para analizarla.")
    if len(nota) > MAX_CARACTERES_NOTA:
        raise ValueError("La nota es demasiado larga para analizarla de una vez.")
    sistema = SISTEMA + (f"\n\n{memoria.strip()}" if memoria.strip() else "")
    pista = ""
    if vertical in REGISTROS:
        pista = f"Vertical: {vertical} ({REGISTROS[vertical]}).\n\n"
    contenido = f"{pista}<nota>\n{nota}\n</nota>\n\nPreparame el material para redes de esta nota."
    resultado = gemini_ia.pedir_json(sistema, contenido, ESQUEMA, max_tokens=16384, thinking=1024)
    ordenar(resultado)
    return resultado, validar(resultado, nota)


def ordenar(r: dict) -> None:
    """Deja el carrusel numerado de 1 a 5 en orden (por si el modelo salteó o repitió números)."""
    for i, s in enumerate(r.get("carrusel", []), 1):
        s["slide"] = i


def validar(r: dict, nota: str = "") -> list[str]:
    """Avisos (no se corrige nada solo): largos pasados y citas que no están literales en la nota."""
    avisos = []
    texto_palabras = me.palabras(nota) if nota else []
    for i, p in enumerate(r.get("placas", []), 1):
        if len(p["frase"]) > MAX_FRASE:
            avisos.append(f"La placa {i} tiene {len(p['frase'])} caracteres (máximo {MAX_FRASE}).")
        if nota and p.get("es_cita_textual") and not me.frase_en_texto(p["frase"], texto_palabras):
            avisos.append(f"La cita de la placa {i} no aparece textual en la nota: revisala.")
    for s in r.get("carrusel", []):
        if len(s["titulo"]) > MAX_TITULO_SLIDE:
            avisos.append(f"El título de la slide {s['slide']} tiene {len(s['titulo'])} caracteres (máximo {MAX_TITULO_SLIDE}).")
        if len(s["texto"]) > MAX_TEXTO_SLIDE:
            avisos.append(f"El texto de la slide {s['slide']} tiene {len(s['texto'])} caracteres (máximo {MAX_TEXTO_SLIDE}).")
    x = r.get("copy", {}).get("x", "")
    if len(x) > MAX_X:
        avisos.append(f"El copy para X tiene {len(x)} caracteres (máximo {MAX_X}).")
    return avisos


# ---------------------------------------------------------------- textos para copiar / enviar

def texto_placa(p: dict) -> str:
    texto = f"{p['volanta']}\n{p['frase']}"
    if p.get("es_cita_textual") and p.get("atribucion"):
        texto += f"\n— {p['atribucion']}"
    return texto


def guion_carrusel(slides: list[dict]) -> str:
    return "\n\n".join(f"{s['slide']}. {s['rol']}\n{s['titulo']}\n{s['texto']}" for s in slides)


def texto_dato(d: dict) -> str:
    return f"{d['cifra']}\n{d['contexto']}".strip()


# ---------------------------------------------------------------- planilla

def enviar_a_planilla(formato: str, titulo: str, notas: str) -> str:
    """Suma la pieza a la planilla compartida en «Por empezar» y devuelve su id."""
    from planilla import datos

    return datos.agregar_pieza(formato, titulo, notas.strip() + "\n\nOrigen: Analista Editorial")


# ---------------------------------------------------------------- guardado para reabrir

def guardar_resultado(id_: str, vertical: str, resultado: dict) -> None:
    """Deja el resultado en resultados/editorial_<id>.json (por si hace falta reabrirlo)."""
    CARPETA_RESULTADOS.mkdir(exist_ok=True)
    (CARPETA_RESULTADOS / f"editorial_{id_}.json").write_text(
        json.dumps({"vertical": vertical, **resultado}, ensure_ascii=False, indent=2), encoding="utf-8")
