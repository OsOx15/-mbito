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
import time

log = logging.getLogger("ambito.imagen")

CLOUDFLARE_MODELO = "@cf/black-forest-labs/flux-1-schnell"
CLOUDFLARE_STEPS = 6
NANO_BANANA_MODELO = "gemini-nano-banana-3"
TIMEOUT_CLOUDFLARE = 40
TIMEOUT_NANO_BANANA = 60
LADO_MAXIMO = 1600
CALIDAD_JPEG = 85
MAX_PROMPT = 600

ESTETICAS = {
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
        r = requests.post(url, headers={"Authorization": f"Bearer {token}"},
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
        r = requests.post(url, headers={"x-goog-api-key": clave}, json=cuerpo, timeout=TIMEOUT_NANO_BANANA)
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

SISTEMA_PROMPT = """Sos director de arte de Ámbito, un diario económico argentino. Escribí UN solo prompt en INGLÉS \
(máximo 70 palabras) para un generador de imágenes que ilustre la idea de la pieza, sin literalidad tonta: buscá una \
metáfora visual o una escena sugerente.

Estética pedida (usala como base del estilo, al principio del prompt):
- editorial: "documentary editorial photograph, natural light, 35mm, realistic, muted tones"
- ilustracion: "conceptual editorial illustration, one clear recognizable subject, bold simple forms, subtle paper grain, limited palette"
- collage: "clean editorial collage / minimal staged scene, cut-paper objects on plain background, soft shadows"

Reglas duras:
- Nada de texto, letras, números, carteles ni logos o marcas en la imagen. Logralo con objetos SIN superficie escrita y \
pedido en positivo (por ejemplo "clean unmarked surfaces, plain background"). No uses negaciones como "no text": \
el generador tiende a dibujar justo lo negado.
- NO nombres billetes, diarios, carteles, pantallas con cifras, gráficos con ejes, camisetas ni banderas con escudos. \
Usá metáforas, texturas desenfocadas (por ejemplo "macro texture of paper currency fibers, out of focus"), objetos \
neutros, arquitectura vista de lejos, manos, siluetas.
- NO personas reconocibles ni figuras públicas reales. Si el tema es una persona, usá símbolos, objetos, espacios o \
siluetas anónimas de espaldas.
- Un sujeto CONCRETO y reconocible ligado al tema (un objeto, un lugar o una acción: por ejemplo la cúpula del Congreso a lo lejos, una balanza, piezas de ajedrez, una mano que mueve algo), nunca solo formas geométricas abstractas.
- Sujeto centrado y con aire alrededor: la pieza se recorta a 4:5 y 9:16 y lleva tipografía encima.
- Paleta compatible con azules, sin forzarla.
- Si el community manager dio un "detalle", respetalo salvo que viole estas reglas.

Respondé solo el JSON {"prompt": "..."} con el prompt en inglés."""

ESQUEMA_PROMPT = {"type": "object", "properties": {"prompt": {"type": "string"}}, "required": ["prompt"]}


def _limpio(valor, largo: int = 600) -> str:
    texto = re.sub(r"[()\[\]]", "", str(valor or ""))
    return re.sub(r"\s+", " ", texto).strip()[:largo]


def _prompt_generico(estetica: str, tematica: str) -> str:
    base = ESTETICAS.get(estetica, ESTETICAS["editorial"])
    tema = _limpio(tematica, 80)
    escena = ("a lone sculptural object on a plain background, centered, generous empty space around it, "
              "clean unmarked surfaces, soft blue tones")
    return f"{base}, {escena}" + (f", mood of {tema}" if tema else "")


def build_visual_prompt_from_placa(ctx: dict) -> str:
    """Arma el prompt visual (en inglés) a partir de la placa. Si Gemini falla, usa uno genérico sin texto."""
    estetica = ctx.get("estetica") if ctx.get("estetica") in ESTETICAS else "editorial"
    datos = {k: _limpio(ctx.get(k)) for k in ("plantilla", "tematica", "formato", "cintillo", "titular", "texto",
                                              "detalle")}
    lineas = [f"Estética: {estetica}"] + [f"{k}: {v}" for k, v in datos.items() if v]
    try:
        from services import ai_client

        resultado, _ = ai_client.pedir_json(SISTEMA_PROMPT, "\n".join(lineas), ESQUEMA_PROMPT, perfil="chat",
                                            max_tokens=1024)
        prompt = _limpio(resultado.get("prompt"), MAX_PROMPT) if isinstance(resultado, dict) else ""
        if prompt:
            return prompt
        log.warning("prompt visual vacío: se usa el genérico")
    except Exception as error:
        log.warning("prompt visual: %s: se usa el genérico", type(error).__name__)
    return _prompt_generico(estetica, datos["tematica"])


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
