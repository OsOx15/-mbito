"""
Módulo común de IA de Ámbito: cliente de Gemini (SDK oficial `google-genai`) y puerta de entrada del Analista Audio.

- Modelo: gemini-3.6-flash, con la cascada de services/ai_client (gemini-2.5 y 2.0 ya no existen). GEMINI_MODELO lo cambia.
- Respuesta siempre en JSON con esquema (response_mime_type + response_schema).
- Reintentos, cascada de modelos y respaldo viven en services/ai_client.py (perfil «audio»: solo Google).

El SDK pesa: se importa recién dentro de las funciones que lo usan, así servidor.py y /health arrancan al instante.
"""
from __future__ import annotations

import os

# Modelo de los analistas. GEMINI_MODELO (variable de entorno) lo cambia sin tocar el código, por si Google
# retira el modelo o la cuenta no lo tiene disponible (error 404).
MODELO = os.getenv("GEMINI_MODELO", "").strip() or "gemini-3.6-flash"
TIMEOUT_MS = 300_000  # 5 minutos por llamada (las entrevistas largas tardan)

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


def pedir_json(sistema: str, contenido: str, esquema: dict, *, max_tokens: int = 32768,
               thinking: int | None = 1024, temperatura: float | None = None, on_espera=None) -> dict:
    """Una llamada de análisis de audio que devuelve el JSON ya parseado (delega en ai_client, perfil «audio»).

    `esquema` es un esquema JSON común (se adapta solo). `thinking` = tokens de razonamiento
    (0 lo apaga, None deja el del perfil). Si no hay motor disponible levanta services.ai_client.MotorNoDisponible."""
    from services import ai_client

    datos, _ = ai_client.pedir_json(sistema, contenido, esquema, perfil="audio", max_tokens=max_tokens,
                                    temperatura=temperatura, thinking=thinking, on_espera=on_espera)
    return datos
