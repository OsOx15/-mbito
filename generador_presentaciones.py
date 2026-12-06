"""
Motor del generador de presentaciones (pestaña Comercial · Propuestas).

Lee el brief (texto o .docx) y le pide a Gemini Flash (GEMINI_API_KEY) la estructura de la presentación en JSON:
el modelo decide cuántas diapositivas hacen falta y qué layout lleva cada una. El diseño (colores, tipografías,
logos) no lo decide el modelo: lo aplica comercial/diapositivas.py con la estética elegida.

Todo se carga recién al usarlo (requests, python-docx), así no frena el arranque de servidor.py.
"""
from __future__ import annotations

import io
import json
import os
import uuid

# gemini-2.5-flash es el pedido; si la clave ya no lo tiene habilitado (Google lo cierra para cuentas nuevas),
# se usa el Flash vigente. GEMINI_MODELO permite fijar otro sin tocar el código.
MODELOS = ("gemini-2.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest")  # Lite: si se agota la cuota diaria
URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"

LAYOUTS = ("portada", "contenido_bullets", "dos_columnas", "dato_destacado", "cita", "cierre")
NOMBRES_LAYOUT = {
    "portada": "Portada",
    "contenido_bullets": "Contenido con puntos",
    "dos_columnas": "Dos columnas",
    "dato_destacado": "Dato destacado",
    "cita": "Cita",
    "cierre": "Cierre",
}
DENSIDADES = {
    "Ejecutivo / Conciso": "Ejecutiva: la menor cantidad de diapositivas que cuente todo lo esencial. "
                           "Máximo 3 puntos por diapositiva, frases muy cortas. Agrupá ideas afines.",
    "Estándar": "Estándar: una diapositiva por idea importante. Hasta 4 puntos por diapositiva.",
    "Detallado": "Detallada: desarrollá cada tema con más diapositivas y más detalle, sin perder claridad. "
                 "Hasta 5 puntos por diapositiva y textos algo más completos.",
}
MAX_DIAPOSITIVAS = 30

ESQUEMA = {
    "type": "OBJECT",
    "properties": {
        "titulo_presentacion": {"type": "STRING"},
        "diapositivas": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "layout": {"type": "STRING", "enum": list(LAYOUTS)},
                    "volanta": {"type": "STRING"},
                    "titulo": {"type": "STRING"},
                    "texto": {"type": "STRING"},
                    "puntos": {"type": "ARRAY", "items": {"type": "STRING"}},
                    "col1_titulo": {"type": "STRING"},
                    "col1_texto": {"type": "STRING"},
                    "col2_titulo": {"type": "STRING"},
                    "col2_texto": {"type": "STRING"},
                    "cifra": {"type": "STRING"},
                    "cita": {"type": "STRING"},
                    "autor": {"type": "STRING"},
                },
                "required": ["layout", "titulo"],
                "propertyOrdering": ["layout", "volanta", "titulo", "texto", "puntos", "col1_titulo", "col1_texto",
                                     "col2_titulo", "col2_texto", "cifra", "cita", "autor"],
            },
        },
    },
    "required": ["titulo_presentacion", "diapositivas"],
}

INSTRUCCIONES = """Sos el editor de presentaciones de Ámbito Financiero (diario argentino de economía y negocios).
Con el brief que te pasan armás la estructura de una presentación 16:9. Solo el contenido: el diseño lo pone la app.

Cantidad de diapositivas: decidila vos según la extensión y la densidad del brief. No hay número fijo.
Un brief corto puede dar 4 o 5 diapositivas; uno largo, 15 o más (máximo {maximo}).
Densidad pedida: {densidad}

Layouts disponibles (elegí el mejor para cada diapositiva):
- portada: la primera, siempre. titulo = título de la presentación; texto = bajada breve; volanta = tipo de documento o cliente.
- contenido_bullets: un tema con puntos. titulo + puntos (frases cortas). texto opcional como introducción de una línea.
- dos_columnas: comparar o separar dos cosas (antes/después, problema/solución, dos productos). col1_titulo, col1_texto, col2_titulo, col2_texto.
- dato_destacado: una cifra que importa. cifra = el número tal como aparece en el brief (ej. "2,4 M", "35 %"); texto = qué significa (obligatorio, una frase).
- cita: una frase textual de alguien que figura en el brief. cita + autor (nombre y cargo).
- cierre: la última, siempre. titulo breve (ej. "Gracias" o la idea final); texto = contacto o próximo paso si está en el brief.

Reglas:
- Usá solo información del brief. No inventes cifras, nombres, citas, fechas ni datos de contacto. Si no hay una cifra real, no uses dato_destacado; si no hay una frase textual, no uses cita.
- Español de Argentina, registro profesional y claro. Sin emojis. Sin signos de exclamación de más.
- Títulos de hasta 9 palabras, con mayúscula solo al principio y en nombres propios (nada de "Title Case" en inglés). Volantas de 1 a 4 palabras en mayúsculas.
- Puntos de hasta 18 palabras cada uno, sin punto final.
- No menciones inteligencia artificial ni quién armó la presentación.
- Completá solo los campos que usa cada layout; dejá vacíos los demás."""


class ErrorGenerador(RuntimeError):
    """Error con un mensaje para mostrarle a la persona tal cual."""


def texto_de_docx(datos: bytes) -> str:
    """Texto de un .docx: párrafos y tablas, en orden."""
    from docx import Document

    doc = Document(io.BytesIO(datos))
    partes: list[str] = []
    cuerpo = doc.element.body
    for hijo in cuerpo.iterchildren():
        etiqueta = hijo.tag.rsplit("}", 1)[-1]
        if etiqueta == "p":
            texto = "".join(t.text or "" for t in hijo.iter() if t.tag.endswith("}t")).strip()
            if texto:
                partes.append(texto)
        elif etiqueta == "tbl":
            for fila in hijo.iter():
                if fila.tag.endswith("}tr"):
                    celdas = []
                    for celda in fila.iterchildren():
                        if celda.tag.endswith("}tc"):
                            celdas.append(" ".join((t.text or "") for t in celda.iter() if t.tag.endswith("}t")).strip())
                    if any(celdas):
                        partes.append(" | ".join(celdas))
    return "\n".join(partes)


def nueva_diapositiva(layout: str = "contenido_bullets", **campos) -> dict:
    d = {"id": uuid.uuid4().hex[:10], "layout": layout if layout in LAYOUTS else "contenido_bullets",
         "volanta": "", "titulo": "", "texto": "", "puntos": [], "col1_titulo": "", "col1_texto": "",
         "col2_titulo": "", "col2_texto": "", "cifra": "", "cita": "", "autor": "", "imagen": None}
    for k, v in campos.items():
        if k in d and k not in ("id", "imagen"):
            d[k] = v
    return d


def normalizar(datos: dict) -> list[dict]:
    """Pasa la respuesta del modelo a la lista de diapositivas de la app: portada primero y cierre al final."""
    diapositivas = []
    for crudo in (datos.get("diapositivas") or [])[:MAX_DIAPOSITIVAS]:
        if not isinstance(crudo, dict):
            continue
        campos = {k: (str(v).strip() if isinstance(v, str) else v) for k, v in crudo.items()}
        campos["puntos"] = [str(p).strip().rstrip(".") for p in (crudo.get("puntos") or []) if str(p).strip()]
        layout = campos.pop("layout", "")
        diapositivas.append(nueva_diapositiva(layout if isinstance(layout, str) else "", **campos))
    titulo = str(datos.get("titulo_presentacion") or "").strip()
    if not diapositivas or diapositivas[0]["layout"] != "portada":
        diapositivas.insert(0, nueva_diapositiva("portada", titulo=titulo or "Propuesta"))
    if len(diapositivas) < 2 or diapositivas[-1]["layout"] != "cierre":
        diapositivas.append(nueva_diapositiva("cierre", titulo="Gracias"))
    return diapositivas


def generar(brief: str, densidad: str = "Estándar", estetica: str = "") -> list[dict]:
    """Le pide la estructura a Gemini y devuelve la lista de diapositivas."""
    import requests  # recién acá: no pesa en el arranque

    clave = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
    if not clave:
        raise ErrorGenerador("Falta configurar GEMINI_API_KEY. Sin ella no se puede generar la propuesta "
                             "(igual podés armarla a mano con «Empezar en blanco»).")
    brief = (brief or "").strip()
    if len(brief) < 20:
        raise ErrorGenerador("El brief es muy corto: contá de qué se trata la propuesta (o subí el .docx).")
    sistema = INSTRUCCIONES.format(maximo=MAX_DIAPOSITIVAS, densidad=DENSIDADES.get(densidad, DENSIDADES["Estándar"]))
    pedido = (f"Estética elegida (solo como contexto del tono): {estetica}\n\n" if estetica else "") + \
             f"BRIEF:\n{brief[:60000]}"
    cuerpo = {
        "systemInstruction": {"parts": [{"text": sistema}]},
        "contents": [{"role": "user", "parts": [{"text": pedido}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": ESQUEMA,
                             "temperature": 0.4},
    }
    modelos = [m for m in (os.getenv("GEMINI_MODELO", "").strip(), *MODELOS) if m]
    for modelo in dict.fromkeys(modelos):
        try:
            r = requests.post(URL.format(modelo), json=cuerpo, headers={"x-goog-api-key": clave}, timeout=180)
        except requests.RequestException as e:
            raise ErrorGenerador(f"No se pudo conectar con Gemini ({e.__class__.__name__}). Probá de nuevo.") from e
        # 404: modelo no disponible para esta clave; 429 de cuota diaria: cada modelo tiene la suya. Se prueba el siguiente
        if r.status_code != 404 and not (r.status_code == 429 and "quota" in r.text.lower()):
            break
    if r.status_code != 200:
        try:
            detalle = r.json().get("error", {}).get("message", "")
        except ValueError:
            detalle = r.text[:200]
        if r.status_code in (401, 403):
            raise ErrorGenerador("Gemini rechazó la clave (GEMINI_API_KEY). Revisala en la configuración.")
        if r.status_code == 429:
            raise ErrorGenerador("Gemini está con mucho uso o se llegó al límite de la clave. Probá en un rato.")
        raise ErrorGenerador(f"Gemini devolvió un error ({r.status_code}): {detalle[:200]}")
    try:
        respuesta = r.json()
        partes = respuesta["candidates"][0]["content"]["parts"]
        texto = "".join(p.get("text", "") for p in partes if not p.get("thought"))
        datos = json.loads(texto)
    except (KeyError, IndexError, ValueError) as e:
        raise ErrorGenerador("Gemini no devolvió una estructura válida. Probá generar de nuevo.") from e
    return normalizar(datos)


def en_blanco() -> list[dict]:
    return [nueva_diapositiva("portada", titulo="Título de la propuesta", texto="Bajada"),
            nueva_diapositiva("contenido_bullets", volanta="TEMA", titulo="Título de la sección",
                              puntos=["Primer punto", "Segundo punto"]),
            nueva_diapositiva("cierre", titulo="Gracias")]
