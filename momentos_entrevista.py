"""
Detector de mejores momentos de una entrevista (lógica compartida por la app web y la línea de comandos).

1. Transcribe el audio con Deepgram (nova-3, español, diarización, tiempos por intervención).
2. Manda la transcripción completa a Gemini (gemini-3.5-flash, vía gemini_ia.py) con las reglas vivas del equipo
   y los ejemplos aprobados (memoria_ia.py).
3. Permite refinar los cortes por chat y guardar reglas nuevas.
4. Exporta el resultado ordenado por categoría en Markdown, Word (.docx) y HTML (para Google Docs).

App web:          venv\\Scripts\\streamlit run app.py
Línea de comandos: venv\\Scripts\\python momentos_entrevista.py [audio] [--retranscribir]

Las claves (DEEPGRAM_API_KEY, GEMINI_API_KEY) van en un archivo `.env` (copiar `.env.example`).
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

from dotenv import load_dotenv

# google-genai, requests y python-docx se importan adentro de las funciones que los usan:
# así la app arranca rápido y solo los carga cuando de verdad hacen falta.

CARPETA = Path(__file__).resolve().parent
SALIDAS = CARPETA / "resultados"
REGLAS = CARPETA / "reglas_editoriales.md"
LOGO = CARPETA / "ambito_com_curvas.png"
AUDIO_POR_DEFECTO = "prueba.mp3"

# URL REST de Gemini: la sigue usando Julito (mr_ambito.py). Los analistas usan el SDK (gemini_ia.py).
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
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
    ".mpeg": "audio/mpeg",
    ".mpga": "audio/mpeg",
    ".webm": "audio/webm",
    ".opus": "audio/ogg",
}
# extensión con la que se guarda el temporal según el formato real
EXT_POR_MIME = {"audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/ogg": ".ogg", "audio/wav": ".wav",
                "audio/webm": ".webm", "audio/aac": ".aac", "audio/flac": ".flac"}
_MIME_NORMAL = {"video/mpeg": "audio/mpeg", "video/mp4": "audio/mp4", "audio/mp3": "audio/mpeg",
                "audio/x-m4a": "audio/mp4", "audio/m4a": "audio/mp4", "audio/x-wav": "audio/wav",
                "audio/wave": "audio/wav", "audio/vnd.wave": "audio/wav", "video/webm": "audio/webm",
                "audio/x-aac": "audio/aac", "video/ogg": "audio/ogg", "application/ogg": "audio/ogg"}


def detect_audio_mime(cabecera: bytes, mime_declarado: str = "", nombre: str = "") -> str:
    """El formato REAL del audio según sus primeros bytes (16 alcanzan), más allá de la extensión: los audios de
    WhatsApp llegan como `.mpeg`, `.mp4` o con doble extensión (`nota.mp3.mpeg`). Si no reconoce la firma, usa el
    MIME declarado normalizado (video/mpeg → audio/mpeg, video/mp4 → audio/mp4) y, por último, la extensión."""
    c = bytes(cabecera[:16])
    if c[:3] == b"ID3" or (len(c) > 1 and c[0] == 0xFF and c[1] in (0xFB, 0xF3, 0xF2, 0xFA, 0xE3)):
        return "audio/mpeg"
    if c[4:8] == b"ftyp":  # M4A / MP4 / AAC en contenedor MPEG-4
        return "audio/mp4"
    if c[:4] == b"OggS":
        return "audio/ogg"
    if c[:4] == b"RIFF" and c[8:12] == b"WAVE":
        return "audio/wav"
    if c[:4] == b"\x1a\x45\xdf\xa3":  # EBML (WebM / Matroska)
        return "audio/webm"
    if c[:4] == b"fLaC":
        return "audio/flac"
    if len(c) > 1 and c[0] == 0xFF and c[1] in (0xF1, 0xF9):  # AAC suelto (ADTS)
        return "audio/aac"
    declarado = (mime_declarado or "").split(";")[0].strip().lower()
    declarado = _MIME_NORMAL.get(declarado, declarado)
    if declarado.startswith("audio/"):
        return declarado
    return TIPOS_AUDIO.get(Path(nombre or "").suffix.lower(), "audio/mpeg")


def nombre_limpio(nombre: str) -> str:
    """Saca las extensiones de audio repetidas (`nota.mp3.mpeg` → `nota`), para nombres de archivo y registros."""
    tallo = Path(nombre or "").name
    while Path(tallo).suffix.lower() in TIPOS_AUDIO and Path(tallo).stem:
        tallo = Path(tallo).stem
    return tallo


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

def transcribir(audio: Path, api_key: str, tipo: str | None = None) -> dict:
    """`tipo`: el Content-Type real (detect_audio_mime). Si no viene, se detecta leyendo la cabecera del archivo."""
    import requests

    if not tipo:
        with audio.open("rb") as f:
            tipo = detect_audio_mime(f.read(16), nombre=audio.name)
    print(f"Transcribiendo {nombre_limpio(audio.name)} ({tipo}) con Deepgram nova-3...")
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


GROQ_WHISPER_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_WHISPER_MODELO = "whisper-large-v3-turbo"
GROQ_TOPE_BYTES = 24 * 1024 * 1024  # la API acepta hasta 25 MB por pedido
GROQ_TRAMO_SEG = 20 * 60            # tramos de 20 min: ~4,8 MB cada uno en mono 32 kb/s


def duracion_audio(audio: Path) -> float | None:
    """Duración en segundos leyendo la salida de ffmpeg (sin ffprobe, que no viene con imageio-ffmpeg)."""
    import subprocess

    ff = _ffmpeg()
    if not ff:
        return None
    r = subprocess.run([ff, "-hide_banner", "-i", str(audio)], capture_output=True, text=True, errors="ignore")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None


def diagnostico_audio(audio: Path, tipo: str = "") -> str:
    """Datos del archivo para explicar una falla: peso, formato, duración y si hay ffmpeg."""
    partes = []
    try:
        partes.append(f"{audio.stat().st_size / 1e6:.1f} MB")
    except OSError:
        pass
    if tipo:
        partes.append(tipo)
    d = duracion_audio(audio) if audio.exists() else None
    partes.append(f"{tc(d)} de duración" if d else "duración ilegible")
    partes.append("ffmpeg disponible" if _ffmpeg() else "sin ffmpeg en el servidor")
    return " · ".join(partes)


def transcribir_groq(audio: Path, api_key: str) -> dict:
    """Respaldo de Deepgram: Whisper en Groq. El audio se pasa a mono 16 kHz 32 kb/s (una hora ≈ 14 MB) y, si igual
    supera el tope de la API, se manda en tramos de 20 min. Cada tramo temporal se borra apenas se usa.
    Devuelve la misma forma que Deepgram (results.utterances) para que el resto del flujo no cambie. Whisper no
    separa hablantes: todas las intervenciones quedan como hablante 0."""
    import subprocess
    import tempfile

    import requests

    ff = _ffmpeg()
    if not ff:
        raise RuntimeError("Whisper necesita ffmpeg para preparar el audio y el servidor no lo tiene")
    duracion = duracion_audio(audio) or 0
    tramos = [(0.0, None)]
    if duracion and duracion * 4000 > GROQ_TOPE_BYTES:  # 32 kb/s = 4000 bytes por segundo
        tramos = [(t, GROQ_TRAMO_SEG) for t in range(0, int(duracion) + 1, GROQ_TRAMO_SEG)]
    utterances = []
    for inicio, largo in tramos:
        fd, nombre = tempfile.mkstemp(suffix=".mp3", prefix="amb_whisper_")
        os.close(fd)
        tmp = Path(nombre)
        try:
            cmd = [ff, "-y", "-v", "error", "-ss", str(inicio), "-i", str(audio)]
            if largo:
                cmd += ["-t", str(largo)]
            subprocess.run(cmd + ["-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(tmp)], check=True,
                           capture_output=True, timeout=600)
            if tmp.stat().st_size < 1000:
                continue  # tramo final vacío
            with tmp.open("rb") as f:
                r = requests.post(GROQ_WHISPER_URL, headers={"Authorization": f"Bearer {api_key}"}, timeout=(30, 600),
                                  files={"file": ("audio.mp3", f, "audio/mpeg")},
                                  data={"model": GROQ_WHISPER_MODELO, "language": "es",
                                        "response_format": "verbose_json"})
            if r.status_code != 200:
                raise RuntimeError(f"Groq Whisper respondió {r.status_code}: {r.text[:300]}")
            for seg in r.json().get("segments") or []:
                texto = (seg.get("text") or "").strip()
                if texto:
                    utterances.append({"speaker": 0, "start": round(inicio + float(seg["start"]), 2),
                                       "end": round(inicio + float(seg["end"]), 2), "transcript": texto})
        finally:
            tmp.unlink(missing_ok=True)
    return {"results": {"utterances": utterances}, "motor": f"groq/{GROQ_WHISPER_MODELO}", "sin_hablantes": True}


def transcribir_con_respaldo(audio: Path, tipo: str | None = None, on_paso=None) -> dict:
    """Deepgram (con hablantes) y, si falla o no está la clave, Groq Whisper. `on_paso(texto)` avisa el cambio.
    Si fallan los dos levanta RuntimeError con el diagnóstico del archivo."""
    import logging

    errores = []
    for nombre, clave_env in (("Deepgram", "DEEPGRAM_API_KEY"), ("Groq Whisper", "GROQ_API_KEY")):
        clave = (os.getenv(clave_env) or "").strip().strip('"').strip("'")
        if not clave:
            errores.append(f"{nombre}: falta {clave_env}")
            continue
        if errores and on_paso:
            on_paso(f"Deepgram no respondió: transcribo con el respaldo ({nombre})…")
        try:
            dg = transcribir(audio, clave, tipo) if nombre == "Deepgram" else transcribir_groq(audio, clave)
            intervenciones(dg)  # valida que haya voz antes de darlo por bueno
            dg.setdefault("motor", "deepgram/nova-3")
            return dg
        except Exception as error:  # noqa: BLE001 - se prueba el siguiente; el detalle va al registro
            logging.warning("transcripción con %s falló: %s", nombre, str(error)[:300])
            errores.append(f"{nombre}: {str(error)[:160]}")
    raise RuntimeError("No se pudo transcribir con ningún servicio (" + "; ".join(errores) + "). Archivo: "
                       + diagnostico_audio(audio, tipo or ""))


# ---------------------------------------------------------------- fragmentos para escuchar en cada tarjeta
# El audio completo no queda en el servidor: solo se guarda un recorte chico (AAC mono 64 kb/s) de cada corte.
# El nombre lleva los tiempos, así un corte que cambia de tiempos (por el chat) no reproduce el tramo viejo.

def ruta_fragmento(base: Path, c: dict) -> Path:
    return base.with_name(f"{base.name}_frag_{round(c['inicio_seg'] * 10)}_{round(c['fin_seg'] * 10)}.m4a")


def _ffmpeg() -> str | None:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        import shutil
        return shutil.which("ffmpeg")


def recortar_fragmentos(audio: Path, base: Path, cortes: list[dict]) -> int:
    """Recorta en paralelo un .m4a por corte (con medio segundo de aire). Devuelve cuántos quedaron listos."""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor

    ff = _ffmpeg()
    if not ff or not audio.exists():
        return 0

    def uno(c: dict) -> bool:
        salida = ruta_fragmento(base, c)
        if salida.exists():
            return True
        ini = max(float(c["inicio_seg"]) - 0.3, 0.0)
        dur = max(float(c["fin_seg"]) - float(c["inicio_seg"]), 0.5) + 0.8
        tmp = salida.with_suffix(".tmp.m4a")
        r = subprocess.run([ff, "-v", "error", "-y", "-ss", f"{ini:.2f}", "-i", str(audio), "-t", f"{dur:.2f}",
                            "-vn", "-ac", "1", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(tmp)],
                           capture_output=True, timeout=90)
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(salida)
            return True
        tmp.unlink(missing_ok=True)
        print("No se pudo recortar el fragmento:", r.stderr[-300:].decode("utf-8", "replace"))
        return False

    with ThreadPoolExecutor(max_workers=4) as hilos:
        return sum(hilos.map(uno, cortes))


def intervenciones(respuesta: dict) -> list[dict]:
    """Cada utterance de Deepgram con su hablante y sus tiempos (sin unirlas, para que
    el modelo tenga timecodes finos dentro de cada respuesta larga)."""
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
    """Versión liviana para el modelo: `N [MM:SS] H1: texto`, una intervención por línea.
    N es el número de línea con el que el modelo marca los cortes; los tiempos exactos y el texto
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
    """Agrega a cada corte del modelo (que solo trae líneas, título y por qué) los tiempos exactos,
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


# ---------------------------------------------------------------- Gemini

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
las reglas del medio (el contenido de <reglas_vivas>, o el manual si no hay). Conservá todo lo que ya tenía; si la regla nueva cambia un valor existente, \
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


def sistema(memoria: str = "", reglas: str | None = None) -> str:
    """Instrucciones + manual editorial. `memoria` (memoria_ia.bloque_memoria) suma las reglas vivas y los
    ejemplos aprobados por el equipo; `reglas` reemplaza al manual de reglas_editoriales si se pasa."""
    if memoria.strip() and reglas is None:  # las reglas del equipo ya vienen adentro de la memoria (<reglas_vivas>)
        reglas = "Las reglas vigentes del medio figuran más abajo, en <reglas_vivas>."
    reglas = leer_reglas() if reglas is None else reglas
    texto = SISTEMA_BASE.format(
        categorias=", ".join(f'"{c}"' for c in CATEGORIAS),
        reglas=reglas.strip() or "(sin reglas adicionales)",
    )
    return texto + (f"\n\n{memoria.strip()}" if memoria.strip() else "")


def _pedir_json(sistema_texto: str, contenido: str, esquema: dict, on_espera=None) -> dict:
    """Un pedido a Gemini (gemini_ia.py) con respuesta JSON según `esquema`. El SDK se carga recién acá."""
    import gemini_ia

    return gemini_ia.pedir_json(sistema_texto, contenido, esquema, max_tokens=32768, thinking=2048, on_espera=on_espera)


def bloque_enfoque(enfoque: str) -> str:
    """El contexto o enfoque que la editora escribió para este audio: directiva puntual, no pisa las reglas."""
    enfoque = " ".join((enfoque or "").split())[:800]
    if not enfoque:
        return ""
    return ("<enfoque_de_la_editora>\n" + enfoque + "\n</enfoque_de_la_editora>\n"
            "Tomalo como directiva puntual para este audio. No reemplaza las reglas del medio: si choca con ellas, "
            "ganan las reglas.\n\n")


def nota_sin_hablantes(bloques: list[dict]) -> str:
    """Si la transcripción vino del respaldo (Whisper), todo figura como H1: se avisa al modelo."""
    if len(bloques) > 3 and len({b["hablante"] for b in bloques}) == 1:
        return ("<aviso>Esta transcripción no separa hablantes: todas las líneas figuran como H1. Distinguí por el "
                "contenido quién pregunta (periodista) y quién responde (entrevistado), y aplicá igual todas las "
                "reglas.</aviso>\n\n")
    return ""


def analizar(bloques: list[dict], memoria: str = "", on_espera=None, enfoque: str = "") -> dict:
    """Manda la transcripción compacta; Gemini devuelve solo líneas + título + por qué y el resto
    (tiempos, hablante, texto, frases) se completa acá. `memoria`: reglas vivas y ejemplos aprobados
    (memoria_ia.bloque_memoria), que se suman al system."""
    import gemini_ia

    print(f"Analizando la entrevista con {gemini_ia.MODELO}...")
    resultado = _pedir_json(
        sistema(memoria),
        "Transcripción completa de la entrevista:\n\n"
        f"<transcripcion>\n{transcripcion_compacta(bloques)}\n</transcripcion>\n\n"
        + bloque_enfoque(enfoque)
        + nota_sin_hablantes(bloques)
        + "Detectá los mejores momentos según las categorías.",
        ESQUEMA, on_espera,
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
            historial: list[dict], memoria: str = "", on_espera=None) -> dict:
    """Aplica un pedido de la editora. Devuelve {respuesta, resumen, cortes, reglas_actualizadas}."""
    print(f"Refinando: {instruccion}")
    transcripcion = transcripcion_compacta(bloques)
    charla = "\n".join(
        f"{'Editora' if m['rol'] == 'user' else 'Vos'}: {m['texto']}" for m in historial[-12:]
    ) or "(sin mensajes previos)"
    contenido = (
        f"<transcripcion>\n{transcripcion}\n</transcripcion>\n\n"
        f"<resumen_actual>\n{resultado['resumen']}\n</resumen_actual>\n\n"
        "<cortes_actuales>\n"
        f"{json.dumps(_cortes_para_prompt(resultado, bloques), ensure_ascii=False, separators=(',', ':'))}\n"
        "</cortes_actuales>\n\n"
        f"<conversacion_previa>\n{charla}\n</conversacion_previa>\n\n"
        f"<pedido>\n{instruccion}\n</pedido>"
    )
    system = sistema(memoria) + SISTEMA_REFINAR.format(hoy=f"{datetime.now():%d/%m/%Y}")
    r = _pedir_json(system, contenido, ESQUEMA_REFINAR, on_espera)
    completar_cortes(r["cortes"], bloques)
    return r


SISTEMA_ACOTAR = """

Ahora NO elegís ni cambiás cortes: respondés, en un mini chat, consultas y acotaciones de la editora sobre ESTE \
audio. Devolvé:
- "respuesta": concisa y periodística (de dos a seis oraciones, o una lista corta), en español rioplatense. \
Anclada estrictamente a lo que dice la transcripción: no agregues datos externos (cifras, fechas, cargos, \
antecedentes) salvo que la editora pida contexto expresamente, y en ese caso aclará que no sale del audio. Cuando \
cites, poné el minuto aproximado como [MM:SS] y el textual entre comillas, copiado tal cual de la transcripción. \
Si algo no está en el audio, decilo sin rodeos. Si la editora aporta contexto o pide otro enfoque, tomalo como \
directiva para el resto de la charla, sin contradecir las reglas del medio.
- "titular" y "bajada": una propuesta de pieza para redes basada en tu respuesta, siempre que tenga sentido. \
"titular": de 6 a 14 palabras, sin comillas, con la palabra clave (de una a cuatro palabras, literal del titular) \
entre dobles barras una sola vez, por ejemplo: Milei apuesta a que //LLA// gane. La palabra clave es lo más noticioso \
(un nombre propio, una cifra o la acción central: «vuelve a exportar»), nunca un sustantivo genérico como \
«productos» o «consumo». "bajada": una o dos oraciones que \
completen el titular sin repetirlo. Nada que no esté en el audio. Si la consulta no da para una pieza (por ejemplo, \
una búsqueda sin resultados), devolvé los dos vacíos ("")."""

ESQUEMA_ACOTAR = {
    "type": "object",
    "properties": {
        "respuesta": {"type": "string"},
        "titular": {"type": "string"},
        "bajada": {"type": "string"},
    },
    "required": ["respuesta", "titular", "bajada"],
    "additionalProperties": False,
}

ACCIONES_RAPIDAS = {
    "textuales": "Extraé los textuales clave del audio: las tres a cinco frases más fuertes del entrevistado, "
                 "copiadas tal cual entre comillas, cada una con su minuto aproximado y una línea de por qué sirve.",
    "claves": "Resumí el audio en tres claves para redes: tres viñetas cortas, cada una con el minuto donde se dice.",
    "buscar": "Buscá en el audio todas las menciones a este tema: «{tema}». Para cada una, el minuto aproximado y "
              "el textual entre comillas. Si no aparece, decilo.",
}


def acotar(pedido: str, bloques: list[dict], resultado: dict, historial: list[dict], enfoque: str = "",
           memoria: str = "", on_espera=None) -> dict:
    """Mini chat de acotaciones: responde sobre la transcripción ya hecha (no vuelve a usar Deepgram ni toca los
    cortes). Las reglas fijas del Analista de Audio van como base del system. Devuelve {respuesta, titular, bajada,
    motor}. Gemini 3.5 Flash con respaldo en Flash-Lite (perfil «consulta», solo Google)."""
    from services import ai_client

    charla = "\n".join(
        f"{'Editora' if m['rol'] == 'user' else 'Vos'}: {m['texto']}" for m in historial[-10:]
    ) or "(sin mensajes previos)"
    contenido = (
        f"<transcripcion>\n{transcripcion_compacta(bloques)}\n</transcripcion>\n\n"
        f"<resumen_del_analisis>\n{(resultado or {}).get('resumen', '')}\n</resumen_del_analisis>\n\n"
        + bloque_enfoque(enfoque)
        + f"<conversacion_previa>\n{charla}\n</conversacion_previa>\n\n"
        f"<pedido>\n{pedido}\n</pedido>"
    )
    datos, motor = ai_client.pedir_json(sistema(memoria) + SISTEMA_ACOTAR, contenido, ESQUEMA_ACOTAR,
                                        perfil="consulta", max_tokens=4096, on_espera=on_espera)
    respuesta = str(datos.get("respuesta") or "").strip()
    if not respuesta:
        raise ValueError("respuesta vacía del modelo")
    return {"respuesta": respuesta, "titular": " ".join(str(datos.get("titular") or "").split()),
            "bajada": " ".join(str(datos.get("bajada") or "").split()), "motor": motor}


def revisar(cortes: list[dict], bloques: list[dict], reglas: str | None = None) -> None:
    """Ordena por categoría, numera y agrega avisos: frases no encontradas textualmente,
    ganchos largos, tiempos fuera de rango. `reglas`: las vigentes (para el límite del gancho)."""
    cortes.sort(key=lambda c: CATEGORIAS.index(c["categoria"]))
    texto_palabras = palabras(" ".join(b["texto"] for b in bloques))
    duracion = bloques[-1]["fin"] if bloques else 0
    limite = limite_gancho(reglas)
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

        # 2) Análisis editorial (con las reglas vivas y los ejemplos aprobados de la memoria del Analista Audio)
        import memoria_ia

        memoria = memoria_ia.bloque_memoria(memoria_ia.leer_reglas("audio"), memoria_ia.leer_ejemplos("audio"))
        resultado = analizar(bloques, memoria)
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
