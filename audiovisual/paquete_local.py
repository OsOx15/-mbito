"""Arma editor_local_ambito.zip: el Recorte rápido para usar en cualquier compu sin clonar el proyecto.

Lista cerrada de archivos (nada fuera de PAQUETE entra): el motor de video, la página de Recorte rápido y Media Kits,
los íconos y estilos, el kit de marca de video y los archivos de herramientas/editor_local/ (iniciador, LEEME,
requirements mínimos y la app chica). No lleva .env, claves, base de datos, services/ ni app.py.
"""
from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
RAIZ_ZIP = "editor_local_ambito"
NOMBRE = f"{RAIZ_ZIP}.zip"
PLANTILLA = "herramientas/editor_local"

# (origen relativo a la app, destino dentro de la carpeta del zip)
PAQUETE = [
    (f"{PLANTILLA}/abrir_editor_local.bat", "abrir_editor_local.bat"),
    (f"{PLANTILLA}/LEEME.txt", "LEEME.txt"),
    (f"{PLANTILLA}/requirements_local.txt", "requirements_local.txt"),
    (f"{PLANTILLA}/editor_local.py", "editor_local.py"),
    (f"{PLANTILLA}/config.toml", ".streamlit/config.toml"),  # tema claro fijo
    ("iconos.py", "iconos.py"),
    ("estilos_ambito.css", "estilos_ambito.css"),
    ("audiovisual/__init__.py", "audiovisual/__init__.py"),
    ("audiovisual/pagina.py", "audiovisual/pagina.py"),
    ("audiovisual/presets_video.py", "audiovisual/presets_video.py"),
    ("audiovisual/recorte_editorial.py", "audiovisual/recorte_editorial.py"),
    ("herramientas/__init__.py", "herramientas/__init__.py"),
    ("herramientas/editor_secciones/__init__.py", "herramientas/editor_secciones/__init__.py"),
    ("herramientas/editor_secciones/editor.py", "herramientas/editor_secciones/editor.py"),
    ("herramientas/editor_secciones/presets.json", "herramientas/editor_secciones/presets.json"),
]
CARPETAS = ["assets/presets_video"]  # kit de marca de video (intro, outro, mosca)
PROHIBIDO = re.compile(r"(^|/)(\.env|.*secret.*|.*credencial.*|.*\.key|.*\.pem|app\.py|servidor\.py|services/)", re.I)
VIDEOS_LEEME = "Dejá acá los videos a recortar (o elegí otra carpeta en el editor).\r\n"


def archivos() -> list[tuple[Path, str]]:
    lista = [(RAIZ / o, d) for o, d in PAQUETE]
    for c in CARPETAS:
        for p in sorted((RAIZ / c).rglob("*")):
            if p.is_file():
                lista.append((p, p.relative_to(RAIZ).as_posix()))
    for p, d in lista:
        if PROHIBIDO.search(d):
            raise RuntimeError(f"{d} no puede ir en el paquete local.")
        if not p.is_file():
            raise FileNotFoundError(f"Falta {p.relative_to(RAIZ)} para armar el paquete local.")
    return lista


def armar() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p, d in archivos():
            tipo = zipfile.ZIP_STORED if p.suffix.lower() in (".mp4", ".png") else zipfile.ZIP_DEFLATED
            if p.suffix.lower() in (".bat", ".txt"):  # Windows: fin de línea CRLF aunque el repo los guarde con LF
                datos = p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
                z.writestr(zipfile.ZipInfo.from_file(p, f"{RAIZ_ZIP}/{d}"), datos, compress_type=tipo)
            else:
                z.write(p, f"{RAIZ_ZIP}/{d}", compress_type=tipo)
        z.writestr(f"{RAIZ_ZIP}/Videos/LEEME.txt", VIDEOS_LEEME.encode("utf-8-sig"))
    return buf.getvalue()


def peso_mb() -> float:
    return sum(p.stat().st_size for p, _ in archivos()) / 1e6
