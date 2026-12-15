"""Auditoría funcional del sistema (Panel Admin → «Ejecutar auditoría ahora»).

No es un ping: cada motor de IA recibe un pedido real y chico, Deepgram y Groq Whisper validan la clave contra su
API, la base corre una consulta y el respaldo local arma una pieza de prueba. Nunca muestra el valor de una clave y
no escribe nada en la base. Corre en paralelo y cada prueba tiene su tope de tiempo.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CLAVES = (
    ("GEMINI_API_KEY", "Google Gemini (motor principal de IA)"),
    ("GROQ_API_KEY", "Groq (respaldo de IA y transcripción Whisper)"),
    ("OPENROUTER_API_KEY", "OpenRouter (respaldo de redacción y auditor)"),
    ("DEEPGRAM_API_KEY", "Deepgram (transcripción con hablantes)"),
    ("DATABASE_URL", "Base Neon (Planillas, usuarios, borradores)"),
    ("CLOUDFLARE_API_TOKEN", "Cloudflare (generador de imágenes)"),
)
ESQUEMA_PRUEBA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                  "additionalProperties": False}
TOPE_MOTOR = 25


def _clave(nombre: str) -> str:
    return (os.getenv(nombre) or "").strip().strip('"').strip("'")


def claves() -> list[dict]:
    """Qué claves ve el servidor (solo sí/no, nunca el valor)."""
    return [{"clave": n, "para": p, "cargada": bool(_clave(n))} for n, p in CLAVES]


def _medir(nombre: str, grupo: str, trabajo) -> dict:
    t = time.time()
    try:
        detalle = trabajo() or "ok"
        return {"grupo": grupo, "prueba": nombre, "ok": True, "seg": round(time.time() - t, 1), "detalle": detalle}
    except Exception as error:  # noqa: BLE001 - el fallo es el resultado de la prueba
        texto = " ".join(str(error).split())[:160] or type(error).__name__
        return {"grupo": grupo, "prueba": nombre, "ok": False, "seg": round(time.time() - t, 1), "detalle": texto}


def _motor(proveedor: str, modelo: str):
    from services import ai_client as ac

    def trabajo():
        sistema, contenido = "Respondé solo el JSON pedido.", 'Devolvé {"ok": true}.'
        if proveedor == "gemini":
            datos = ac._llamar_gemini(modelo, sistema, contenido, ESQUEMA_PRUEBA, "consulta", 64, 0, 0, TOPE_MOTOR)
        elif proveedor == "groq":
            datos = ac._llamar_groq(modelo, sistema, contenido, ESQUEMA_PRUEBA, "consulta", 256, 0, TOPE_MOTOR)
        else:
            datos = ac._llamar_openrouter(modelo, sistema, contenido, ESQUEMA_PRUEBA, "chat", 256, 0, TOPE_MOTOR)
        if not isinstance(datos, dict) or "ok" not in datos:
            raise RuntimeError("respondió sin el JSON pedido")
        return "respondió un JSON válido"
    return trabajo


def _deepgram():
    import requests

    clave = _clave("DEEPGRAM_API_KEY")
    if not clave:
        raise RuntimeError("falta DEEPGRAM_API_KEY")
    r = requests.get("https://api.deepgram.com/v1/projects", headers={"Authorization": f"Token {clave}"}, timeout=15)
    if r.status_code != 200:
        raise RuntimeError(f"la API respondió {r.status_code}")
    return "clave válida"


def _whisper():
    """Transcribe 2 segundos de tono generados con ffmpeg: prueba la clave, el endpoint y ffmpeg juntos."""
    import requests

    import momentos_entrevista as me

    clave = _clave("GROQ_API_KEY")
    if not clave:
        raise RuntimeError("falta GROQ_API_KEY")
    ff = me._ffmpeg()
    if not ff:
        raise RuntimeError("no hay ffmpeg para preparar el audio")
    fd, nombre = tempfile.mkstemp(suffix=".mp3", prefix="amb_audit_")
    os.close(fd)
    tmp = Path(nombre)
    try:
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-ac", "1",
                        "-b:a", "32k", str(tmp)], check=True, capture_output=True, timeout=30)
        with tmp.open("rb") as f:
            r = requests.post(me.GROQ_WHISPER_URL, headers={"Authorization": f"Bearer {clave}"}, timeout=30,
                              files={"file": ("audit.mp3", f, "audio/mpeg")},
                              data={"model": me.GROQ_WHISPER_MODELO, "response_format": "json"})
        if r.status_code != 200:
            raise RuntimeError(f"la API respondió {r.status_code}")
        return "transcribió un audio de prueba"
    finally:
        tmp.unlink(missing_ok=True)


def _ffmpeg():
    import momentos_entrevista as me

    ff = me._ffmpeg()
    if not ff:
        raise RuntimeError("no está instalado: no se pueden recortar fragmentos ni usar Whisper")
    r = subprocess.run([ff, "-version"], capture_output=True, text=True, timeout=15)
    return (r.stdout.split("\n")[0][:60] or "disponible")


def _base():
    import momentos_entrevista as me

    if not me.usa_base_de_datos():
        return "sin DATABASE_URL: se usan archivos locales (se pierden en cada despliegue)"

    def consulta(conn):
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
            return cur.fetchone()[0]
    if me.con_reintento(consulta) != 1:
        raise RuntimeError("la consulta no devolvió lo esperado")
    return "conectada (consulta de lectura, sin escribir)"


def _respaldo_local():
    from services import respaldo_local as rl

    nota = ("El Banco Central compró US$450 millones y las reservas superaron los US$40.000 millones. "
            "El riesgo país bajó a 620 puntos. El Gobierno apuesta a sostener la acumulación.")
    r = rl.analista_editorial(nota)
    a = rl.armado("General redes", nota, 3)
    if not r.get("placas") or not a.get("titular"):
        raise RuntimeError("no armó la pieza de prueba")
    return "arma piezas sin IA"


def _agenda():
    """Lee la agenda, arma el .ics y el enlace de Google, y revisa que el último turno (00:00 / 07:00 / 12:00 ART) haya corrido."""
    import datetime as dt

    from services import agenda_editorial as ae

    eventos = ae.listar(ae.hoy().isoformat())
    if "BEGIN:VCALENDAR" not in ae.ics() or (eventos and "calendar.google.com" not in ae.link_google(eventos[0])):
        raise RuntimeError("no se pudo armar el calendario")
    hist = ae.historial(1)
    ultimo = "sin turnos todavía"
    if hist:
        h = hist[0]
        cuando = dt.datetime.fromisoformat(h["ejecutado_en"]).astimezone(ae.ART)
        horas = (ae.ahora() - cuando).total_seconds() / 3600
        ultimo = f"último radar {cuando:%d/%m %H:%M} ({h['estado']}, {h['eventos_nuevos']} nuevos)"
        if horas > 13:
            raise RuntimeError(f"el radar no corre hace {horas:.0f} h ({ultimo})")
    return f"{len(eventos)} eventos próximos · {ultimo}"


def _memoria():
    try:
        for linea in Path("/proc/self/status").read_text().splitlines():
            if linea.startswith("VmRSS:"):
                mb = int(linea.split()[1]) / 1024
                if mb > 450:
                    raise RuntimeError(f"{mb:.0f} MB en uso: cerca del tope de 512 MB de Render")
                return f"{mb:.0f} MB en uso de 512 MB"
    except FileNotFoundError:
        pass
    return "no se puede medir en este sistema"


def ejecutar() -> dict:
    """Corre todas las pruebas en paralelo. Devuelve {"claves": [...], "pruebas": [...], "seg": total}."""
    from services import ai_client as ac

    t = time.time()
    vistos, tareas = set(), []
    for perfil in ("redaccion", "audio", "auditor"):
        for prov, mod, _ in ac._escalones(perfil):
            if (prov, mod) not in vistos:
                vistos.add((prov, mod))
                nombre = {"gemini": "Google", "groq": "Groq"}.get(prov, "OpenRouter")
                tareas.append((f"{nombre} · {mod}", "Motores de IA", _motor(prov, mod)))
    tareas += [("Deepgram (transcripción)", "Audio", _deepgram), ("Groq Whisper (respaldo)", "Audio", _whisper),
               ("ffmpeg", "Audio", _ffmpeg), ("Base de datos", "Sistema", _base),
               ("Agenda: lectura, .ics y radar 00:00/07:00/12:00", "Agenda", _agenda),
               ("Respaldo local sin IA", "Sistema", _respaldo_local), ("Memoria del servidor", "Sistema", _memoria)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        pruebas = list(pool.map(lambda x: _medir(*x), tareas))
    return {"claves": claves(), "pruebas": pruebas, "seg": round(time.time() - t, 1)}
