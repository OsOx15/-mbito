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
import json
import io
import logging
import os
import re
import threading
import time

log = logging.getLogger("ambito.imagen")

# Cloudflare: del de más calidad al más rápido. Si uno falla (cupo, red, modelo dado de baja) se prueba el siguiente.
# FLUX.2 [dev] ~14 s, la mejor fidelidad al prompt; FLUX.2 klein ~6 s; FLUX.1 schnell ~2 s (el de siempre).
# CLOUDFLARE_IMAGE_MODEL en el entorno fija el primero (por ejemplo, para volver a schnell si hiciera falta).
MODELOS_CLOUDFLARE = ["@cf/black-forest-labs/flux-2-dev", "@cf/black-forest-labs/flux-2-klein-4b",
                      "@cf/black-forest-labs/flux-1-schnell"]
CLOUDFLARE_MODELO = MODELOS_CLOUDFLARE[-1]  # compatibilidad
CLOUDFLARE_STEPS = 4  # FLUX schnell: con 4 pasos tarda ~1,5-2 s (el parámetro de Workers AI se llama «steps»)
TIMEOUTS_MODELO = {"flux-2-dev": (5, 45), "flux-2-klein-4b": (5, 25)}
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


def _modelos_cloudflare() -> list[str]:
    elegido = _clave("CLOUDFLARE_IMAGE_MODEL")
    if elegido:
        return [elegido] + [m for m in MODELOS_CLOUDFLARE if m != elegido]
    return list(MODELOS_CLOUDFLARE)


def _cloudflare(prompt: str, modelo: str = CLOUDFLARE_MODELO) -> bytes:
    import requests

    cuenta, token = _clave("CLOUDFLARE_ACCOUNT_ID"), _clave("CLOUDFLARE_API_TOKEN")
    if not cuenta or not token:
        raise ImagenNoDisponible("sin_claves")
    url = f"https://api.cloudflare.com/client/v4/accounts/{cuenta}/ai/run/{modelo}"
    corto = modelo.rsplit("/", 1)[-1]
    if corto.startswith("flux-2"):  # FLUX.2 en Workers AI pide multipart/form-data
        pedido = {"files": {"prompt": (None, prompt), "width": (None, "1024"), "height": (None, "1024")}}
    else:
        pedido = {"json": {"prompt": prompt, "steps": CLOUDFLARE_STEPS}}
    try:
        r = _http().post(url, headers={"Authorization": f"Bearer {token}"},
                          timeout=TIMEOUTS_MODELO.get(corto, TIMEOUT_CLOUDFLARE), **pedido)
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
        log.warning("cloudflare %s: HTTP %s", corto, r.status_code)
        raise ImagenNoDisponible("red")
    try:
        if "json" not in r.headers.get("content-type", ""):
            return r.content
        datos = r.json()
        return base64.b64decode(datos["result"]["image"])
    except Exception:
        log.warning("cloudflare %s: respuesta sin imagen", corto)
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
    ultimo = ImagenNoDisponible("red")
    for modelo in _modelos_cloudflare():
        corto = modelo.rsplit("/", 1)[-1]
        try:
            jpeg = _normalizar(_cloudflare(prompt, modelo))
        except ImagenNoDisponible as error:
            log.warning("imagen falló cloudflare %s codigo=%s %.1fs", corto, error.codigo, time.time() - inicio)
            if error.codigo in ("sin_claves", "rechazado"):  # otro modelo no lo arregla
                raise
            ultimo = error
            continue
        except Exception as error:  # PIL no pudo abrir lo recibido
            log.warning("imagen falló cloudflare %s (%s) %.1fs", corto, type(error).__name__, time.time() - inicio)
            ultimo = ImagenNoDisponible("red")
            continue
        log.info("imagen ok proveedor=cloudflare modelo=%s %.1fs", corto, time.time() - inicio)
        return jpeg, f"cloudflare/{corto}"
    raise ultimo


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

# ---------------------------------------------------------------- perfiles visuales por temática (editables)
# Se guardan versionados en la memoria del equipo (memoria_ia, herramienta «imagen»): Neon en Render, archivo local
# en pruebas. «estilo» se suma al final del prompt (en inglés); «reglas» guía a Gemini cuando arma la escena sola.
TEMAS_IMAGEN = ("General", "Economía", "Política", "Mundo", "Deportes", "Jueves de CEOs")
PERFILES_INICIALES = {
    "General": {"estilo": "", "reglas": "Escenas cotidianas de Argentina, reales y sobrias. Nada de dramatismo."},
    "Economía": {"estilo": "sober financial newspaper look, cool neutral tones",
                 "reglas": "Objetos concretos de la economía real: billetes de pesos, góndolas, surtidores, contenedores "
                           "en el puerto, una calculadora sobre un escritorio. Nada de gráficos ni flechas."},
    "Política": {"estilo": "institutional, restrained, natural daylight",
                 "reglas": "Edificios y espacios públicos: el Congreso, la Casa Rosada, un recinto vacío, una urna. "
                           "Sin políticos reconocibles: gente anónima, de espaldas o desenfocada."},
    "Mundo": {"estilo": "international wire photo look",
              "reglas": "Lugares reconocibles del país o la ciudad de la noticia, sin carteles. Si es un conflicto, "
                        "consecuencias sin violencia explícita."},
    "Deportes": {"estilo": "dynamic sports photography, shallow depth of field",
                 "reglas": "Pelotas, canchas, tribunas, botines, camisetas lisas sin escudos ni números."},
    "Jueves de CEOs": {"estilo": "corporate, clean, light grey and soft blue tones",
                       "reglas": "Industria y empresa: planta, oficina, maquinaria, producto genérico sin marca. Nunca la "
                                 "cara del entrevistado: su foto real va aparte."},
}
_cache_perfiles: dict = {"datos": None, "hasta": 0.0}


def _sin_tildes(t: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t or "") if unicodedata.category(c) != "Mn").lower().strip()


def tema_de(plantilla: str = "", tematica: str = "") -> str:
    """De la plantilla y la temática de la pieza al perfil visual (General si no coincide ninguno)."""
    if "jueves" in _sin_tildes(plantilla):
        return "Jueves de CEOs"
    t = _sin_tildes(tematica)
    for tema in TEMAS_IMAGEN:
        if _sin_tildes(tema) == t:
            return tema
    if t in ("tu bolsillo", "mercados", "finanzas"):
        return "Economía"
    return "General"


def leer_perfiles() -> dict:
    """{tema: {estilo, reglas}} con lo último que guardó el equipo (cache de 60 s)."""
    ahora = time.time()
    if _cache_perfiles["datos"] is not None and ahora < _cache_perfiles["hasta"]:
        return _cache_perfiles["datos"]
    perfiles = {k: dict(v) for k, v in PERFILES_INICIALES.items()}
    try:
        import memoria_ia
        guardados = json.loads(memoria_ia.leer_reglas("imagen") or "{}")
        for tema, v in (guardados if isinstance(guardados, dict) else {}).items():
            if tema in perfiles and isinstance(v, dict):
                perfiles[tema].update({k: str(v.get(k) or "")[:2000] for k in ("estilo", "reglas")})
    except Exception as error:  # sin base: se usan los iniciales, la imagen sale igual
        log.warning("perfiles visuales: %s", type(error).__name__)
    _cache_perfiles.update(datos=perfiles, hasta=ahora + 60)
    return perfiles


def guardar_perfil(tema: str, estilo: str, reglas: str) -> dict:
    import memoria_ia

    if tema not in TEMAS_IMAGEN:
        raise ValueError("tema")
    _cache_perfiles.update(datos=None, hasta=0.0)
    perfiles = leer_perfiles()
    perfiles[tema] = {"estilo": _limpio(estilo, 400), "reglas": str(reglas or "").strip()[:2000]}
    memoria_ia.guardar_reglas("imagen", json.dumps(perfiles, ensure_ascii=False, indent=1), origen="equipo")
    _cache_perfiles.update(datos=None, hasta=0.0)
    return perfiles[tema]


def perfiles_iniciales_json() -> str:
    return json.dumps(PERFILES_INICIALES, ensure_ascii=False, indent=1)


SISTEMA_TRADUCIR = """Traducí al inglés la indicación de la editora para un generador de imágenes. Traducción LITERAL y directa, como una sola frase nominal fotográfica (por ejemplo «primer plano de billetes» → "close-up of banknotes"). No agregues metáforas, adjetivos, estilos, personas ni objetos que no estén en la indicación, y no cambies el sujeto. Las siglas se escriben con su nombre completo en inglés y sin la sigla (BCRA → the Argentine Central Bank building; YPF → an Argentine state oil company refinery), para que no aparezcan dibujadas como cartel. Si ya está en inglés, devolvela igual. En "persona_real" poné true si la indicación nombra a una persona real identificable (un político, un empresario, un deportista, etc.), y false si no. Respondé solo el JSON {"sujeto": "...", "persona_real": false}."""

SISTEMA_ESCENA = """Sos editor de fotografía de Ámbito, un diario económico argentino. A partir de la pieza, proponé UNA escena física, concreta y literal que se pueda fotografiar, en inglés, como frase nominal de 8 a 25 palabras: objetos, lugares o acciones reales vinculados directamente con el tema (por ejemplo "close-up of Argentine peso bills and a calculator on an office desk", "the dome of the Argentine Congress building in Buenos Aires at dusk", "a supermarket shelf with grocery products and price tags"). Nada de conceptos abstractos, metáforas ni símbolos. Evitá carteles, letreros, pantallas, diarios y envases con marca (el generador les inventa letras): preferí objetos con superficies lisas, sin siglas. Sin figuras públicas reales ni personas reconocibles (si hace falta gente, anónima y de espaldas o desenfocada). Sin estilo ni técnica: solo el sujeto. Respondé solo el JSON {"sujeto": "..."}."""

ESQUEMA_SUJETO = {"type": "object", "properties": {"sujeto": {"type": "string"}}, "required": ["sujeto"]}
ESQUEMA_TRADUCCION = {"type": "object", "properties": {"sujeto": {"type": "string"}, "persona_real": {"type": "boolean"}},
                      "required": ["sujeto", "persona_real"]}
AVISO_PERSONA = ("Nombra a una persona real: se genera como ilustración, no como foto, para que no pase por una foto "
                 "verdadera. Si necesitás la foto, usá una de archivo.")


def _limpio(valor, largo: int = 600) -> str:
    texto = re.sub(r"//|[()\[\]]", "", str(valor or ""))
    return re.sub(r"\s+", " ", texto).strip()[:largo]


TOPE_TRADUCCION = 6  # segundos: si Gemini tarda más, el detalle va tal cual (la imagen no espera)
TOPE_ESCENA = 12
_hilos_gemini = None


def _pedir_sujeto(sistema: str, contenido: str, esquema: dict = ESQUEMA_SUJETO) -> tuple[str, bool]:
    from services import ai_client

    resultado, _ = ai_client.pedir_json(sistema, contenido, esquema, perfil="chat", max_tokens=512)
    if not isinstance(resultado, dict):
        return "", False
    return _limpio(resultado.get("sujeto"), 300).rstrip("."), bool(resultado.get("persona_real"))


def _sujeto_gemini(sistema: str, contenido: str, tope: float, esquema: dict = ESQUEMA_SUJETO) -> tuple[str, bool]:
    """(sujeto, persona_real), con un tope de tiempo: Gemini a veces cuelga ~20 s antes de fallar."""
    global _hilos_gemini
    from concurrent.futures import ThreadPoolExecutor

    if _hilos_gemini is None:
        _hilos_gemini = ThreadPoolExecutor(max_workers=4, thread_name_prefix="prompt-imagen")
    return _hilos_gemini.submit(_pedir_sujeto, sistema, contenido, esquema).result(timeout=tope)


def _con_estilo(prompt: str, estilo: str) -> str:
    estilo = _limpio(estilo, 300)
    return (f"{prompt}, {estilo}" if estilo else prompt)[:MAX_PROMPT]


def armar_prompt(ctx: dict) -> tuple[str, str]:
    """(prompt en inglés, aviso para la CM). Si la CM escribió un detalle, se usa LITERAL (solo se traduce; si
    Gemini falla, va tal cual). Si no, Gemini propone una escena física concreta a partir del titular, guiado por las
    reglas visuales de la temática. El estilo de la temática se suma al final."""
    estetica = ctx.get("estetica") if ctx.get("estetica") in PLANTILLAS_PROMPT else "editorial"
    tema = tema_de(ctx.get("plantilla", ""), ctx.get("tematica", ""))
    perfil = leer_perfiles().get(tema, {})
    detalle = _limpio(ctx.get("detalle"), 300)
    if detalle:
        persona = False
        try:
            sujeto, persona = _sujeto_gemini(SISTEMA_TRADUCIR, detalle, TOPE_TRADUCCION, ESQUEMA_TRADUCCION)
            sujeto = sujeto or detalle
        except Exception as error:
            log.warning("traducción del detalle: %s: va tal cual", type(error).__name__)
            sujeto = detalle
        aviso = ""
        if persona and estetica == "editorial":  # una persona real nunca sale como foto inventada
            estetica, aviso = "ilustracion", AVISO_PERSONA
        return _con_estilo(PLANTILLAS_PROMPT[estetica].format(sujeto=sujeto), perfil.get("estilo", "")), aviso
    datos = {k: _limpio(ctx.get(k)) for k in ("plantilla", "tematica", "formato", "cintillo", "titular", "texto")}
    sistema = SISTEMA_ESCENA
    if perfil.get("reglas"):
        sistema += f"\n\nReglas visuales de la temática «{tema}» (las fijó el equipo; respetalas):\n{perfil['reglas']}"
    try:
        sujeto, _ = _sujeto_gemini(sistema, "\n".join(f"{k}: {v}" for k, v in datos.items() if v), TOPE_ESCENA)
    except Exception as error:
        log.warning("escena visual: %s: se usa una genérica", type(error).__name__)
        sujeto = ""
    if not sujeto:
        tema_txt = _limpio(datos.get("tematica"), 60)
        sujeto = f"a newsroom desk with documents and a coffee cup{f', about {tema_txt}' if tema_txt else ''}"
    return _con_estilo(PLANTILLAS_PROMPT[estetica].format(sujeto=sujeto), perfil.get("estilo", "")), ""


def build_visual_prompt_from_placa(ctx: dict) -> str:
    return armar_prompt(ctx)[0]


def generar_para_pieza(ctx: dict) -> dict:
    """{ok, data_url, proveedor, prompt} o {ok: False, codigo, mensaje}."""
    try:
        prompt, aviso = armar_prompt(ctx)
        jpeg, proveedor = generar_imagen(prompt)
    except ImagenNoDisponible as error:
        return {"ok": False, "codigo": error.codigo, "mensaje": str(error)}
    except Exception as error:
        log.warning("generar_para_pieza: %s", type(error).__name__)
        return {"ok": False, "codigo": "red", "mensaje": MENSAJES["red"]}
    return {"ok": True, "data_url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii"),
            "proveedor": proveedor, "prompt": prompt, "aviso": aviso}
