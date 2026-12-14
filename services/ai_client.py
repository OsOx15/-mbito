"""
Cliente de IA central de Ámbito: todas las herramientas piden JSON por acá y la cascada de motores vive en un solo lugar.

    datos, motor = pedir_json(sistema, contenido, esquema, perfil="redaccion")

Perfiles (cada uno tiene su cascada):
- redaccion (Analista Editorial, regeneración):
  Gemini principal (2 reintentos rápidos) -> Gemini lite -> Nemotron (OpenRouter) -> openrouter/free.
- comercial (pestaña Comercial) y chat (Julito, que trabaja sobre el brief y las propuestas de Comercial):
  solo Google, nada sale a OpenRouter. Gemini principal (2 reintentos rápidos) -> Gemini lite (1 intento).
- auditor (Jefe de Redacción): Nemotron (OpenRouter) -> Gemini principal -> Gemini lite.
- audio (Analista Audio): Gemini principal -> Gemini lite -> Gemini de audio. Solo Google.

Modelos de Google (dic. 2026; gemini-2.5 y 2.0 ya no existen): gemini-3.6-flash -> gemini-3.5-flash ->
gemini-3.5-flash-lite -> gemini-3.1-flash-lite. Un modelo que se cuelga, da 503/504 o agota el cupo se saltea unos
minutos (corte rápido) y cada intento tiene un tope de tiempo, salvo el último motor: así un modelo saturado ya no
deja a nadie esperando dos minutos. Cuando responde un motor que no es el primero, se anota «modo respaldo» para
mostrar un aviso discreto en pantalla.
Los modelos se pueden cambiar por entorno (GEMINI_MODELO, GEMINI_MODELO_2, GEMINI_MODELO_LITE, GEMINI_MODELO_LITE_2,
GEMINI_MODELO_AUDIO_3). Si todos los
escalones fallan se levanta MotorNoDisponible, con un mensaje en español y sin detalle técnico: el detalle va al
registro «ambito.ia». Nada de acá llega a la pantalla.

Liviano al importar: el SDK de Google y `requests` se cargan recién dentro de las funciones que los usan.
Para pruebas: AMBITO_SIMULAR_FALLA=modelo1,modelo2 hace que esos modelos fallen con un 503 simulado.
"""
from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger("ambito.ia")

ESPERA_MOTOR = "Optimizando conexión con el motor editorial..."
MENSAJE_FALLA = ("No pudimos completar esto ahora. Probá de nuevo en un minuto; "
                 "lo que ya tenés en pantalla no se perdió.")

PERFILES = ("redaccion", "auditor", "audio", "chat", "comercial", "consulta")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
NEMOTRON = "nvidia/nemotron-3-ultra-550b-a55b:free"
OPENROUTER_RESPALDO = "openrouter/free"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODELOS = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")  # dic. 2026 (Llama 3.3 ya no está en Groq)
ESPERAS_RAPIDAS = (1.0, 2.5)  # pausas antes de cada reintento del Gemini principal
PAUSA_APAGADO = 900  # un modelo que dio 404 o agotó su cuota se saltea 15 minutos
PAUSA_LENTO = 300  # un modelo saturado (503/504) o que se colgó se saltea 5 minutos
TOPE_INTENTO = 40  # segundos por intento mientras quede otro motor detrás (el último usa el tiempo completo)
MAX_TOKENS_OPENROUTER = 16384

# tiempo máximo por intento (segundos); el chat además tiene un tope por escalón (reintentos incluidos)
TIMEOUTS = {"redaccion": 150, "audio": 300, "chat": 20, "auditor": 120, "comercial": 150, "consulta": 90}
TOPE_ESCALON = {"chat": 20}
THINKING = {"redaccion": 1024, "audio": 2048, "auditor": 1024, "chat": None, "comercial": 1024, "consulta": 512}  # tokens de razonamiento de Gemini

_APAGADOS: dict[str, float] = {}  # "proveedor:modelo" -> cuándo se apagó
_LENTOS: dict[str, float] = {}  # "proveedor:modelo" -> cuándo se saturó o se colgó
_SIN_PENSAR: dict[str, bool] = {}  # modelo -> rechazó la config de razonamiento (se aprende en el primer pedido)


class MotorNoDisponible(Exception):
    """Ningún motor pudo responder. El mensaje es SIEMPRE en español y sin detalle técnico."""

    def __init__(self, mensaje: str = MENSAJE_FALLA):
        super().__init__(mensaje)


class _Fallo(Exception):
    """Un escalón que no respondió (interno: el detalle va al registro, nunca a la pantalla)."""

    def __init__(self, detalle: str, codigo: int | None = None, transitorio: bool = False, apagar: bool = False):
        super().__init__(detalle)
        self.codigo, self.transitorio, self.apagar = codigo, transitorio, apagar
        self.lento = False


# ---------------------------------------------------------------- configuración

def _modelos_gemini() -> tuple[str, str, str, str, str]:
    """(principal, segundo, lite, lite 2, audio 3). Todos vigentes y probados en dic. 2026."""
    principal = os.getenv("GEMINI_MODELO", "").strip() or "gemini-3.6-flash"
    segundo = os.getenv("GEMINI_MODELO_2", "").strip() or "gemini-3.5-flash"
    lite = os.getenv("GEMINI_MODELO_LITE", "").strip() or "gemini-3.5-flash-lite"
    lite2 = os.getenv("GEMINI_MODELO_LITE_2", "").strip() or "gemini-3.1-flash-lite"
    audio3 = os.getenv("GEMINI_MODELO_AUDIO_3", "").strip() or "gemini-3.1-flash-lite"
    return principal, segundo, lite, lite2, audio3


def _escalones(perfil: str) -> list[tuple[str, str, int]]:
    """(proveedor, modelo, reintentos) en orden de prueba."""
    principal, segundo, lite, lite2, audio3 = _modelos_gemini()
    google = [("gemini", principal, 1), ("gemini", segundo, 0), ("gemini", lite, 1), ("gemini", lite2, 0)]
    # Groq (API paga por uso / gratis con tope; no entrena con lo que recibe): respaldo de todos los perfiles
    groq = [("groq", m, 0) for m in (os.getenv("GROQ_MODELO", "").strip() or GROQ_MODELOS[0], GROQ_MODELOS[1])]
    openrouter = [("openrouter", NEMOTRON, 0), ("openrouter", OPENROUTER_RESPALDO, 0)]
    if perfil == "auditor":
        lista = [("openrouter", NEMOTRON, 0)] + google + groq
    elif perfil == "audio":
        lista = google + [("gemini", audio3, 0)] + groq + openrouter
    elif perfil in ("consulta", "comercial", "chat"):  # privacidad: briefs de clientes y chats no van a OpenRouter
        lista = google + groq
    else:  # redaccion
        lista = google + groq + openrouter
    salida: list[tuple[str, str, int]] = []
    for esc in lista:  # si dos escalones quedaron con el mismo modelo (por entorno), se prueba una sola vez
        if not any(esc[:2] == e[:2] for e in salida):
            salida.append(esc)
    return salida


def _limpiar_clave(valor: str) -> str:
    return (valor or "").strip().strip('"').strip("'").strip()


def _simulado(modelo: str) -> bool:
    lista = [m.strip() for m in os.getenv("AMBITO_SIMULAR_FALLA", "").split(",") if m.strip()]
    return modelo in lista


def _apagado(esc: tuple[str, str, int]) -> bool:
    k = f"{esc[0]}:{esc[1]}"
    return (time.time() - _APAGADOS.get(k, 0) < PAUSA_APAGADO) or (time.time() - _LENTOS.get(k, 0) < PAUSA_LENTO)


def estado_motores() -> list[dict]:
    """Para el Panel Admin: cada motor de la cascada de redacción y si está salteado ahora."""
    ahora, out = time.time(), []
    for prov, mod, _ in _escalones("redaccion"):
        k = f"{prov}:{mod}"
        if ahora - _APAGADOS.get(k, 0) < PAUSA_APAGADO:
            est = "sin cupo o no disponible"
        elif ahora - _LENTOS.get(k, 0) < PAUSA_LENTO:
            est = "saturado (se reintenta solo en unos minutos)"
        else:
            est = "disponible"
        out.append({"motor": mod, "proveedor": prov, "estado": est})
    return out


def anotar_respaldo(nivel: int, motor: str) -> None:
    """Público: lo usan las herramientas cuando entra el respaldo local (nivel 3)."""
    _anotar_respaldo(nivel, motor)


def _anotar_respaldo(nivel: int, motor: str) -> None:
    """Deja en la sesión de Streamlit (si hay) que respondió un motor de respaldo, para el aviso discreto."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx() is None:
            return
        import streamlit as st

        st.session_state["_ia_respaldo"] = {"nivel": nivel, "motor": motor, "cuando": time.time()}
    except Exception:
        pass


# ---------------------------------------------------------------- esquemas

_CLAVES_ESTRICTAS = {"type", "properties", "required", "items", "enum", "description"}


def esquema_estricto(esquema):
    """Un esquema JSON común (o ya en formato Gemini) como JSON Schema estricto para OpenRouter: tipos en minúscula,
    todas las propiedades en `required`, `additionalProperties: false` en cada objeto y sin las palabras clave
    que los proveedores no aceptan (minItems, propertyOrdering, etc.)."""
    if isinstance(esquema, list):
        return [esquema_estricto(v) for v in esquema]
    if not isinstance(esquema, dict):
        return esquema
    salida: dict = {}
    for k, v in esquema.items():
        if k == "properties" and isinstance(v, dict):
            salida[k] = {nombre: esquema_estricto(sub) for nombre, sub in v.items()}  # los nombres no se filtran
        elif k == "items":
            salida[k] = esquema_estricto(v)
        elif k == "type" and isinstance(v, str):
            salida[k] = v.lower()
        elif k in _CLAVES_ESTRICTAS:
            salida[k] = v
    if salida.get("type") == "object":
        propiedades = salida.setdefault("properties", {})
        salida["required"] = list(propiedades)
        salida["additionalProperties"] = False
    return salida


def _valido(dato, esquema) -> bool:
    """Chequeo mínimo contra el esquema ORIGINAL: tipos, campos requeridos y largo mínimo de las listas."""
    tipo = str(esquema.get("type", "")).lower()
    if tipo == "object":
        if not isinstance(dato, dict) or any(k not in dato for k in esquema.get("required", [])):
            return False
        return all(_valido(dato[k], sub) for k, sub in esquema.get("properties", {}).items() if k in dato)
    if tipo == "array":
        if not isinstance(dato, list) or len(dato) < int(esquema.get("minItems", 0) or 0):
            return False
        return all(_valido(x, esquema.get("items", {})) for x in dato)
    if tipo == "string":
        return isinstance(dato, str)
    if tipo == "boolean":
        return isinstance(dato, bool)
    if tipo == "integer":
        return isinstance(dato, int) and not isinstance(dato, bool)
    if tipo == "number":
        return isinstance(dato, (int, float)) and not isinstance(dato, bool)
    return True


def _extraer_json(texto: str):
    """El primer objeto JSON del texto: tolera ```json ... ``` y texto alrededor."""
    texto = (texto or "").strip()
    try:
        return json.loads(texto)
    except ValueError:
        pass
    decodificador = json.JSONDecoder()
    for inicio, caracter in enumerate(texto):
        if caracter == "{":
            try:
                objeto, _ = decodificador.raw_decode(texto, inicio)
                return objeto
            except ValueError:
                continue
    raise ValueError("sin JSON")


# ---------------------------------------------------------------- Gemini (SDK google-genai)

def _fallo_gemini(error: Exception) -> _Fallo:
    from google.genai import errors

    if isinstance(error, errors.APIError):
        codigo = getattr(error, "code", None)
        texto = f"{getattr(error, 'status', '')} {getattr(error, 'message', '')}".lower()
        # cupo agotado (diario o del plan): no sirve reintentar ese modelo por un rato
        sin_cupo = codigo == 429 and any(p in texto for p in ("perday", "per day", "daily", "exceeded your current quota",
                                                              "billing"))
        f = _Fallo(f"HTTP {codigo} {texto[:160]}", codigo, codigo in (429, 500) and not sin_cupo,
                   codigo == 404 or sin_cupo)
        f.lento = codigo in (503, 504)  # saturado: se pasa al siguiente motor sin reintentar
        return f
    nombre = error.__class__.__name__
    colgado = any(p in nombre.lower() for p in ("timeout", "deadline"))
    f = _Fallo(nombre, None, any(p in nombre.lower() for p in ("connect", "readerror", "remoteprotocol")))
    f.lento = colgado
    return f


def _llamar_gemini(modelo: str, sistema: str, contenido: str, esquema: dict, perfil: str, max_tokens: int,
                   temperatura: float | None, thinking: int | None, timeout: float):
    import gemini_ia
    from google.genai import types

    if _simulado(modelo):
        raise _Fallo("503 simulado", 503, True)
    if not gemini_ia.clave():
        raise _Fallo("falta GEMINI_API_KEY")
    cli = gemini_ia.cliente()

    def _config(con_razonamiento: bool):
        razonamiento = None
        if con_razonamiento:
            if perfil == "chat" and thinking is None:
                razonamiento = types.ThinkingConfig(thinking_level="MINIMAL")  # el chat responde en uno o dos segundos
            elif thinking is not None:
                razonamiento = types.ThinkingConfig(thinking_budget=thinking)
        return types.GenerateContentConfig(
            system_instruction=sistema, response_mime_type="application/json",
            response_schema=gemini_ia.esquema_gemini(esquema), max_output_tokens=max_tokens,
            temperature=temperatura, thinking_config=razonamiento,
            http_options=types.HttpOptions(timeout=max(int(timeout * 1000), 1000)),
        )

    con_razonamiento = not _SIN_PENSAR.get(modelo, False)
    while True:
        try:
            resp = cli.models.generate_content(model=modelo, contents=contenido, config=_config(con_razonamiento))
            break
        except Exception as error:  # el SDK levanta APIError y httpx sus propios timeouts
            fallo = _fallo_gemini(error)
            if fallo.codigo == 400 and con_razonamiento:  # el modelo no acepta esa config de razonamiento: sin ella
                _SIN_PENSAR[modelo] = True
                con_razonamiento = False
                continue
            raise fallo from error

    candidato = (resp.candidates or [None])[0]
    motivo = str(getattr(candidato, "finish_reason", "") or "")
    if "MAX_TOKENS" in motivo:
        raise _Fallo("respuesta cortada por largo (max_tokens)")
    uso = resp.usage_metadata
    if uso:
        print(f"  [consumo Gemini] modelo={modelo} input_tokens={uso.prompt_token_count or 0} "
              f"output_tokens={uso.candidates_token_count or 0} thinking_tokens={uso.thoughts_token_count or 0}",
              flush=True)
    if isinstance(resp.parsed, dict):
        return resp.parsed
    texto = (resp.text or "").strip()
    if not texto:
        raise _Fallo(f"sin texto ({motivo or 'sin motivo'})")
    try:
        datos = _extraer_json(texto)
    except ValueError:
        raise _Fallo("respuesta que no es JSON válido") from None
    return datos


# ---------------------------------------------------------------- OpenRouter (REST con requests)

def _llamar_openrouter(modelo: str, sistema: str, contenido: str, esquema: dict, perfil: str, max_tokens: int,
                       temperatura: float | None, timeout: float):
    import requests

    if _simulado(modelo):
        raise _Fallo("503 simulado", 503, True)
    clave = _limpiar_clave(os.getenv("OPENROUTER_API_KEY", ""))
    if not clave:
        raise _Fallo("falta OPENROUTER_API_KEY")
    cuerpo = {
        "model": modelo,
        "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": contenido}],
        "max_tokens": min(max_tokens, MAX_TOKENS_OPENROUTER),
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "respuesta", "strict": True, "schema": esquema_estricto(esquema)}},
    }
    if temperatura is not None:
        cuerpo["temperature"] = temperatura
    # sin razonamiento la respuesta tarda ~un tercio menos; el auditor puede reactivarlo con AUDITOR_RAZONAMIENTO=1
    razona = perfil == "auditor" and os.getenv("AUDITOR_RAZONAMIENTO", "").strip() in ("1", "true", "si", "sí")
    if perfil in ("auditor", "chat") and not razona:
        cuerpo["reasoning"] = {"enabled": False}
    cabeceras = {"Authorization": f"Bearer {clave}", "Content-Type": "application/json", "X-Title": "Ámbito"}
    try:
        r = requests.post(OPENROUTER_URL, json=cuerpo, headers=cabeceras, timeout=timeout)
    except requests.RequestException as error:
        raise _Fallo(error.__class__.__name__, None, True) from None
    if r.status_code != 200:
        texto = r.text[:200].lower()
        diaria = r.status_code == 429 and any(p in texto for p in ("daily", "per-day", "per day"))
        raise _Fallo(f"HTTP {r.status_code} {texto}", r.status_code,
                     r.status_code in (429, 500, 502, 503, 504) and not diaria, diaria or r.status_code == 404)
    try:
        cuerpo_r = r.json()
    except ValueError:
        raise _Fallo("respuesta que no es JSON") from None
    if not cuerpo_r.get("choices"):
        raise _Fallo(f"sin respuesta ({str(cuerpo_r.get('error'))[:120]})", None, True)
    mensaje = cuerpo_r["choices"][0].get("message") or {}
    contenido_r = mensaje.get("content")
    if not contenido_r:
        raise _Fallo("respuesta vacía")
    try:
        datos = _extraer_json(contenido_r)
    except ValueError:
        raise _Fallo("respuesta sin JSON") from None
    if not _valido(datos, esquema):
        raise _Fallo("el JSON no cumple el esquema")
    uso = cuerpo_r.get("usage") or {}
    print(f"  [consumo OpenRouter] modelo={modelo} input_tokens={uso.get('prompt_tokens', 0)} "
          f"output_tokens={uso.get('completion_tokens', 0)}", flush=True)
    return datos


def _llamar_groq(modelo: str, sistema: str, contenido: str, esquema: dict, perfil: str, max_tokens: int,
                 temperatura: float | None, timeout: float):
    """Groq (API compatible con OpenAI). Modo JSON con el esquema en las instrucciones y validación al volver."""
    import requests

    if _simulado(modelo):
        raise _Fallo("503 simulado", 503, True)
    clave = _limpiar_clave(os.getenv("GROQ_API_KEY", ""))
    if not clave:
        raise _Fallo("falta GROQ_API_KEY", apagar=True)
    if not isinstance(contenido, str):  # imágenes (Oráculo): Groq no las recibe acá
        raise _Fallo("contenido con imágenes: Groq no aplica")
    instruccion = (sistema + "\n\nRespondé SOLO con un objeto JSON válido que cumpla este esquema (mismas claves, "
                   "sin texto antes ni después):\n" + json.dumps(esquema, ensure_ascii=False))
    cuerpo = {"model": modelo, "messages": [{"role": "system", "content": instruccion},
                                            {"role": "user", "content": contenido}],
              "max_tokens": min(max_tokens, 16384), "response_format": {"type": "json_object"}}
    if "gpt-oss" in modelo:
        cuerpo["reasoning_effort"] = "low"
    if temperatura is not None:
        cuerpo["temperature"] = temperatura
    try:
        r = requests.post(GROQ_URL, json=cuerpo, timeout=timeout,
                          headers={"Authorization": f"Bearer {clave}", "Content-Type": "application/json"})
    except requests.RequestException as error:
        f = _Fallo(error.__class__.__name__, None, False)
        f.lento = "timeout" in error.__class__.__name__.lower()
        raise f from None
    if r.status_code != 200:
        texto = r.text[:200].lower()
        f = _Fallo(f"HTTP {r.status_code} {texto}", r.status_code, r.status_code in (500, 502),
                   r.status_code in (401, 403, 404) or (r.status_code == 429 and "per day" in texto))
        f.lento = r.status_code in (429, 503, 504, 413)  # 413/429: pedido muy grande para el tope por minuto
        raise f
    try:
        contenido_r = (r.json()["choices"][0].get("message") or {}).get("content") or ""
        datos = _extraer_json(contenido_r)
    except (ValueError, KeyError, IndexError):
        raise _Fallo("respuesta sin JSON") from None
    if not _valido(datos, esquema):
        raise _Fallo("el JSON no cumple el esquema")
    uso = r.json().get("usage") or {}
    print(f"  [consumo Groq] modelo={modelo} input_tokens={uso.get('prompt_tokens', 0)} "
          f"output_tokens={uso.get('completion_tokens', 0)}", flush=True)
    return datos


# ---------------------------------------------------------------- cascada

def pedir_json(sistema: str, contenido: str, esquema: dict, *, perfil: str, max_tokens: int = 16384,
               temperatura: float | None = None, thinking: int | None = None, on_espera=None) -> tuple[dict, str]:
    """Pide un JSON según `esquema` y devuelve (datos, motor_usado).

    `perfil` elige la cascada (redaccion, auditor, audio, chat). `on_espera()` se llama UNA vez, la primera vez que
    hay un reintento o un cambio de motor (para mostrar ESPERA_MOTOR). `thinking`: tokens de razonamiento de
    Gemini (0 lo apaga; None usa el del perfil). Si todo falla levanta MotorNoDisponible."""
    if perfil not in PERFILES:
        raise ValueError(f"perfil desconocido: {perfil!r}")
    if thinking is None:
        thinking = THINKING[perfil]
    avisado = False

    def _avisar() -> None:
        nonlocal avisado
        if avisado:
            return
        avisado = True
        if on_espera:
            try:
                on_espera()
            except Exception:  # un problema de pantalla no puede cortar el pedido
                log.exception("on_espera falló")

    escalones = _escalones(perfil)
    vivos = [e for e in escalones if not _apagado(e)] or escalones
    ultimo = len(vivos) - 1
    for posicion, esc in enumerate(vivos):
        proveedor, modelo, reintentos = esc
        if posicion > 0:
            _avisar()
        timeout = TIMEOUTS[perfil]
        if proveedor == "openrouter" and perfil == "auditor":
            timeout = float(os.getenv("AUDITOR_TIMEOUT", "").strip() or 40)
        elif proveedor == "openrouter":
            timeout = min(timeout, 120)
        if posicion < ultimo:  # quedan motores detrás: no esperar de más a uno que se colgó
            timeout = min(timeout, TOPE_INTENTO)
        tope = TOPE_ESCALON.get(perfil)
        inicio_escalon = time.monotonic()
        for intento in range(reintentos + 1):
            restante = timeout if tope is None else max(min(timeout, tope - (time.monotonic() - inicio_escalon)), 1)
            t0 = time.monotonic()
            try:
                if proveedor == "gemini":
                    datos = _llamar_gemini(modelo, sistema, contenido, esquema, perfil, max_tokens, temperatura,
                                           thinking, restante)
                elif proveedor == "groq":
                    datos = _llamar_groq(modelo, sistema, contenido, esquema, perfil, max_tokens, temperatura, restante)
                else:
                    datos = _llamar_openrouter(modelo, sistema, contenido, esquema, perfil, max_tokens, temperatura,
                                               restante)
            except _Fallo as fallo:
                log.warning("motor=%s escalon=%d/%d intento=%d codigo=%s tiempo=%.1fs fallo=%s", modelo, posicion + 1,
                            len(vivos), intento + 1, fallo.codigo, time.monotonic() - t0, fallo)
                if fallo.apagar:
                    _APAGADOS[f"{proveedor}:{modelo}"] = time.time()
                if fallo.lento:
                    _LENTOS[f"{proveedor}:{modelo}"] = time.time()
                    break  # saturado o colgado: directo al siguiente motor
                pausa = ESPERAS_RAPIDAS[min(intento, len(ESPERAS_RAPIDAS) - 1)]
                quedan_tiempo = tope is None or (time.monotonic() - inicio_escalon) + pausa < tope
                if fallo.transitorio and intento < reintentos and quedan_tiempo:
                    _avisar()
                    time.sleep(pausa)
                    continue
                break  # este escalón no responde: se pasa al siguiente
            except Exception:
                log.exception("motor=%s falló sin clasificar", modelo)
                break
            log.info("motor=%s escalon=%d/%d intento=%d tiempo=%.1fs ok", modelo, posicion + 1, len(vivos),
                     intento + 1, time.monotonic() - t0)
            if (proveedor, modelo) != escalones[0][:2]:
                _anotar_respaldo(2, modelo)
            return datos, modelo
    log.error("ningún motor respondió (perfil=%s, escalones=%d)", perfil, ultimo + 1)
    raise MotorNoDisponible()
