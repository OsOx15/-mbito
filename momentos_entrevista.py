"""
Detector de mejores momentos de una entrevista (lógica compartida por la app web y la línea de comandos).

1. Transcribe el audio con Deepgram (nova-3, español, diarización, tiempos por intervención).
2. Manda la transcripción completa a Claude (Haiku, con caché del manual) con el criterio de `reglas_editoriales.md`.
   Si Claude no responde (saldo, cuota, sobrecarga, timeout o sin clave), usa Gemini Flash con el mismo esquema.
3. Permite refinar los cortes por chat y guardar reglas nuevas en `reglas_editoriales.md`.
4. Exporta el resultado ordenado por categoría en Markdown, Word (.docx) y HTML (para Google Docs).

App web:          venv\\Scripts\\streamlit run app.py
Línea de comandos: venv\\Scripts\\python momentos_entrevista.py [audio] [--retranscribir]

Las claves van en un archivo `.env` (copiar `.env.example`).
"""

from __future__ import annotations

import argparse
import html
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv

if TYPE_CHECKING:  # solo para los tipos; en ejecución se importa bajo demanda
    import anthropic

# anthropic, requests y python-docx se importan adentro de las funciones que los usan:
# así la app arranca rápido y solo los carga cuando de verdad hacen falta.

CARPETA = Path(__file__).resolve().parent
SALIDAS = CARPETA / "resultados"
REGLAS = CARPETA / "reglas_editoriales.md"
LOGO = CARPETA / "ambito_com_curvas.png"
AUDIO_POR_DEFECTO = "prueba.mp3"

MODELO_CLAUDE = "claude-haiku-5-5"
# Respaldo si la cuenta no tiene el modelo principal (not_found_error), en este orden.
MODELOS_RESPALDO = ["claude-haiku-4-5-20251001", "claude-haiku-4-5"]
# Haiku 5.5 solo acepta razonamiento adaptativo: se regula con "effort" (low = piensa poco).
ESFUERZO_RAZONAMIENTO = "medium"
# Haiku 4.5 (respaldo) solo acepta presupuesto fijo de tokens de razonamiento.
PRESUPUESTO_RAZONAMIENTO = 2500
# USD por millón de tokens (escritura de caché 5 min = 1,25x; lectura = 0,1x de la entrada).
# Haiku 5.5 cobra la tarifa alta si el prompt pasa los 100.000 tokens.
PRECIOS_USD_MTOK = {
    "claude-haiku-5-5": {"entrada": 0.10, "salida": 0.50},
    "claude-haiku-5-5>100k": {"entrada": 0.50, "salida": 2.50},
    "claude-haiku-4-5": {"entrada": 1.00, "salida": 5.00},
}
# Respaldo gratuito: si Claude no responde (sin saldo, límite 429, sobrecarga, timeout o sin
# ANTHROPIC_API_KEY), el mismo pedido va a Gemini Flash con GEMINI_API_KEY y el mismo esquema JSON.
MODELO_GEMINI = "gemini-flash-latest"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MOTOR_AUTO, MOTOR_GEMINI = "auto", "gemini"  # auto = Claude principal + respaldo Gemini
DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
DEEPGRAM_PARAMS = {
    "model": "nova-3",
    "language": "es",
    "diarize": "true",
    "punctuate": "true",
    "smart_format": "true",
    "utterances": "true",
}

CATEGORIAS = [
    "Ganchos virales",
    "Anécdotas fuertes",
    "Reflexiones profundas",
    "Títulos/Polémicas",
]
LIMITE_GANCHO_POR_DEFECTO = 45

# Paleta Ámbito
AZUL_INSTITUCIONAL = "022AAA"
AZUL_EDITORIAL = "0088CD"
ROJO_AVISO = "C0392B"

TIPOS_AUDIO = {
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".mp4": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".flac": "audio/flac",
}


# ---------------------------------------------------------------- utilidades

def tc(segundos: float) -> str:
    """Segundos -> HH:MM:SS.cc"""
    segundos = max(0.0, float(segundos))
    h = int(segundos // 3600)
    m = int(segundos % 3600 // 60)
    s = segundos % 60
    return f"{h:02d}:{m:02d}:{s:05.2f}"


def palabras(texto: str) -> list[str]:
    texto = unicodedata.normalize("NFKD", texto.lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", " ", texto).split()


def frase_en_texto(frase: str, texto_palabras: list[str]) -> bool:
    """¿La frase aparece literal (sin contar mayúsculas, tildes ni puntuación)?"""
    objetivo = palabras(frase)
    if not objetivo:
        return False
    n = len(objetivo)
    return any(texto_palabras[i:i + n] == objetivo for i in range(len(texto_palabras) - n + 1))


def buscar_audio(nombre: str) -> Path:
    """Busca el audio en la carpeta, tolerando mayúsculas y extensión duplicada
    (ej. `prueba.mp3.MP3`)."""
    exacto = CARPETA / nombre
    if exacto.is_file():
        return exacto
    base = nombre.lower()
    candidatos = [
        p for p in CARPETA.iterdir()
        if p.is_file() and (p.name.lower() == base or p.name.lower().startswith(base + "."))
    ]
    if not candidatos:
        sys.exit(f"No encontré '{nombre}' dentro de {CARPETA}")
    return sorted(candidatos)[0]


# ---------------------------------------------------------------- reglas editoriales

# Con DATABASE_URL (PostgreSQL de Neon / Supabase) las reglas viven en la tabla `reglas_editoriales`:
# cada guardado agrega una versión nueva y se lee la última, así queda el historial completo.
# Sin DATABASE_URL se usa el archivo reglas_editoriales.md (pruebas locales).

_TABLA = """
CREATE TABLE IF NOT EXISTS reglas_editoriales (
    id        SERIAL PRIMARY KEY,
    contenido TEXT NOT NULL,
    origen    TEXT NOT NULL DEFAULT '',
    creado    TIMESTAMPTZ NOT NULL DEFAULT now()
)"""
_TTL_REGLAS = 300  # segundos (guardar_reglas actualiza la memoria al instante)
_cache_reglas: dict = {"texto": None, "hasta": 0.0}
_tabla_lista = False


def usa_base_de_datos() -> bool:
    return bool(os.getenv("DATABASE_URL", "").strip())


def _url_base() -> str:
    url = os.environ["DATABASE_URL"].strip()
    if url.startswith("postgres://"):  # algunos proveedores usan el prefijo viejo
        url = "postgresql://" + url[len("postgres://"):]
    return url


def _conectar():
    """Conexión suelta (compatibilidad). Para uso normal: conexion() / con_reintento()."""
    import psycopg2  # solo hace falta si hay base de datos

    return psycopg2.connect(_url_base(), connect_timeout=8)  # si Neon está despertando, no frena más de 8 s


_pool = None
_candado_pool = threading.Lock()
_ultimo_uso: dict[int, float] = {}  # id(conexión) -> instante en que volvió al pool
_OCIOSA_S = 20.0  # una conexión que descansó más que esto se prueba antes de usarla


def _obtener_pool():
    global _pool
    with _candado_pool:
        if _pool is None:
            from psycopg2.pool import ThreadedConnectionPool  # import perezoso

            _pool = ThreadedConnectionPool(1, 5, _url_base(), connect_timeout=8, keepalives=1,
                                           keepalives_idle=30, keepalives_interval=10, keepalives_count=3)
        return _pool


def _tomar(pool):
    """Una conexión viva del pool: descarta las cerradas y prueba (SELECT 1) las que estuvieron ociosas."""
    for _ in range(6):
        con = pool.getconn()
        viva = not con.closed
        if viva and time.monotonic() - _ultimo_uso.get(id(con), time.monotonic()) > _OCIOSA_S:
            try:
                with con.cursor() as cur:
                    cur.execute("SELECT 1")
                con.rollback()
            except Exception:
                viva = False
        if viva:
            return con
        _ultimo_uso.pop(id(con), None)
        pool.putconn(con, close=True)
    return pool.getconn()


@contextmanager
def conexion():
    """Conexión del pool para una transacción: commit al salir bien, rollback si falla; la conexión vuelve
    al pool (o se descarta si se cortó). Para reintentar una vez si Neon cortó la conexión: con_reintento()."""
    import psycopg2

    pool = _obtener_pool()
    con = _tomar(pool)
    muerta = False
    try:
        with con:  # commit / rollback
            yield con
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        muerta = True
        raise
    finally:
        muerta = muerta or bool(con.closed)
        if muerta:
            _ultimo_uso.pop(id(con), None)
        else:
            _ultimo_uso[id(con)] = time.monotonic()
        try:
            pool.putconn(con, close=muerta)
        except Exception:
            pass


def con_reintento(trabajo):
    """Corre trabajo(con) en una transacción; si la conexión estaba muerta (Neon suspendido), reintenta UNA vez."""
    import psycopg2

    try:
        with conexion() as con:
            return trabajo(con)
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        with conexion() as con:
            return trabajo(con)


def _preparar_tabla(cur) -> None:
    """Crea la tabla si no existe y la inicializa con reglas_editoriales.md la primera vez."""
    global _tabla_lista
    if _tabla_lista:
        return
    cur.execute(_TABLA)
    cur.execute("SELECT EXISTS (SELECT 1 FROM reglas_editoriales)")
    if not cur.fetchone()[0] and REGLAS.exists():
        cur.execute("INSERT INTO reglas_editoriales (contenido, origen) VALUES (%s, %s)",
                    (REGLAS.read_text(encoding="utf-8"), "inicial (reglas_editoriales.md)"))
    _tabla_lista = True


def _leer_archivo() -> str:
    return REGLAS.read_text(encoding="utf-8") if REGLAS.exists() else ""


def leer_reglas() -> str:
    """Última versión de las reglas (base de datos, o el archivo como respaldo)."""
    if not usa_base_de_datos():
        return _leer_archivo()
    ahora = time.monotonic()
    if _cache_reglas["texto"] is not None and ahora < _cache_reglas["hasta"]:
        return _cache_reglas["texto"]
    try:
        def _leer(con):
            with con.cursor() as cur:
                _preparar_tabla(cur)
                cur.execute("SELECT contenido FROM reglas_editoriales ORDER BY id DESC LIMIT 1")
                return cur.fetchone()

        fila = con_reintento(_leer)
        texto = fila[0] if fila else _leer_archivo()
    except Exception as error:  # sin conexión: no se frena el análisis
        print(f"Aviso: no pude leer las reglas de la base de datos ({error}); uso reglas_editoriales.md")
        return _leer_archivo()
    _cache_reglas.update(texto=texto, hasta=ahora + _TTL_REGLAS)
    return texto


def guardar_reglas(texto: str, origen: str = "chat") -> str:
    """Guarda una versión nueva de las reglas y devuelve dónde quedó guardada.

    Con base de datos se agrega una fila (las anteriores quedan como historial) y un error se
    informa en vez de caer al archivo, para no perder la regla sin avisar. Sin base de datos se
    reemplaza reglas_editoriales.md y se guarda una copia de la versión anterior.
    """
    texto = texto.strip() + "\n"
    if usa_base_de_datos():
        def _escribir(con):
            with con.cursor() as cur:
                _preparar_tabla(cur)
                cur.execute("INSERT INTO reglas_editoriales (contenido, origen) VALUES (%s, %s)", (texto, origen))

        con_reintento(_escribir)
        _cache_reglas.update(texto=None, hasta=0.0)  # se relee en la próxima lectura
        return "la base de datos"
    if REGLAS.exists():
        carpeta = SALIDAS / "reglas_anteriores"
        carpeta.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REGLAS, carpeta / f"reglas_{datetime.now():%Y%m%d_%H%M%S}.md")
    REGLAS.write_text(texto, encoding="utf-8")
    return "reglas_editoriales.md"


def limite_gancho(reglas: str | None = None) -> int:
    """Duración máxima de los ganchos según las reglas ("Duración máxima: N segundos")."""
    reglas = leer_reglas() if reglas is None else reglas
    m = re.search(r"Duraci[oó]n m[aá]xima[^0-9\n]{0,20}(\d+)\s*s", reglas, re.I)
    return int(m.group(1)) if m else LIMITE_GANCHO_POR_DEFECTO


# ---------------------------------------------------------------- Deepgram

def transcribir(audio: Path, api_key: str) -> dict:
    import requests

    tipo = TIPOS_AUDIO.get(audio.suffix.lower(), "audio/mpeg")
    print(f"Transcribiendo {audio.name} con Deepgram nova-3...")
    with audio.open("rb") as f:
        r = requests.post(
            DEEPGRAM_URL,
            params=DEEPGRAM_PARAMS,
            headers={"Authorization": f"Token {api_key}", "Content-Type": tipo},
            data=f,
            timeout=(30, 1800),
        )
    if r.status_code != 200:
        raise RuntimeError(f"Deepgram respondió {r.status_code}: {r.text[:500]}")
    return r.json()


def intervenciones(respuesta: dict) -> list[dict]:
    """Cada utterance de Deepgram con su hablante y sus tiempos (sin unirlas, para que
    Claude tenga timecodes finos dentro de cada respuesta larga)."""
    utts = respuesta.get("results", {}).get("utterances") or []
    if not utts:
        raise RuntimeError("Deepgram no devolvió intervenciones (¿el audio tiene voz?).")
    return [
        {"hablante": int(u.get("speaker", 0)), "inicio": u["start"], "fin": u["end"],
         "texto": u["transcript"].strip()}
        for u in utts if (u.get("transcript") or "").strip()
    ]


def transcripcion_como_texto(bloques: list[dict]) -> str:
    return "\n".join(
        f"[{tc(b['inicio'])} - {tc(b['fin'])}] Hablante {b['hablante'] + 1}: {b['texto']}"
        for b in bloques
    )


def _mmss(segundos: float) -> str:
    s = int(max(0.0, segundos))
    return f"{s // 60:02d}:{s % 60:02d}"


def transcripcion_compacta(bloques: list[dict]) -> str:
    """Versión liviana para Claude: `N [MM:SS] H1: texto`, una intervención por línea.
    N es el número de línea con el que Claude marca los cortes; los tiempos exactos y el texto
    completo se reconstruyen después en Python desde `bloques`."""
    return "\n".join(
        f"{i} [{_mmss(b['inicio'])}] H{b['hablante'] + 1}: {' '.join(b['texto'].split())}"
        for i, b in enumerate(bloques)
    )


def _primeras(texto: str, n: int = 12) -> str:
    p = texto.split()
    return " ".join(p[:n]) + (" …" if len(p) > n else "")


def _ultimas(texto: str, n: int = 12) -> str:
    p = texto.split()
    return ("… " if len(p) > n else "") + " ".join(p[-n:])


def completar_cortes(cortes: list[dict], bloques: list[dict]) -> list[dict]:
    """Agrega a cada corte de Claude (que solo trae líneas, título y por qué) los tiempos exactos,
    el hablante, el texto completo y las frases de inicio y cierre, sacados de la transcripción."""
    ultimo = len(bloques) - 1
    for c in cortes:
        a = min(max(int(c["linea_inicio"]), 0), ultimo)
        b = min(max(int(c["linea_fin"]), 0), ultimo)
        if b < a:
            a, b = b, a
        c["linea_inicio"], c["linea_fin"] = a, b
        tramo = bloques[a:b + 1]
        texto = " ".join(" ".join(x["texto"].split()) for x in tramo)
        voces = [x["hablante"] for x in tramo]
        c["inicio_seg"] = round(tramo[0]["inicio"], 2)
        c["fin_seg"] = round(tramo[-1]["fin"], 2)
        c["hablante"] = f"Hablante {max(set(voces), key=voces.count) + 1}"
        c["texto"] = texto
        c["frase_inicio"] = _primeras(texto)
        c["frase_fin"] = _ultimas(texto)
    return cortes


def _linea_en(segundo: float, bloques: list[dict]) -> int:
    """Línea de la transcripción que contiene ese segundo (para cortes guardados con el formato viejo)."""
    for i, b in enumerate(bloques):
        if segundo < b["fin"]:
            return i
    return len(bloques) - 1


# ---------------------------------------------------------------- Claude

SISTEMA_BASE = """Sos editor/a periodístico/a de un medio argentino que produce reels y clips verticales \
a partir de entrevistas largas. Tu trabajo es leer la transcripción completa y elegir los mejores \
momentos para recortar, siguiendo las reglas editoriales del medio que figuran más abajo.

Reglas técnicas (siempre valen):
- Categorías: usá exactamente estos nombres: {categorias}.
- La transcripción viene una intervención por línea: `N [MM:SS] H1: texto` (N = número de línea, \
MM:SS = minuto en que arranca, H1/H2… = hablante).
- Cada corte se marca SOLO con "linea_inicio" y "linea_fin" (números N de la transcripción, ambos \
incluidos). No copies texto de la transcripción: el texto y los tiempos exactos se arman solos a \
partir de esas líneas.
- Respetá la duración máxima que las reglas editoriales fijen para cada categoría: medila con los \
MM:SS de la línea de inicio y de la línea siguiente a la de fin.
- Un corte NUNCA arranca con la pregunta o intervención del periodista/conductor: "linea_inicio" es la línea donde empieza a hablar el entrevistado. Tampoco termina con una pregunta del periodista.
- Las líneas a veces parten una oración: elegí una "linea_inicio" que empiece una oración y una \
"linea_fin" que la cierre, para que el corte no arranque ni termine a mitad de frase.
- "titulo": titular corto. "por_que": una oración. Si la entrevista dice quién es cada hablante, \
contalo en el resumen.

<reglas_editoriales>
{reglas}
</reglas_editoriales>"""

SISTEMA_REFINAR = """

Ahora trabajás en modo refinamiento junto a la editora. Recibís la transcripción, los cortes actuales \
(numerados) y un pedido. Devolvé:
- "cortes": la lista COMPLETA actualizada, no solo los cambiados. Los cortes que el pedido no toca \
quedan idénticos (mismas líneas y textos). "Corte N" se refiere al número de la lista actual. Si \
acortás o alargás un corte, cambiá linea_inicio y linea_fin.
- "resumen": el mismo de antes, salvo que el pedido lo cambie.
- "respuesta": una a tres oraciones para la editora con lo que hiciste, o por qué no se pudo.
- "reglas_actualizadas": SOLO si el pedido pide guardar algo de forma permanente ("recordá para \
siempre", "de ahora en más", "guardá como regla", "siempre", "nunca"…): el texto COMPLETO nuevo de \
reglas_editoriales.md. Conservá todo lo que ya tenía; si la regla nueva cambia un valor existente, \
actualizá ese valor en su lugar (por ejemplo la línea "Duración máxima: N segundos" de la categoría), \
y anotala además como viñeta en "## Reglas aprendidas" con la fecha {hoy}. Si el pedido no pide \
guardar nada, devolvé "" (cadena vacía).
- Si guardás una regla que afecta a los cortes actuales, aplicala también a los cortes."""

ITEM_CORTE = {
    "type": "object",
    "properties": {
        "categoria": {"type": "string", "enum": CATEGORIAS},
        "titulo": {"type": "string"},
        "linea_inicio": {"type": "integer"},
        "linea_fin": {"type": "integer"},
        "por_que": {"type": "string"},
    },
    "required": ["categoria", "titulo", "linea_inicio", "linea_fin", "por_que"],
    "additionalProperties": False,
}

ESQUEMA = {
    "type": "object",
    "properties": {
        "resumen": {
            "type": "string",
            "description": "Dos o tres oraciones sobre de qué trata la entrevista y quiénes hablan.",
        },
        "cortes": {"type": "array", "items": ITEM_CORTE},
    },
    "required": ["resumen", "cortes"],
    "additionalProperties": False,
}

ESQUEMA_REFINAR = {
    "type": "object",
    "properties": {
        "respuesta": {"type": "string"},
        "resumen": {"type": "string"},
        "cortes": {"type": "array", "items": ITEM_CORTE},
        "reglas_actualizadas": {"type": "string"},
    },
    "required": ["respuesta", "resumen", "cortes", "reglas_actualizadas"],
    "additionalProperties": False,
}


def sistema() -> str:
    return SISTEMA_BASE.format(
        categorias=", ".join(f'"{c}"' for c in CATEGORIAS),
        reglas=leer_reglas().strip() or "(sin reglas adicionales)",
    )


def sistema_bloques(extra: str = "") -> list[dict]:
    """Instrucciones + manual editorial como bloque fijo con caché. Lo variable (modo
    refinamiento, con la fecha del día) va en un bloque aparte, después del punto de caché."""
    bloques = [{"type": "text", "text": sistema(), "cache_control": {"type": "ephemeral"}}]
    if extra:
        bloques.append({"type": "text", "text": extra})
    return bloques


def costo_usd(uso, modelo: str) -> float:
    escritura = uso.cache_creation_input_tokens or 0
    lectura = uso.cache_read_input_tokens or 0
    clave = "claude-haiku-5-5" if modelo.startswith("claude-haiku-5-5") else "claude-haiku-4-5"
    if clave == "claude-haiku-5-5" and uso.input_tokens + escritura + lectura > 100_000:
        clave += ">100k"
    p = PRECIOS_USD_MTOK[clave]
    return (
        uso.input_tokens * p["entrada"]
        + escritura * p["entrada"] * 1.25
        + lectura * p["entrada"] * 0.10
        + uso.output_tokens * p["salida"]
    ) / 1_000_000


def _razonamiento(modelo: str, esquema: dict) -> dict:
    formato = {"format": {"type": "json_schema", "schema": esquema}}
    if modelo.startswith("claude-haiku-4-5"):
        return {"thinking": {"type": "enabled", "budget_tokens": PRESUPUESTO_RAZONAMIENTO},
                "output_config": formato}
    return {"thinking": {"type": "adaptive"}, "output_config": {"effort": ESFUERZO_RAZONAMIENTO, **formato}}


def _llamar(client: anthropic.Anthropic, modelo: str, system: list[dict],
            contenido: str | list[dict], esquema: dict):
    with client.messages.stream(
        model=modelo,
        max_tokens=64000,
        **_razonamiento(modelo, esquema),
        system=system,
        messages=[{"role": "user", "content": contenido}],
    ) as stream:
        return stream.get_final_message()


class SinRespuestaDeClaude(RuntimeError):
    """Claude no pudo atender el pedido por un motivo que no depende del pedido (saldo, cuota, sobrecarga,
    timeout, falta de clave): se puede pasar al respaldo."""


def _motivo_respaldo(error: Exception) -> str | None:
    """Si el error de Anthropic justifica usar el respaldo, devuelve el motivo en palabras; si no, None."""
    import anthropic

    texto = str(error).lower()
    if isinstance(error, SinRespuestaDeClaude):
        return str(error)

    def es(*nombres: str) -> bool:  # clases de error del SDK (las que existan en la versión instalada)
        clases = tuple(c for c in (getattr(anthropic, n, None) for n in nombres) if isinstance(c, type))
        return bool(clases) and isinstance(error, clases)

    if es("PaymentRequiredError", "EnforcedSpendLimitReachedError", "ContractSpendLimitReachedError",
          "LinkedOrganizationSpendLimitReachedError", "LinkedOrganizationBillingUnavailableError"):
        return "la cuenta de Claude no tiene saldo o llegó a su límite de gasto"
    if es("OverloadedError", "ServiceUnavailableError"):
        return "Claude está sobrecargado"
    if es("DeadlineExceededError", "RequestTimeoutError", "GatewayTimeoutError"):
        return "Claude tardó demasiado (timeout)"
    if isinstance(error, anthropic.APITimeoutError):
        return "Claude tardó demasiado (timeout)"
    if isinstance(error, anthropic.APIConnectionError):
        return "no se pudo conectar con Claude"
    if isinstance(error, anthropic.RateLimitError):
        return "Claude llegó al límite de uso (429)"
    if "credit balance" in texto or "billing" in texto or "spend limit" in texto:
        return "la cuenta de Claude no tiene saldo"
    if "overloaded" in texto:
        return "Claude está sobrecargado"
    if isinstance(error, anthropic.APIStatusError) and (error.status_code in (402, 429, 529)
                                                        or error.status_code >= 500):
        return f"Claude devolvió un error temporal ({error.status_code})"
    return None


def _esquema_gemini(esquema):
    """El esquema JSON de Claude en el formato de Gemini (sin additionalProperties, tipos en mayúscula)."""
    if isinstance(esquema, dict):
        salida = {}
        for k, v in esquema.items():
            if k == "additionalProperties":
                continue
            salida[k] = v.upper() if k == "type" and isinstance(v, str) else _esquema_gemini(v)
        return salida
    if isinstance(esquema, list):
        return [_esquema_gemini(v) for v in esquema]
    return esquema


def _texto_de(bloques: str | list[dict]) -> str:
    if isinstance(bloques, str):
        return bloques
    return "\n\n".join(b.get("text", "") for b in bloques if b.get("type") == "text")


def _pedir_json_gemini(system: list[dict], contenido: str | list[dict], esquema: dict) -> dict:
    """Mismo pedido y mismo esquema que a Claude, a Gemini Flash. requests se carga recién acá."""
    import requests

    clave = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
    if not clave:
        raise RuntimeError("Falta configurar GEMINI_API_KEY para usar Gemini.")
    cuerpo = {
        "systemInstruction": {"parts": [{"text": _texto_de(system)}]},
        "contents": [{"role": "user", "parts": [{"text": _texto_de(contenido)}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": _esquema_gemini(esquema),
                             "maxOutputTokens": 32768},
    }
    for intento in range(4):  # 429/5xx de Gemini suelen ser picos de demanda: se reintenta con pausa
        try:
            r = requests.post(GEMINI_URL.format(MODELO_GEMINI), json=cuerpo, headers={"x-goog-api-key": clave},
                              timeout=300)
        except requests.RequestException as e:
            raise RuntimeError(f"No se pudo conectar con Gemini ({e.__class__.__name__}).") from e
        if r.status_code not in (429, 500, 502, 503, 504) or intento == 3:
            break
        print(f"  Gemini respondió {r.status_code}: reintento en {3 * 2 ** intento} s", flush=True)
        time.sleep(3 * 2 ** intento)
    if r.status_code != 200:
        try:
            detalle = r.json().get("error", {}).get("message", "")
        except ValueError:
            detalle = r.text[:200]
        raise RuntimeError(f"Gemini devolvió un error ({r.status_code}): {detalle[:200]}")
    datos = r.json()
    candidato = (datos.get("candidates") or [{}])[0]
    if candidato.get("finishReason") == "MAX_TOKENS":
        raise RuntimeError("La respuesta de Gemini se cortó por largo.")
    texto = "".join(p.get("text", "") for p in candidato.get("content", {}).get("parts", []) if not p.get("thought"))
    if not texto:
        raise RuntimeError(f"Gemini no devolvió texto ({candidato.get('finishReason', 'sin motivo')}).")
    uso = datos.get("usageMetadata", {})
    print(f"  [consumo Gemini] modelo={datos.get('modelVersion', MODELO_GEMINI)} "
          f"input_tokens={uso.get('promptTokenCount', 0)} output_tokens={uso.get('candidatesTokenCount', 0)} "
          f"thinking_tokens={uso.get('thoughtsTokenCount', 0)}", flush=True)
    return json.loads(texto)


def _pedir_json(client: anthropic.Anthropic | None, system: list[dict], contenido: str | list[dict],
                esquema: dict, motor: str = MOTOR_AUTO, info: dict | None = None) -> dict:
    """Claude primero; si no puede atender (saldo, cuota, sobrecarga, timeout, sin clave), Gemini Flash.
    Con motor="gemini" va directo a Gemini (modo pruebas, sin gastar Claude). En `info` deja
    {"motor": "claude" | "gemini", "motivo": ...} para avisar en pantalla."""
    info = info if info is not None else {}
    if motor == MOTOR_GEMINI:
        info.update(motor="gemini", motivo="modo pruebas elegido a mano")
        return _pedir_json_gemini(system, contenido, esquema)
    try:
        if client is None:
            raise SinRespuestaDeClaude("falta ANTHROPIC_API_KEY")
        resultado = _pedir_json_claude(client, system, contenido, esquema)
        info.update(motor="claude", motivo="")
        return resultado
    except Exception as error:
        motivo = _motivo_respaldo(error)
        if motivo is None or not os.getenv("GEMINI_API_KEY", "").strip():
            raise
        print(f"  Claude no respondió ({motivo}): uso el respaldo {MODELO_GEMINI}", flush=True)
        info.update(motor="gemini", motivo=motivo)
        return _pedir_json_gemini(system, contenido, esquema)


def _pedir_json_claude(client: anthropic.Anthropic, system: list[dict], contenido: str | list[dict],
                       esquema: dict) -> dict:
    import anthropic

    global MODELO_CLAUDE
    while True:
        try:
            respuesta = _llamar(client, MODELO_CLAUDE, system, contenido, esquema)
            break
        except anthropic.NotFoundError:
            if not MODELOS_RESPALDO:
                raise
            siguiente = MODELOS_RESPALDO.pop(0)
            print(f"  {MODELO_CLAUDE} no disponible en la cuenta; uso {siguiente}")
            MODELO_CLAUDE = siguiente

    uso = respuesta.usage
    print(
        f"  [consumo Claude] modelo={respuesta.model} "
        f"input_tokens={uso.input_tokens} "
        f"cache_read_input_tokens={uso.cache_read_input_tokens or 0} "
        f"cache_creation_input_tokens={uso.cache_creation_input_tokens or 0} "
        f"output_tokens={uso.output_tokens} "
        f"costo_estimado_usd={costo_usd(uso, respuesta.model):.4f}",
        flush=True,
    )

    if respuesta.stop_reason == "refusal":
        raise RuntimeError("Claude rechazó el pedido (stop_reason=refusal).")
    if respuesta.stop_reason == "max_tokens":
        raise RuntimeError("La respuesta de Claude se cortó por largo (max_tokens).")
    texto = next((b.text for b in respuesta.content if b.type == "text"), None)
    if not texto:
        raise RuntimeError("Claude no devolvió texto.")
    return json.loads(texto)


def analizar(bloques: list[dict], client: anthropic.Anthropic | None, motor: str = MOTOR_AUTO,
             info: dict | None = None) -> dict:
    """Manda la transcripción compacta; Claude devuelve solo líneas + título + por qué y el resto
    (tiempos, hablante, texto, frases) se completa acá. `motor` e `info`: ver _pedir_json."""
    print(f"Analizando la entrevista con {MODELO_GEMINI if motor == MOTOR_GEMINI else MODELO_CLAUDE}...")
    resultado = _pedir_json(
        client,
        sistema_bloques(),
        "Transcripción completa de la entrevista:\n\n"
        f"<transcripcion>\n{transcripcion_compacta(bloques)}\n</transcripcion>\n\n"
        "Detectá los mejores momentos según las categorías.",
        ESQUEMA,
        motor,
        info,
    )
    completar_cortes(resultado["cortes"], bloques)
    return resultado


def _cortes_para_prompt(resultado: dict, bloques: list[dict]) -> list[dict]:
    salida = []
    for i, c in enumerate(resultado["cortes"], 1):
        if "linea_inicio" not in c:  # análisis guardado antes del formato por líneas
            c["linea_inicio"] = _linea_en(c["inicio_seg"], bloques)
            c["linea_fin"] = _linea_en(max(c["fin_seg"] - 0.01, 0), bloques)
        salida.append({"numero": c.get("numero", i)} | {k: c[k] for k in ITEM_CORTE["properties"]})
    return salida


def refinar(instruccion: str, bloques: list[dict], resultado: dict,
            historial: list[dict], client: anthropic.Anthropic | None, motor: str = MOTOR_AUTO,
            info: dict | None = None) -> dict:
    """Aplica un pedido de la editora. Devuelve {respuesta, resumen, cortes, reglas_actualizadas}."""
    print(f"Refinando: {instruccion}")
    transcripcion = transcripcion_compacta(bloques)
    charla = "\n".join(
        f"{'Editora' if m['rol'] == 'user' else 'Vos'}: {m['texto']}" for m in historial[-12:]
    ) or "(sin mensajes previos)"
    # La transcripción se repite idéntica en cada pedido del chat: va en su propio bloque con
    # caché, así los refinamientos seguidos la leen a 0,1x en lugar de pagarla entera.
    transcripcion_bloque = {
        "type": "text",
        "text": f"<transcripcion>\n{transcripcion}\n</transcripcion>",
        "cache_control": {"type": "ephemeral"},
    }
    resto = (
        f"<resumen_actual>\n{resultado['resumen']}\n</resumen_actual>\n\n"
        "<cortes_actuales>\n"
        f"{json.dumps(_cortes_para_prompt(resultado, bloques), ensure_ascii=False, separators=(',', ':'))}\n"
        "</cortes_actuales>\n\n"
        f"<conversacion_previa>\n{charla}\n</conversacion_previa>\n\n"
        f"<pedido>\n{instruccion}\n</pedido>"
    )
    system = sistema_bloques(SISTEMA_REFINAR.format(hoy=f"{datetime.now():%d/%m/%Y}"))
    contenido = [transcripcion_bloque, {"type": "text", "text": resto}]
    r = _pedir_json(client, system, contenido, ESQUEMA_REFINAR, motor, info)
    completar_cortes(r["cortes"], bloques)
    return r


def revisar(cortes: list[dict], bloques: list[dict]) -> None:
    """Ordena por categoría, numera y agrega avisos: frases no encontradas textualmente,
    ganchos largos, tiempos fuera de rango."""
    cortes.sort(key=lambda c: CATEGORIAS.index(c["categoria"]))
    texto_palabras = palabras(" ".join(b["texto"] for b in bloques))
    duracion = bloques[-1]["fin"] if bloques else 0
    limite = limite_gancho()
    for i, c in enumerate(cortes, 1):
        c["numero"] = i
        avisos = []
        if not frase_en_texto(c["frase_inicio"], texto_palabras):
            avisos.append("la frase de inicio no aparece textual en la transcripción")
        if not frase_en_texto(c["frase_fin"], texto_palabras):
            avisos.append("la frase de cierre no aparece textual en la transcripción")
        largo = c["fin_seg"] - c["inicio_seg"]
        if largo <= 0 or c["fin_seg"] > duracion + 1:
            avisos.append("timecodes fuera de rango")
        if c["categoria"] == "Ganchos virales" and largo > limite:
            avisos.append(f"dura {largo:.0f} s (más de {limite} s)")
        c["avisos"] = avisos


# ---------------------------------------------------------------- salida

def por_categoria(cortes: list[dict]) -> dict[str, list[dict]]:
    return {cat: [c for c in cortes if c["categoria"] == cat] for cat in CATEGORIAS}


def _num(c: dict, i: int) -> int:
    return c.get("numero", i)


def escribir_md(destino: Path, nombre_audio: str, resultado: dict) -> None:
    destino.write_text(generar_md(nombre_audio, resultado), encoding="utf-8")


def generar_md(nombre_audio: str, resultado: dict) -> str:
    lineas = [
        f"# Mejores momentos: {Path(nombre_audio).name.split('.')[0]}",
        "",
        f"_Audio: `{nombre_audio}` · {datetime.now():%d/%m/%Y %H:%M}_",
        "",
        resultado["resumen"],
        "",
    ]
    for cat, cortes in por_categoria(resultado["cortes"]).items():
        lineas += [f"## {cat} ({len(cortes)})", ""]
        if not cortes:
            lineas += ["_Sin cortes en esta categoría._", ""]
        for i, c in enumerate(cortes, 1):
            dur = c["fin_seg"] - c["inicio_seg"]
            lineas += [
                f"### {_num(c, i)}. {c['titulo']}",
                "",
                f"- **Timecode:** `{tc(c['inicio_seg'])}` → `{tc(c['fin_seg'])}` ({dur:.0f} s)",
                f"- **Habla:** {c['hablante']}",
                f"- **Arranca con:** «{c['frase_inicio']}»",
                f"- **Termina con:** «{c['frase_fin']}»",
                f"- **Por qué sirve:** {c['por_que']}",
            ]
            for a in c.get("avisos", []):
                lineas.append(f"- ⚠ **Revisar:** {a}")
            lineas.append("")
    return "\n".join(lineas)


def escribir_docx(destino: Path | io.BytesIO, nombre_audio: str, resultado: dict) -> None:
    """Word con el logo de Ámbito en el encabezado y la paleta institucional."""
    from docx import Document
    from docx.shared import Cm, Pt, RGBColor

    azul = RGBColor.from_string(AZUL_INSTITUCIONAL)
    azul_ed = RGBColor.from_string(AZUL_EDITORIAL)

    doc = Document()
    estilo = doc.styles["Normal"]
    estilo.font.name = "Calibri"
    estilo.font.size = Pt(11)

    if LOGO.exists():
        encabezado = doc.sections[0].header.paragraphs[0]
        encabezado.add_run().add_picture(str(LOGO), width=Cm(3.6))

    def titulo(texto: str, nivel: int, color: RGBColor, serif: bool = False):
        h = doc.add_heading(level=nivel)
        r = h.add_run(texto)
        r.font.color.rgb = color
        if serif:
            r.font.name = "Georgia"
        return h

    titulo(f"Mejores momentos: {Path(nombre_audio).name.split('.')[0]}", 0, azul, serif=True)
    meta = doc.add_paragraph().add_run(f"Audio: {nombre_audio} · {datetime.now():%d/%m/%Y %H:%M}")
    meta.italic = True
    doc.add_paragraph(resultado["resumen"])

    def campo(etiqueta: str, valor: str, color: RGBColor | None = None) -> None:
        p = doc.add_paragraph(style="List Bullet")
        r = p.add_run(f"{etiqueta}: ")
        r.bold = True
        if color:
            r.font.color.rgb = color
        p.add_run(valor)

    for cat, cortes in por_categoria(resultado["cortes"]).items():
        titulo(f"{cat} ({len(cortes)})", 1, azul_ed)
        if not cortes:
            doc.add_paragraph().add_run("Sin cortes en esta categoría.").italic = True
        for i, c in enumerate(cortes, 1):
            dur = c["fin_seg"] - c["inicio_seg"]
            titulo(f"{_num(c, i)}. {c['titulo']}", 2, azul, serif=True)
            campo("Timecode", f"{tc(c['inicio_seg'])} → {tc(c['fin_seg'])} ({dur:.0f} s)", azul_ed)
            campo("Habla", c["hablante"])
            campo("Arranca con", f"«{c['frase_inicio']}»")
            campo("Termina con", f"«{c['frase_fin']}»")
            campo("Por qué sirve", c["por_que"])
            for a in c.get("avisos", []):
                campo("Revisar", a, RGBColor.from_string(ROJO_AVISO))
    doc.save(destino)


def docx_en_bytes(nombre_audio: str, resultado: dict) -> bytes:
    buffer = io.BytesIO()
    escribir_docx(buffer, nombre_audio, resultado)
    return buffer.getvalue()


def generar_html(nombre_audio: str, resultado: dict) -> str:
    """HTML simple (títulos + viñetas) que Google Docs pega con formato."""
    e = html.escape
    partes = [
        f'<h1 style="color:#{AZUL_INSTITUCIONAL};font-family:Georgia,serif">'
        f"Mejores momentos: {e(Path(nombre_audio).name.split('.')[0])}</h1>",
        f"<p><i>Audio: {e(nombre_audio)} · {datetime.now():%d/%m/%Y %H:%M}</i></p>",
        f"<p>{e(resultado['resumen'])}</p>",
    ]
    for cat, cortes in por_categoria(resultado["cortes"]).items():
        partes.append(f'<h2 style="color:#{AZUL_EDITORIAL}">{e(cat)} ({len(cortes)})</h2>')
        if not cortes:
            partes.append("<p><i>Sin cortes en esta categoría.</i></p>")
        for i, c in enumerate(cortes, 1):
            dur = c["fin_seg"] - c["inicio_seg"]
            partes.append(
                f'<h3 style="color:#{AZUL_INSTITUCIONAL};font-family:Georgia,serif">'
                f"{_num(c, i)}. {e(c['titulo'])}</h3><ul>"
                f"<li><b>Timecode:</b> {tc(c['inicio_seg'])} → {tc(c['fin_seg'])} ({dur:.0f} s)</li>"
                f"<li><b>Habla:</b> {e(c['hablante'])}</li>"
                f"<li><b>Arranca con:</b> «{e(c['frase_inicio'])}»</li>"
                f"<li><b>Termina con:</b> «{e(c['frase_fin'])}»</li>"
                f"<li><b>Por qué sirve:</b> {e(c['por_que'])}</li>"
                + "".join(f'<li><b style="color:#{ROJO_AVISO}">Revisar:</b> {e(a)}</li>'
                          for a in c.get("avisos", []))
                + "</ul>"
            )
    return "\n".join(partes)


# ---------------------------------------------------------------- main (línea de comandos)

def main() -> None:
    for flujo in (sys.stdout, sys.stderr):  # la consola de Windows no siempre es UTF-8
        flujo.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Detecta los mejores momentos de una entrevista.")
    parser.add_argument("audio", nargs="?", default=AUDIO_POR_DEFECTO,
                        help=f"archivo de audio dentro de esta carpeta (por defecto {AUDIO_POR_DEFECTO})")
    parser.add_argument("--retranscribir", action="store_true",
                        help="vuelve a llamar a Deepgram aunque exista la transcripción guardada")
    args = parser.parse_args()

    load_dotenv(CARPETA / ".env")
    dg_key = os.getenv("DEEPGRAM_API_KEY")
    if not dg_key:
        sys.exit("Falta DEEPGRAM_API_KEY en el archivo .env")

    audio = buscar_audio(args.audio)
    SALIDAS.mkdir(exist_ok=True)
    base = SALIDAS / audio.name.split(".")[0]

    try:
        # 1) Transcripción (se guarda para no volver a pagarla en cada corrida)
        json_dg = base.with_name(base.name + "_deepgram.json")
        if json_dg.exists() and not args.retranscribir:
            print(f"Uso la transcripción guardada: {json_dg.name}")
            respuesta_dg = json.loads(json_dg.read_text(encoding="utf-8"))
        else:
            respuesta_dg = transcribir(audio, dg_key)
            json_dg.write_text(json.dumps(respuesta_dg, ensure_ascii=False, indent=1), encoding="utf-8")

        bloques = intervenciones(respuesta_dg)
        texto = transcripcion_como_texto(bloques)
        base.with_name(base.name + "_transcripcion.txt").write_text(texto, encoding="utf-8")
        hablantes = len({b["hablante"] for b in bloques})
        print(f"  {len(bloques)} intervenciones, {hablantes} hablante(s), {tc(bloques[-1]['fin'])} de audio")

        # 2) Análisis editorial
        import anthropic

        client = anthropic.Anthropic()  # lee ANTHROPIC_API_KEY del entorno / .env
        resultado = analizar(bloques, client)
    except RuntimeError as error:
        sys.exit(str(error))

    revisar(resultado["cortes"], bloques)
    base.with_name(base.name + "_momentos.json").write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3) Documentos
    md = base.with_name(base.name + "_momentos.md")
    docx = base.with_name(base.name + "_momentos.docx")
    escribir_md(md, audio.name, resultado)
    escribir_docx(docx, audio.name, resultado)

    total = len(resultado["cortes"])
    con_avisos = sum(1 for c in resultado["cortes"] if c["avisos"])
    print(f"\nListo: {total} cortes ({con_avisos} para revisar).")
    print(f"  {md}")
    print(f"  {docx}")


if __name__ == "__main__":
    main()
