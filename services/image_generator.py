"""
Generador de imágenes de Ámbito (Contenidos): ilustra una placa cuando no hay una foto propia.

    jpeg, proveedor = generar_imagen(prompt)
    resultado = generar_para_pieza({plantilla, tematica, formato, cintillo, titular, texto, estetica, detalle})

Proveedores (variable IMAGE_PROVIDER, se lee en cada llamada):
- cloudflare (por defecto): FLUX.1 schnell en Workers AI. Necesita CLOUDFLARE_ACCOUNT_ID y CLOUDFLARE_API_TOKEN.
- nano_banana: Gemini (gemini-nano-banana-3) con GEMINI_API_KEY. Si no tiene cupo/facturación o el modelo no existe,
  cae solo a Cloudflare.

Si no se puede generar se levanta ImagenNoDisponible con un `codigo` (sin_claves, cupo, rechazado, red) y un mensaje
genérico: el detalle técnico va al registro «ambito.imagen» (nunca claves). Liviano al importar: requests y PIL se
cargan dentro de las funciones.
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import threading
import time

log = logging.getLogger("ambito.imagen")

CLOUDFLARE_MODELO = "@cf/black-forest-labs/flux-1-schnell"
CLOUDFLARE_STEPS = 4  # FLUX schnell: con 4 pasos tarda ~1,5-2 s (el parámetro de Workers AI se llama «steps»)
NANO_BANANA_MODELO = "gemini-nano-banana-3"
TIMEOUT_CLOUDFLARE = (5, 20)  # conexión, lectura
TIMEOUT_NANO_BANANA = 60
LADO_MAXIMO = 1600
CALIDAD_JPEG = 85
MAX_PROMPT = 600

ESTETICAS = {  # referencia (el prompt usa PLANTILLAS_PROMPT)
    "editorial": "documentary editorial photograph, natural light, 35mm, realistic, muted tones",
    "ilustracion": "conceptual editorial illustration, one clear recognizable subject, bold simple forms, subtle paper grain, limited palette",
    "collage": "clean editorial collage / minimal staged scene, cut-paper objects on plain background, soft shadows",
}

MENSAJES = {
    "sin_claves": "La generación de imágenes no está disponible por ahora.",
    "cupo": "Se agotó el cupo de imágenes.",
    "rechazado": "No se pudo armar una imagen con este tema.",
    "red": "No pudimos generar la imagen.",
}


class ImagenNoDisponible(Exception):
    """No se pudo generar la imagen. `codigo` ∈ {sin_claves, cupo, rechazado, red}; el mensaje es genérico."""

    def __init__(self, codigo: str):
        self.codigo = codigo if codigo in MENSAJES else "red"
        super().__init__(MENSAJES[self.codigo])


def _proveedor() -> str:
    valor = os.getenv("IMAGE_PROVIDER", "cloudflare").strip().lower()
    return valor if valor in ("cloudflare", "nano_banana") else "cloudflare"


def _clave(nombre: str) -> str:
    return os.getenv(nombre, "").strip().strip('"').strip("'").strip()


_sesion_http = None
_candado_sesion = threading.Lock()


def _http():
    """Una requests.Session persistente (reusa la conexión TLS con Cloudflare/Google: ahorra ~0,3-0,5 s por imagen)."""
    global _sesion_http
    if _sesion_http is None:
        with _candado_sesion:
            if _sesion_http is None:
                import requests

                _sesion_http = requests.Session()
    return _sesion_http


# ---------------------------------------------------------------- proveedores

def _normalizar(crudo: bytes) -> bytes:
    """Abre la imagen, la pasa a RGB, lado mayor <= 1600 y JPEG calidad 85."""
    from PIL import Image

    im = Image.open(io.BytesIO(crudo))
    im = im.convert("RGB")
    if max(im.size) > LADO_MAXIMO:
        im.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.LANCZOS)
    salida = io.BytesIO()
    im.save(salida, "JPEG", quality=CALIDAD_JPEG, optimize=True)
    return salida.getvalue()


def _cloudflare(prompt: str) -> bytes:
    import requests

    cuenta, token = _clave("CLOUDFLARE_ACCOUNT_ID"), _clave("CLOUDFLARE_API_TOKEN")
    if not cuenta or not token:
        raise ImagenNoDisponible("sin_claves")
    url = f"https://api.cloudflare.com/client/v4/accounts/{cuenta}/ai/run/{CLOUDFLARE_MODELO}"
    try:
        r = _http().post(url, headers={"Authorization": f"Bearer {token}"},
                          json={"prompt": prompt, "steps": CLOUDFLARE_STEPS}, timeout=TIMEOUT_CLOUDFLARE)
    except requests.RequestException as error:
        log.warning("cloudflare: %s", type(error).__name__)
        raise ImagenNoDisponible("red")
    texto = (r.text or "")[:400].lower() if r.status_code != 200 else ""
    if r.status_code == 429 or (r.status_code in (400, 403) and any(p in texto for p in ("neurons", "daily", "limit"))):
        log.warning("cloudflare: cupo (HTTP %s)", r.status_code)
        raise ImagenNoDisponible("cupo")
    if r.status_code == 400 and any(p in texto for p in ("nsfw", "content")):
        log.warning("cloudflare: contenido rechazado (HTTP 400)")
        raise ImagenNoDisponible("rechazado")
    if r.status_code in (401, 403):
        log.warning("cloudflare: credenciales rechazadas (HTTP %s)", r.status_code)
        raise ImagenNoDisponible("sin_claves")
    if r.status_code != 200:
        log.warning("cloudflare: HTTP %s", r.status_code)
        raise ImagenNoDisponible("red")
    try:
        datos = r.json()
        return base64.b64decode(datos["result"]["image"])
    except Exception:
        log.warning("cloudflare: respuesta sin imagen")
        raise ImagenNoDisponible("red")


def _nano_banana(prompt: str) -> bytes:
    """Devuelve los bytes de la imagen. Si no hay cupo/permiso/modelo levanta ImagenNoDisponible('cupo'): el que
    llama cae a Cloudflare."""
    import requests

    clave = _clave("GEMINI_API_KEY")
    if not clave:
        raise ImagenNoDisponible("sin_claves")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{NANO_BANANA_MODELO}:generateContent"
    cuerpo = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": {"responseModalities": ["IMAGE"]}}
    try:
        r = _http().post(url, headers={"x-goog-api-key": clave}, json=cuerpo, timeout=TIMEOUT_NANO_BANANA)
    except requests.RequestException as error:
        log.warning("nano_banana: %s", type(error).__name__)
        raise ImagenNoDisponible("red")
    if r.status_code != 200:
        texto = (r.text or "")[:600].lower()
        log.warning("nano_banana: HTTP %s", r.status_code)
        if r.status_code in (429, 403, 404) or (r.status_code == 400 and any(
                p in texto for p in ("billing", "quota", "resource_exhausted", "permission_denied"))):
            raise ImagenNoDisponible("cupo")
        raise ImagenNoDisponible("red")
    try:
        for parte in r.json()["candidates"][0]["content"]["parts"]:
            dato = parte.get("inlineData") or parte.get("inline_data")
            if dato and dato.get("data"):
                return base64.b64decode(dato["data"])
    except Exception:
        pass
    log.warning("nano_banana: sin imagen en la respuesta")
    raise ImagenNoDisponible("rechazado")


def generar_imagen(prompt: str) -> tuple[bytes, str]:
    """(jpeg_bytes, proveedor_usado). Levanta ImagenNoDisponible si no se pudo."""
    prompt = (prompt or "").strip()
    if not prompt:
        raise ImagenNoDisponible("rechazado")
    proveedor = _proveedor()
    inicio = time.time()
    if proveedor == "nano_banana":
        try:
            crudo = _nano_banana(prompt)
            jpeg = _normalizar(crudo)
            log.info("imagen ok proveedor=nano_banana %.1fs", time.time() - inicio)
            return jpeg, "nano_banana"
        except ImagenNoDisponible as error:
            log.info("nano_banana no disponible (%s): se usa cloudflare", error.codigo)
        except Exception as error:  # imagen ilegible
            log.warning("nano_banana: %s", type(error).__name__)
        proveedor = "cloudflare"
    try:
        jpeg = _normalizar(_cloudflare(prompt))
    except ImagenNoDisponible as error:
        log.warning("imagen falló proveedor=cloudflare codigo=%s %.1fs", error.codigo, time.time() - inicio)
        raise
    except Exception as error:  # PIL no pudo abrir lo recibido
        log.warning("imagen falló proveedor=cloudflare codigo=red (%s) %.1fs", type(error).__name__, time.time() - inicio)
        raise ImagenNoDisponible("red")
    log.info("imagen ok proveedor=cloudflare %.1fs", time.time() - inicio)
    return jpeg, "cloudflare"


# ---------------------------------------------------------------- prompt visual

# Plantilla fija del prompt: el sujeto va LITERAL (lo que pidió la CM, o la escena concreta que propone Gemini).
PLANTILLAS_PROMPT = {
    "editorial": "photorealistic editorial news photography of {sujeto}, natural lighting, clean composition, "
                 "no text, no words, no numbers, no logos",
    "ilustracion": "conceptual editorial illustration of {sujeto}, bold simple forms, limited palette, clean "
                   "composition, no text, no words, no numbers, no logos",
    "collage": "clean editorial collage of {sujeto}, cut-paper objects on a plain background, soft shadows, clean "
               "composition, no text, no words, no numbers, no logos",
}

SISTEMA_TRADUCIR = """Traducí al inglés la indicación de la editora para un generador de imágenes. Traducción LITERAL y directa, como una sola frase nominal fotográfica (por ejemplo «primer plano de billetes» → "close-up of banknotes"). No agregues metáforas, adjetivos, estilos, personas ni objetos que no estén en la indicación, y no cambies el sujeto. Las siglas se escriben con su nombre completo en inglés y sin la sigla (BCRA → the Argentine Central Bank building; YPF → an Argentine state oil company refinery), para que no aparezcan dibujadas como cartel. Si ya está en inglés, devolvela igual. Respondé solo el JSON {"sujeto": "..."}."""

SISTEMA_ESCENA = """Sos editor de fotografía de Ámbito, un diario económico argentino. A partir de la pieza, proponé UNA escena física, concreta y literal que se pueda fotografiar, en inglés, como frase nominal de 8 a 25 palabras: objetos, lugares o acciones reales vinculados directamente con el tema (por ejemplo "close-up of Argentine peso bills and a calculator on an office desk", "the dome of the Argentine Congress building in Buenos Aires at dusk", "a supermarket shelf with grocery products and price tags"). Nada de conceptos abstractos, metáforas ni símbolos. Evitá carteles, letreros, pantallas, diarios y envases con marca (el generador les inventa letras): preferí objetos con superficies lisas, sin siglas. Sin figuras públicas reales ni personas reconocibles (si hace falta gente, anónima y de espaldas o desenfocada). Sin estilo ni técnica: solo el sujeto. Respondé solo el JSON {"sujeto": "..."}."""

ESQUEMA_SUJETO = {"type": "object", "properties": {"sujeto": {"type": "string"}}, "required": ["sujeto"]}


def _limpio(valor, largo: int = 600) -> str:
    texto = re.sub(r"[()\[\]]", "", str(valor or ""))
    return re.sub(r"\s+", " ", texto).strip()[:largo]


TOPE_TRADUCCION = 6  # segundos: si Gemini tarda más, el detalle va tal cual (la imagen no espera)
TOPE_ESCENA = 12
_hilos_gemini = None


def _pedir_sujeto(sistema: str, contenido: str) -> str:
    from services import ai_client

    resultado, _ = ai_client.pedir_json(sistema, contenido, ESQUEMA_SUJETO, perfil="chat", max_tokens=512)
    sujeto = _limpio(resultado.get("sujeto"), 300) if isinstance(resultado, dict) else ""
    return sujeto.rstrip(".")


def _sujeto_gemini(sistema: str, contenido: str, tope: float) -> str:
    """Le pide el sujeto a Gemini con un tope de tiempo: Gemini a veces cuelga ~20 s antes de fallar."""
    global _hilos_gemini
    from concurrent.futures import ThreadPoolExecutor

    if _hilos_gemini is None:
        _hilos_gemini = ThreadPoolExecutor(max_workers=4, thread_name_prefix="prompt-imagen")
    return _hilos_gemini.submit(_pedir_sujeto, sistema, contenido).result(timeout=tope)


def build_visual_prompt_from_placa(ctx: dict) -> str:
    """Prompt visual (en inglés). Si la CM escribió un detalle, se usa LITERAL (solo se traduce; si Gemini falla, va
    tal cual). Si no, Gemini propone una escena física concreta a partir del titular y la temática."""
    estetica = ctx.get("estetica") if ctx.get("estetica") in PLANTILLAS_PROMPT else "editorial"
    plantilla = PLANTILLAS_PROMPT[estetica]
    detalle = _limpio(ctx.get("detalle"), 300)
    if detalle:
        try:
            sujeto = _sujeto_gemini(SISTEMA_TRADUCIR, detalle, TOPE_TRADUCCION) or detalle
        except Exception as error:
            log.warning("traducción del detalle: %s: va tal cual", type(error).__name__)
            sujeto = detalle
        return plantilla.format(sujeto=sujeto)[:MAX_PROMPT]
    datos = {k: _limpio(ctx.get(k)) for k in ("plantilla", "tematica", "formato", "cintillo", "titular", "texto")}
    try:
        sujeto = _sujeto_gemini(SISTEMA_ESCENA, "\n".join(f"{k}: {v}" for k, v in datos.items() if v), TOPE_ESCENA)
    except Exception as error:
        log.warning("escena visual: %s: se usa una genérica", type(error).__name__)
        sujeto = ""
    if not sujeto:
        tema = _limpio(datos.get("tematica"), 60)
        sujeto = f"a newsroom desk with documents and a coffee cup{f', about {tema}' if tema else ''}"
    return plantilla.format(sujeto=sujeto)[:MAX_PROMPT]


def generar_para_pieza(ctx: dict) -> dict:
    """{ok, data_url, proveedor, prompt} o {ok: False, codigo, mensaje}."""
    try:
        prompt = build_visual_prompt_from_placa(ctx)
        jpeg, proveedor = generar_imagen(prompt)
    except ImagenNoDisponible as error:
        return {"ok": False, "codigo": error.codigo, "mensaje": str(error)}
    except Exception as error:
        log.warning("generar_para_pieza: %s", type(error).__name__)
        return {"ok": False, "codigo": "red", "mensaje": MENSAJES["red"]}
    return {"ok": True, "data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii"),
            "proveedor": proveedor, "prompt": prompt}
