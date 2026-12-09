"""
Módulo común de IA de Ámbito: todos los analistas (Audio y Editorial) piden a Gemini por acá.

- Modelo único: gemini-3.5-flash (gemini-2.5-flash ya no está disponible para cuentas nuevas), con el SDK oficial `google-genai`.
- Respuesta siempre en JSON con esquema (response_mime_type + response_schema).
- Reintentos suaves ante picos de demanda (429, 500, 503, 504) y cortes de red.

El SDK pesa: se importa recién dentro de las funciones que lo usan, así servidor.py y /health arrancan al instante.
"""
from __future__ import annotations

import json
import os
import random
import time

# Modelo de los analistas. GEMINI_MODELO (variable de entorno) lo cambia sin tocar el código, por si Google
# retira el modelo o la cuenta no lo tiene disponible (error 404).
MODELO = os.getenv("GEMINI_MODELO", "").strip() or "gemini-3.5-flash"
TIMEOUT_MS = 300_000  # 5 minutos por llamada (las entrevistas largas tardan)
ESPERAS = (1.5, 3.0, 6.0)  # pausas entre los 4 intentos (más un poco de azar)
CODIGOS_REINTENTABLES = (429, 500, 503, 504)

_cliente = None


def clave() -> str:
    """La clave de Gemini: GEMINI_API_KEY o GOOGLE_API_KEY (variable de entorno o, si no, st.secrets)."""
    valor = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    if not valor:
        try:
            import streamlit as st

            valor = str(st.secrets.get("GEMINI_API_KEY", "") or "")
        except Exception:
            valor = ""
    return valor.strip().strip('"').strip("'")


def cliente():
    """Cliente de Gemini, uno solo por proceso (se crea la primera vez que hace falta)."""
    global _cliente
    if _cliente is None:
        api_key = clave()
        if not api_key:
            raise RuntimeError("Falta configurar GEMINI_API_KEY (variable de entorno o archivo .env).")
        from google import genai
        from google.genai import types

        # v1beta: la misma versión que usaba el REST anterior (acepta los alias -latest y los modelos nuevos)
        _cliente = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta", timeout=TIMEOUT_MS))
    return _cliente


def esquema_gemini(esquema):
    """Un esquema JSON común en el formato de Gemini (sin additionalProperties, tipos en mayúscula)."""
    if isinstance(esquema, dict):
        salida = {}
        for k, v in esquema.items():
            if k == "additionalProperties":
                continue
            salida[k] = v.upper() if k == "type" and isinstance(v, str) else esquema_gemini(v)
        return salida
    if isinstance(esquema, list):
        return [esquema_gemini(v) for v in esquema]
    return esquema


def _reintentable(error: Exception) -> bool:
    """¿Vale la pena volver a probar? Picos de demanda (429/5xx), timeouts y cortes de conexión."""
    from google.genai import errors

    if isinstance(error, errors.APIError):
        return getattr(error, "code", None) in CODIGOS_REINTENTABLES
    nombre = error.__class__.__name__.lower()
    return any(p in nombre for p in ("timeout", "connect", "readerror", "remoteprotocol"))


def _explicar(error: Exception) -> str:
    from google.genai import errors

    if isinstance(error, errors.APIError):
        codigo = getattr(error, "code", None)
        if codigo in (401, 403):
            return f"Gemini rechazó la clave ({codigo}). Revisá GEMINI_API_KEY."
        if codigo == 429:
            return "Gemini llegó al límite de uso (429)."
        if codigo in (500, 503, 504):
            return f"Gemini está con mucha demanda ({codigo})."
        return f"Gemini devolvió un error ({codigo}): {str(getattr(error, 'message', '') or error)[:200]}"
    return f"No se pudo conectar con Gemini ({error.__class__.__name__})."


def pedir_json(sistema: str, contenido: str, esquema: dict, *, max_tokens: int = 32768,
               thinking: int | None = 1024, temperatura: float | None = None) -> dict:
    """Una llamada a Gemini que devuelve el JSON ya parseado.

    `esquema` es un esquema JSON común (se adapta solo). `thinking` = tokens de razonamiento
    (0 lo apaga, None deja el automático del modelo). Ante 429/5xx/timeouts reintenta hasta 4 veces.
    """
    from google.genai import types

    cli = cliente()
    config = types.GenerateContentConfig(
        system_instruction=sistema,
        response_mime_type="application/json",
        response_schema=esquema_gemini(esquema),
        max_output_tokens=max_tokens,
        temperature=temperatura,
        thinking_config=types.ThinkingConfig(thinking_budget=thinking) if thinking is not None else None,
    )
    ultimo: Exception | None = None
    inicio = time.monotonic()
    for intento in range(len(ESPERAS) + 1):
        try:
            resp = cli.models.generate_content(model=MODELO, contents=contenido, config=config)
            break
        except Exception as error:  # el SDK levanta APIError, y httpx sus propios timeouts
            ultimo = error
            if intento == len(ESPERAS) or not _reintentable(error):
                raise RuntimeError(_explicar(error)) from error
            pausa = ESPERAS[intento] + random.uniform(0, 0.6)
            print(f"  Gemini no respondió ({error.__class__.__name__}): reintento en {pausa:.1f} s", flush=True)
            time.sleep(pausa)
    else:  # no debería pasar: el último intento siempre levanta o corta
        raise RuntimeError(_explicar(ultimo)) from ultimo

    candidato = (resp.candidates or [None])[0]
    motivo = str(getattr(candidato, "finish_reason", "") or "")
    if "MAX_TOKENS" in motivo:
        raise RuntimeError("La respuesta de Gemini se cortó por largo (max_tokens).")
    uso = resp.usage_metadata
    if uso:
        print(f"  [consumo Gemini] modelo={MODELO} input_tokens={uso.prompt_token_count or 0} "
              f"output_tokens={uso.candidates_token_count or 0} thinking_tokens={uso.thoughts_token_count or 0} "
              f"tiempo={time.monotonic() - inicio:.1f}s", flush=True)
    if isinstance(resp.parsed, (dict, list)):
        return resp.parsed
    texto = (resp.text or "").strip()
    if not texto:
        raise RuntimeError(f"Gemini no devolvió texto ({motivo or 'sin motivo'}).")
    try:
        return json.loads(texto)
    except json.JSONDecodeError as error:
        raise RuntimeError("Gemini devolvió una respuesta que no es JSON válido.") from error
