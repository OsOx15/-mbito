# -*- coding: utf-8 -*-
"""Editor asistido por secciones: análisis liviano, preview, XML para Premiere y master final.

Tres etapas, pensadas para no re-renderizar archivos gigantes:
  1. analizar(video)        → audio .mp3 liviano + transcripción con tiempos + silencios, en un .json cacheado.
  2. validar(...) y preview → bordes que no cortan voz, preview 720p ultrafast y XML (FCP7/xmeml) para Premiere.
  3. master(...)            → render en alta con intro/outro de la sección y chequeo de sincro con ffprobe.

Solo usa la biblioteca estándar y ffmpeg/ffprobe. La transcripción la hace herramientas/transcribir.py (modelo local,
sin internet) con un Python que tenga sherpa-onnx; si no hay, el análisis sigue solo con silencios.

Uso por consola:
  python editor.py analizar VIDEO
  python editor.py preview  CORTES.json --seccion enfoques
  python editor.py xml      CORTES.json --seccion enfoques
  python editor.py master   CORTES.json --seccion enfoques [--vertical]

CORTES.json: {"video": "ruta.mp4", "bloques": [{"in": "00:01:02.5", "out": 75.2, "rol": "gancho"}, ...]}
(cada bloque puede traer su propio "video" para armar con varios crudos).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

AQUI = Path(__file__).resolve().parent
RAIZ_APP = AQUI.parent.parent  # ÁMBITO AP
PRESETS = AQUI / "presets.json"
EXT_VIDEO = {".mp4", ".mov", ".mxf", ".m4v", ".mkv"}
CACHE = ".editor_cache"
SALIDAS = "editor_salidas"


class ErrorEditor(Exception):
    pass


# ---------------------------------------------------------------- utilidades
def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)


def hay_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def ruta(p: str | os.PathLike | None) -> Path | None:
    """Ruta absoluta: relativa a la carpeta de la app si no es absoluta."""
    if not p:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(str(p))))
    return p if p.is_absolute() else (RAIZ_APP / p)


def cargar_presets() -> dict:
    return json.loads(PRESETS.read_text(encoding="utf-8"))["secciones"]


def meta_pieza(rel: str | None) -> dict | None:
    """Duración, tamaño y fps de una pieza de marca: de presets.json («meta») o, si hay ffprobe, sondeándola."""
    if not rel:
        return None
    m = (json.loads(PRESETS.read_text(encoding="utf-8")).get("meta") or {}).get(rel)
    if m:
        return m
    r = ruta(rel)
    try:
        return sondear(r) if r and r.is_file() and hay_ffmpeg() else None
    except Exception:
        return None


def preset(seccion: str) -> dict:
    ps = cargar_presets()
    if seccion not in ps:
        raise ErrorEditor(f"No existe la sección «{seccion}» en presets.json.")
    base = {"padding_inicio_s": 0.30, "padding_fin_s": 0.45, "crossfade_s": 0.10}
    return {**base, **ps[seccion], "clave": seccion}


# ---------------------------------------------------------------- kit de marca: intro, outro y mosca por formato
EXT_MARCA_VIDEO = {".mov", ".mp4", ".webm", ".m4v"}
EXT_MARCA_IMG = {".png"}
ROLES_MARCA = ("intro", "outro", "mosca")
_TOK_V = {"9x16", "916", "v", "vertical", "reel", "reels"}
_TOK_H = {"16x9", "169", "h", "horizontal"}


def _toks(p: Path) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", p.stem.lower()) if t}


def rel_app(p: Path) -> str:
    """Ruta relativa a la carpeta de la app (la clave de «meta» en presets.json)."""
    try:
        return p.resolve().relative_to(RAIZ_APP.resolve()).as_posix()
    except ValueError:
        return str(p)


def info_pieza(p: Path) -> dict | None:
    """Datos de una pieza de marca: de «meta» o sondeándola; una imagen sin meta, con Pillow."""
    m = meta_pieza(rel_app(p))
    if m:
        return m
    if p.suffix.lower() in EXT_MARCA_IMG:
        try:
            from PIL import Image

            with Image.open(p) as im:
                return {"duracion": 0, "ancho": im.width, "alto": im.height, "fps": 30.0, "audio": False,
                        "muestreo": 48000}
        except Exception:
            return None
    return None


def orientacion_pieza(p: Path) -> str | None:
    """'v', 'h' o None: primero por el nombre (_9x16, _v_, vertical / _16x9, _h_, horizontal), después por el
    tamaño. Un logotipo apaisado (por ejemplo 900 × 104) no es un cuadro: queda sin orientación."""
    t = _toks(p)
    if t & _TOK_V:
        return "v"
    if t & _TOK_H:
        return "h"
    m = info_pieza(p)
    if m and m.get("ancho") and m.get("alto"):
        if m["alto"] > m["ancho"]:
            return "v"
        if m["ancho"] / m["alto"] < 2.2:
            return "h"
    return None


def carpeta_marca(pre: dict) -> Path | None:
    for k in ("intro", "outro", "mosca", "intro_vertical", "outro_vertical"):
        r = ruta(pre.get(k)) if pre.get(k) else None
        if r and r.parent.is_dir():
            return r.parent
    c = RAIZ_APP / "assets" / "presets_video" / str(pre.get("clave") or "")
    return c if pre.get("clave") and c.is_dir() else None


def piezas_marca(pre: dict, formato: str = "h", io: bool | None = None, mosca: bool | None = None) -> dict:
    """Intro, outro y mosca de la sección para un formato ('h' 1920 × 1080 o 'v' 1080 × 1920).

    - Cada archivo tiene que nombrar su papel como palabra entera (intro / outro / mosca) y ningún otro: un
      «IN_OUT» o una «intro» nunca pasan por outro.
    - Orientación: la del formato (por nombre o por tamaño). Un archivo sin orientación cuenta como horizontal.
    - Mosca: primero un video animado (*mosca*.mov / .mp4), después la PNG en cuadro completo del formato y, como
      último respaldo, el logo suelto.
    `io` / `mosca`: si se usan (por defecto, lo que diga el preset). Devuelve {"intro", "outro", "mosca": Path |
    None, "usar_io", "usar_mosca", "carpeta"}."""
    io = pre.get("usar_io", True) if io is None else io
    mosca = pre.get("usar_mosca", bool(pre.get("mosca_por_defecto"))) if mosca is None else mosca
    carpeta = carpeta_marca(pre)
    archivos = sorted(p for p in carpeta.iterdir() if p.is_file()) if carpeta else []
    suf = "_vertical" if formato == "v" else ""

    def elegir(rol: str, exts: set[str], sin_orientacion: bool) -> Path | None:
        explicito = ruta(pre.get(rol + suf)) if pre.get(rol + suf) else None
        cands = ([explicito] if explicito else []) + [p for p in archivos if p != explicito]
        otros = set(ROLES_MARCA) - {rol}
        for p in cands:
            if not p.is_file() or p.suffix.lower() not in exts:
                continue
            t = _toks(p)
            if rol not in t or t & otros:
                continue
            o = orientacion_pieza(p)
            if (o is None) if sin_orientacion else (o == formato):
                return p
        return None

    def buscar(rol: str) -> Path | None:
        if rol == "mosca":
            return (elegir(rol, EXT_MARCA_VIDEO, False) or (elegir(rol, EXT_MARCA_VIDEO, True) if formato == "h" else None)
                    or elegir(rol, EXT_MARCA_IMG, False) or elegir(rol, EXT_MARCA_IMG, True))
        return elegir(rol, EXT_MARCA_VIDEO, False) or (elegir(rol, EXT_MARCA_VIDEO, True) if formato == "h" else None)

    return {"intro": buscar("intro") if io else None, "outro": buscar("outro") if io else None,
            "mosca": buscar("mosca") if mosca else None, "usar_io": io, "usar_mosca": mosca, "carpeta": carpeta}


def mosca_en_cuadro(p: Path | None, formato: str) -> bool:
    """True si la mosca viene en cuadro completo y ya ubicada (se pone en la pista de arriba sin moverla)."""
    if not p:
        return False
    m = info_pieza(p)
    w, h = TAMANOS_SECUENCIA[formato]
    return bool(m and m.get("ancho") and m.get("alto") and abs(m["ancho"] / m["alto"] - w / h) < 0.02)


def resumen_marca(pre: dict, formato: str, io: bool | None = None, mosca: bool | None = None) -> tuple[str, list[str]]:
    """«Intro: … · Outro: … · Mosca: …» y la lista de avisos (lo que está activo y no se encontró)."""
    r = piezas_marca(pre, formato, io, mosca)
    lado = "vertical (9:16)" if formato == "v" else "horizontal (16:9)"
    donde = rel_app(r["carpeta"]) if r["carpeta"] else f"assets/presets_video/{pre.get('clave', '')}"
    partes, avisos = [], []
    for rol, nombre, usar in (("intro", "Intro", r["usar_io"]), ("outro", "Outro", r["usar_io"]),
                              ("mosca", "Mosca", r["usar_mosca"])):
        p = r[rol]
        if not usar:
            partes.append(f"{nombre}: apagada" if rol != "outro" else f"{nombre}: apagado")
        elif p:
            extra = ""
            if rol == "mosca":
                extra = " (animada)" if p.suffix.lower() in EXT_MARCA_VIDEO else (
                    "" if mosca_en_cuadro(p, formato) else " (solo el logo)")
            partes.append(f"{nombre}: {p.name}{extra}")
        else:
            partes.append(f"{nombre}: no encontrada" if rol != "outro" else f"{nombre}: no encontrado")
            avisos.append(f"No encontré {'el' if rol == 'outro' else 'la'} {rol} {lado} en {donde}/: el export sale sin "
                          f"{'él' if rol == 'outro' else 'ella'}.")
    if r["usar_mosca"] and r["mosca"] and r["mosca"].suffix.lower() in EXT_MARCA_IMG:
        if not mosca_en_cuadro(r["mosca"], formato):
            avisos.append(f"La mosca es solo el logo ({r['mosca'].name}): va en el Render Master, pero el XML "
                          f"necesita la versión en cuadro completo ({pre.get('clave', 'seccion')}_mosca_"
                          f"{'9x16' if formato == 'v' else '16x9'}.png).")
    return " · ".join(partes), avisos


def segundos(v) -> float:
    """Acepta 75.2, "75.2", "01:15.2", "00:01:15.200" o "00:01:15:05@25" (frames)."""
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", ".")
    fps = None
    if "@" in s:
        s, f = s.split("@", 1)
        fps = float(f)
    partes = s.split(":")
    if fps and len(partes) == 4:
        h, m, se, fr = partes
        return int(h) * 3600 + int(m) * 60 + int(se) + int(fr) / fps
    total = 0.0
    for p in partes:
        total = total * 60 + float(p)
    return total


def tc(t: float) -> str:
    t = max(0.0, t)
    h, m = int(t // 3600), int(t % 3600 // 60)
    return f"{h:02d}:{m:02d}:{t % 60:06.3f}"


def sondear(video: Path) -> dict:
    """Duración, tamaño, fps y si tiene audio."""
    r = _run(["ffprobe", "-v", "error", "-show_entries",
              "format=duration:stream=codec_type,width,height,r_frame_rate,sample_rate,duration",
              "-of", "json", str(video)])
    if r.returncode:
        raise ErrorEditor(f"ffprobe no pudo leer {video.name}: {r.stderr.strip()[:200]}")
    d = json.loads(r.stdout)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), None)
    num, _, den = (v.get("r_frame_rate") or "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    return {"duracion": float(d.get("format", {}).get("duration") or 0), "ancho": int(v.get("width") or 0),
            "alto": int(v.get("height") or 0), "fps": fps, "fps_txt": v.get("r_frame_rate") or "30/1",
            "audio": a is not None, "muestreo": int((a or {}).get("sample_rate") or 48000)}


def videos_en(carpeta: str | os.PathLike) -> list[Path]:
    c = ruta(carpeta)
    if not c or not c.is_dir():
        return []
    return sorted(p for p in c.iterdir() if p.is_file() and p.suffix.lower() in EXT_VIDEO)


def _cache_dir(video: Path) -> Path:
    d = video.parent / CACHE
    d.mkdir(exist_ok=True)
    return d


def salidas_dir(video: Path) -> Path:
    d = video.parent / SALIDAS
    d.mkdir(exist_ok=True)
    return d


def _huella(video: Path) -> str:
    st = video.stat()
    return hashlib.sha1(f"{video.name}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]


# ---------------------------------------------------------------- etapa 1: análisis liviano
def _python_transcribir() -> list[str] | None:
    """Un intérprete con sherpa-onnx para correr transcribir.py (el venv de la app no lo trae)."""
    candidatos = [os.getenv("AMBITO_PY_TRANSCRIBIR", ""), sys.executable, "py", "python", "python3"]
    for c in candidatos:
        if not c or not (shutil.which(c) or Path(c).exists()):
            continue
        r = _run([c, "-c", "import sherpa_onnx, numpy"])
        if r.returncode == 0:
            return [c]
    return None


def _script_transcribir() -> Path | None:
    for p in (os.getenv("AMBITO_TRANSCRIBIR", ""), RAIZ_APP.parent / "herramientas" / "transcribir.py"):
        if p and Path(p).is_file():
            return Path(p)
    return None


def silencios(audio: Path, umbral_db: int = -35, minimo_s: float = 0.35) -> list[list[float]]:
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(audio), "-af",
              f"silencedetect=n={umbral_db}dB:d={minimo_s}", "-f", "null", "-"])
    ini, res = None, []
    for linea in r.stderr.splitlines():
        m = re.search(r"silence_start: ([\d.]+)", linea)
        if m:
            ini = float(m.group(1))
        m = re.search(r"silence_end: ([\d.]+)", linea)
        if m and ini is not None:
            res.append([round(ini, 3), round(float(m.group(1)), 3)])
            ini = None
    return res


def analizar(video: str | os.PathLike, forzar: bool = False, avisar=print) -> dict:
    """Etapa 1. Devuelve el análisis (cacheado por nombre+tamaño+fecha: nunca transcribe dos veces el mismo video)."""
    video = ruta(video)
    if not video or not video.is_file():
        raise ErrorEditor(f"No encuentro el video {video}.")
    cache = _cache_dir(video)
    archivo = cache / f"{video.stem}_analisis.json"
    huella = _huella(video)
    if archivo.exists() and not forzar:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
        if datos.get("huella") == huella:
            return datos
    info = sondear(video)
    mp3 = cache / f"{video.stem}.mp3"
    if not info["audio"]:
        raise ErrorEditor(f"{video.name} no tiene audio: no hay nada que transcribir.")
    avisar("Extrayendo el audio liviano…")
    r = _run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(mp3)])
    if r.returncode:
        raise ErrorEditor(f"ffmpeg no pudo extraer el audio: {r.stderr.strip()[:200]}")
    avisar("Buscando silencios…")
    sil = silencios(mp3)
    palabras, frases, aviso = [], [], ""
    py, script = _python_transcribir(), _script_transcribir()
    if py and script:
        avisar("Transcribiendo con el modelo local (puede tardar unos minutos)…")
        r = _run(py + [str(script), str(mp3), "--salida", str(cache)])
        pj = cache / f"{mp3.stem}_palabras.json"
        if r.returncode == 0 and pj.exists():
            t = json.loads(pj.read_text(encoding="utf-8"))
            palabras, frases = t.get("palabras", []), t.get("frases", [])
        else:
            aviso = "La transcripción falló: " + (r.stderr.strip().splitlines() or ["sin detalle"])[-1][:200]
    else:
        aviso = "No hay transcriptor local (falta sherpa-onnx o herramientas/transcribir.py): solo se usan silencios."
    datos = {"video": str(video), "huella": huella, "duracion": info["duracion"], "fps": info["fps"],
             "ancho": info["ancho"], "alto": info["alto"], "silencios": sil, "palabras": palabras, "frases": frases,
             "texto": " ".join(w["w"] for w in palabras), "aviso": aviso}
    archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    return datos


def analisis_cacheado(video: str | os.PathLike) -> dict | None:
    video = ruta(video)
    archivo = video.parent / CACHE / f"{video.stem}_analisis.json"
    if not archivo.exists():
        return None
    datos = json.loads(archivo.read_text(encoding="utf-8"))
    return datos if datos.get("huella") == _huella(video) else None


# ---------------------------------------------------------------- etapa 2: validar bordes
def _palabra_en(t: float, palabras: list[dict]) -> dict | None:
    return next((w for w in palabras if w["ini"] < t < w["fin"]), None)


def _al_silencio(t: float, sil: list, hacia: str, margen: float = 1.5) -> float | None:
    """Borde más cercano de un silencio: para un in, el final del silencio anterior; para un out, el inicio del
    siguiente (dentro de `margen` segundos). None si t ya cae en un silencio o no hay uno cerca."""
    if any(a <= t <= z for a, z in sil):
        return None
    if hacia == "atras":
        cands = [z for a, z in sil if z <= t and t - z <= margen]
        return max(cands) if cands else None
    cands = [a for a, z in sil if a >= t and a - t <= margen]
    return min(cands) if cands else None


def ajustar_a_silencios(a: float, z: float, sil: list) -> tuple[float, float, list[str]]:
    """Sin transcripción: lleva el in al final del silencio anterior y el out al inicio del siguiente."""
    avisos = []
    a2 = _al_silencio(a, sil, "atras")
    if a2 is not None and a2 < z:
        avisos.append(f"el in se movió {a - a2:.1f} s al silencio anterior para no cortar una palabra")
        a = a2
    z2 = _al_silencio(z, sil, "adelante")
    if z2 is not None and z2 > a:
        avisos.append(f"el out se movió {z2 - z:.1f} s al silencio siguiente para no cortar una palabra")
        z = z2
    return a, z, avisos


def validar(bloques: list[dict], analisis: dict, pre: dict, video_base: str | None = None,
            ajustar: bool = True) -> list[dict]:
    """Ajusta in/out para no cortar palabras y suma el aire del preset sin comerse la palabra vecina.
    Sin transcripción usa los silencios detectados. Con ajustar=False respeta los in/out tal cual (solo suma el aire).
    Devuelve los bloques con in_s/out_s ajustados, duración, texto y avisos."""
    pal = (analisis.get("palabras") or []) if ajustar else []
    sil = (analisis.get("silencios") or []) if ajustar else []
    dur = analisis.get("duracion") or 0
    pi, pf = float(pre["padding_inicio_s"]), float(pre["padding_fin_s"])
    salida = []
    for i, b in enumerate(bloques, 1):
        avisos = []
        a, z = segundos(b["in"]), segundos(b["out"])
        if z <= a:
            raise ErrorEditor(f"Bloque {i}: el out ({b['out']}) tiene que ser mayor que el in ({b['in']}).")
        if pal:
            w = _palabra_en(a, pal)
            if w:
                avisos.append(f"el in caía dentro de «{w['w']}»: se movió al inicio de la palabra")
                a = w["ini"]
            w = _palabra_en(z, pal)
            if w:
                avisos.append(f"el out caía dentro de «{w['w']}»: se movió al final de la palabra")
                z = w["fin"]
            previa = max((w["fin"] for w in pal if w["fin"] <= a + 1e-3), default=0.0)
            siguiente = min((w["ini"] for w in pal if w["ini"] >= z - 1e-3), default=dur or z + pf)
            a2 = max(a - pi, previa + 0.05 if previa else 0.0, 0.0)
            z2 = min(z + pf, siguiente - 0.05 if siguiente > z else z + pf)
            if a - a2 < 0.12:
                avisos.append("entrada apretada: la palabra anterior está muy cerca")
            if z2 - z < 0.12:
                avisos.append("salida apretada: la palabra siguiente está muy cerca")
            texto = " ".join(w["w"] for w in pal if w["ini"] >= a - 1e-3 and w["fin"] <= z + 1e-3)
        else:
            if sil:
                a, z, extra = ajustar_a_silencios(a, z, sil)
                avisos += extra
            a2, z2, texto = max(a - pi, 0.0), z + pf, ""
        if dur:
            z2 = min(z2, dur)
        salida.append({"n": i, "rol": b.get("rol", ""), "video": b.get("video") or video_base,
                       "in_orig": round(segundos(b["in"]), 3), "out_orig": round(segundos(b["out"]), 3),
                       "in_s": round(a2, 3), "out_s": round(z2, 3), "dur_s": round(z2 - a2, 3),
                       "texto": texto, "avisos": avisos})
    return salida


def leer_cortes(archivo: str | os.PathLike) -> tuple[str, list[dict]]:
    d = json.loads(Path(archivo).read_text(encoding="utf-8"))
    return d.get("video", ""), d.get("bloques", [])


# ---------------------------------------------------------------- render (preview y master comparten el grafo)
def _grafo(bloques: list[dict], ancho: int, alto: int, fps_txt: str, xf: float, vertical: bool,
           extras: list[tuple[int, float, bool]], primera_entrada: int, mosca: int | None,
           fundido_outro: float = 0.0, mosca_modo: str = "logo") -> str:
    """Un input por bloque (con -ss rápido): trim/atrim relativos, setpts/asetpts, micro-fundidos en cada unión
    y concat. `extras`: [(input, duracion, tiene_audio)] para intro (antes) y outro (después)."""
    if vertical:
        enc = f"crop='min(iw,ih*9/16)':'min(ih,iw*16/9)',scale={ancho}:{alto}:flags=lanczos,setsar=1,fps={fps_txt}"
    else:
        enc = (f"scale={ancho}:{alto}:force_original_aspect_ratio=decrease:flags=lanczos,"
               f"pad={ancho}:{alto}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps_txt}")
    aud = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
    partes, etiquetas = [], []

    def pieza(idx_in: int, inicio: float, dur: float, tiene_audio: bool, n: str, fundir: bool) -> None:
        partes.append(f"[{idx_in}:v]trim=start={inicio:.3f}:duration={dur:.3f},setpts=PTS-STARTPTS,{enc}[v{n}]")
        if tiene_audio:
            # apad: si el audio del archivo es unos ms más corto que su video, se completa con silencio
            a = (f"[{idx_in}:a]atrim=start={inicio:.3f}:duration={dur:.3f},asetpts=PTS-STARTPTS,{aud},"
                 f"apad=whole_dur={dur:.3f}")
        else:
            a = f"anullsrc=r=48000:cl=stereo,atrim=duration={dur:.3f},{aud}"
        if fundir and xf > 0:
            a += f",afade=t=in:st=0:d={xf:.3f},afade=t=out:st={max(dur - xf, 0):.3f}:d={xf:.3f}"
        partes.append(a + f"[a{n}]")
        etiquetas.append(f"[v{n}][a{n}]")

    antes = [e for e in extras if e[0] < primera_entrada]
    despues = [e for e in extras if e[0] > primera_entrada + len(bloques) - 1]
    for k, (idx, dur, au) in enumerate(antes):
        pieza(idx, 0, dur, au, f"i{k}", False)
    for k, b in enumerate(bloques):
        pieza(primera_entrada + k, b["_off"], b["dur_s"], b["_audio"], f"b{k}", True)
    dur_intro = sum(e[1] for e in antes)
    dur_cuerpo = dur_intro + sum(b["dur_s"] for b in bloques)
    fin_contenido = dur_cuerpo
    if despues and fundido_outro > 0:
        # el video entra al outro con un fundido (como el clip original de la sección): el cuerpo y el outro
        # se superponen `fundido_outro` segundos, en imagen (xfade) y en sonido (acrossfade)
        n = len(etiquetas)
        partes.append("".join(etiquetas) + f"concat=n={n}:v=1:a=1[vcu][acu]")
        etiquetas.clear()
        for k, (idx, dur, au) in enumerate(despues):
            pieza(idx, 0, dur, au, f"o{k}", False)
        n = len(etiquetas)
        if n > 1:
            partes.append("".join(etiquetas) + f"concat=n={n}:v=1:a=1[vo][ao]")
        else:
            partes.append(f"[vo0]null[vo];[ao0]anull[ao]")
        f = min(fundido_outro, dur_cuerpo / 2)
        fin_contenido = dur_cuerpo - f
        partes.append(f"[vcu]tpad=stop_mode=clone:stop_duration=0.2,fps={fps_txt},settb=AVTB[vcp];[vo]fps={fps_txt},settb=AVTB[vop];"
                      f"[vcp][vop]xfade=transition=fade:duration={f:.3f}:offset={fin_contenido:.3f}[vc]")
        partes.append(f"[acu][ao]acrossfade=d={f:.3f}:c1=tri:c2=tri,apad[ac]")  # apad + -shortest: termina con el video
    else:
        for k, (idx, dur, au) in enumerate(despues):
            pieza(idx, 0, dur, au, f"o{k}", False)
        n = len(etiquetas)
        partes.append("".join(etiquetas) + f"concat=n={n}:v=1:a=1[vc][ac]")
    if mosca is not None and mosca_modo == "video":
        # mosca animada en cuadro completo (en bucle con -stream_loop): se recorta al largo del cuerpo y se corre
        # al final de la intro, así no pisa la intro ni el outro (una sola marca por momento)
        largo = max(fin_contenido - dur_intro, 0.04)
        partes.append(f"[{mosca}:v]scale={ancho}:{alto},format=rgba,trim=duration={largo:.3f},"
                      f"setpts=PTS-STARTPTS+{dur_intro:.3f}/TB[mo];[vc][mo]overlay=0:0:eof_action=pass[vout]")
    elif mosca is not None:
        # la mosca va solo sobre el contenido: la intro y el outro ya traen su marca (una sola por pieza)
        if mosca_modo == "cuadro":  # PNG en cuadro completo, ya ubicada
            escala = f"scale={ancho}:{alto}"
            donde = "0:0"
        else:  # un isotipo se escala por alto; un logotipo apaisado (más de 2:1), por ancho, para que no tape
            lado = min(ancho, alto)
            escala = f"scale=w='if(gt(iw/ih,2),{lado // 5},-1)':h='if(gt(iw/ih,2),-1,{max(lado // 14, 40)})'"
            donde = f"W-w-{ancho // 30}:{alto // 30}"
        partes.append(f"[{mosca}:v]{escala}[mo];[vc][mo]overlay={donde}:"
                      f"enable='between(t,{dur_intro:.3f},{fin_contenido:.3f})'[vout]")
    else:
        partes.append("[vc]null[vout]")
    return ";".join(partes)


def _armar(bloques: list[dict], pre: dict, destino: Path, *, calidad: str, vertical: bool, avisar=print) -> Path:
    if not bloques:
        raise ErrorEditor("No hay bloques para renderizar.")
    fuentes = {}
    for b in bloques:
        v = ruta(b["video"])
        if not v or not v.is_file():
            raise ErrorEditor(f"Bloque {b['n']}: no encuentro el video {b['video']}.")
        fuentes.setdefault(str(v), sondear(v))
    info = fuentes[str(ruta(bloques[0]["video"]))]
    if calidad == "preview":
        ancho, alto = (720, 1280) if vertical else (1280, 720)
    else:
        ancho, alto = (1080, 1920) if vertical else (info["ancho"] or 1920, info["alto"] or 1080)
    fps_txt = info["fps_txt"] if calidad == "master" else "30"
    marca = piezas_marca(pre, "v" if vertical else "h")
    intro, outro = marca["intro"], marca["outro"]
    mosca = marca["mosca"] if calidad == "master" else None
    mosca_modo = "logo"
    if mosca:
        mosca_modo = ("video" if mosca.suffix.lower() in EXT_MARCA_VIDEO
                      else "cuadro" if mosca_en_cuadro(mosca, "v" if vertical else "h") else "logo")
    entradas: list[str] = []
    extras: list[tuple[int, float, bool]] = []
    if calidad == "master" and intro and intro.is_file():
        s = sondear(intro)
        entradas += ["-i", str(intro)]
        extras.append((0, s["duracion"], s["audio"]))
    primera = len(extras)
    for b in bloques:
        v = ruta(b["video"])
        pre_roll = min(2.0, b["in_s"])
        b["_off"] = pre_roll
        b["_audio"] = fuentes[str(v)]["audio"]
        entradas += ["-ss", f"{b['in_s'] - pre_roll:.3f}", "-t", f"{b['dur_s'] + pre_roll + 1:.3f}", "-i", str(v)]
    idx = primera + len(bloques)
    if calidad == "master" and outro and outro.is_file():
        s = sondear(outro)
        entradas += ["-i", str(outro)]
        extras.append((idx, s["duracion"], s["audio"]))
        idx += 1
    idx_mosca = None
    if mosca and mosca.is_file():
        entradas += (["-stream_loop", "-1", "-i", str(mosca)] if mosca_modo == "video" else ["-i", str(mosca)])
        idx_mosca = idx
    fundido = float(pre.get("fundido_outro_s") or 0) if calidad == "master" else 0.0
    grafo = _grafo(bloques, ancho, alto, fps_txt, float(pre["crossfade_s"]), vertical, extras, primera, idx_mosca,
                   fundido, mosca_modo)
    if calidad == "preview":
        cod = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28", "-c:a", "aac", "-b:a", "128k", "-ar", "48000"]
    else:
        cod = ["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-fps_mode", "cfr"]
    destino.parent.mkdir(parents=True, exist_ok=True)
    if fundido > 0 and any(e[0] >= primera + len(bloques) for e in extras):
        cod += ["-shortest"]  # el audio del fundido viene rellenado: se corta donde termina el video
    cmd = ["ffmpeg", "-y", "-hide_banner", "-v", "error", *entradas, "-filter_complex", grafo,
           "-map", "[vout]", "-map", "[ac]", *cod, "-movflags", "+faststart", str(destino)]
    avisar(f"Renderizando {destino.name}…")
    r = _run(cmd)
    if r.returncode:
        raise ErrorEditor("ffmpeg falló: " + r.stderr.strip()[-400:])
    return destino


def preview(bloques: list[dict], pre: dict, destino: Path, vertical: bool = False, avisar=print) -> Path:
    """Etapa 2: 720p ultrafast para revisar ritmo y frases (sin intro/outro)."""
    return _armar(bloques, pre, destino, calidad="preview", vertical=vertical, avisar=avisar)


def master(bloques: list[dict], pre: dict, destino: Path, vertical: bool = False, avisar=print) -> dict:
    """Etapa 3: alta calidad con intro/outro de la sección. Verifica que audio y video midan lo mismo (< 0,05 s)."""
    _armar(bloques, pre, destino, calidad="master", vertical=vertical, avisar=avisar)
    return verificar(destino)


def verificar(archivo: Path) -> dict:
    r = _run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration:format=duration",
              "-of", "json", str(archivo)])
    d = json.loads(r.stdout or "{}")
    dv = next((float(s["duration"]) for s in d.get("streams", []) if s.get("codec_type") == "video" and s.get("duration")), 0.0)
    da = next((float(s["duration"]) for s in d.get("streams", []) if s.get("codec_type") == "audio" and s.get("duration")), 0.0)
    return {"archivo": str(archivo), "video_s": round(dv, 3), "audio_s": round(da, 3),
            "diferencia_s": round(abs(dv - da), 3), "sincro_ok": abs(dv - da) < 0.05}


# ---------------------------------------------------------------- XML para Premiere (FCP7 xmeml v4)
# Windows muestra algunas carpetas traducidas («Usuarios», «Descargas»), pero en disco se llaman en inglés: una ruta
# copiada de la barra del Explorador en español no existe para Premiere.
_CARPETAS_WINDOWS = {"usuarios": "Users", "descargas": "Downloads", "documentos": "Documents",
                     "escritorio": "Desktop", "imágenes": "Pictures", "imagenes": "Pictures", "música": "Music",
                     "musica": "Music", "vídeos": "Videos", "videos": "Videos", "archivos de programa": "Program Files",
                     "acceso público": "Public", "acceso publico": "Public", "público": "Public"}


def ruta_windows_real(texto: str) -> str:
    """Ruta de Windows con los nombres reales en disco: «C:\\Usuarios\\ana\\Descargas» → «C:/Users/ana/Downloads».
    Saca comillas y barras finales; acepta \\ o /. Solo traduce las carpetas de sistema (segundo nivel en adelante
    hasta la carpeta del usuario y sus carpetas estándar), nunca carpetas propias como «Videos» dentro de un proyecto."""
    t = (texto or "").strip().strip('"').strip("'").replace("\\", "/").rstrip("/")
    # prefijo de rutas largas de Windows (\\?\C:\... o \\?\UNC\servidor\...): Premiere no lo entiende en un pathurl
    if t.startswith("//?/UNC/"):
        t = "//" + t[8:]
    elif t.startswith("//?/") or t.startswith("//./"):
        t = t[4:]
    if not t:
        return ""
    partes = t.split("/")
    # C: / Usuarios / <usuario> / Descargas / ...  → solo las posiciones 1 y 3 son carpetas de sistema
    if len(partes) > 1 and partes[1].lower() in _CARPETAS_WINDOWS and partes[1].lower() in (
            "usuarios", "archivos de programa"):
        partes[1] = _CARPETAS_WINDOWS[partes[1].lower()]
    if len(partes) > 3 and partes[1] == "Users" and partes[3].lower() in _CARPETAS_WINDOWS:
        partes[3] = _CARPETAS_WINDOWS[partes[3].lower()]
    return "/".join(partes)


def url_windows(carpeta: str, nombre: str) -> str:
    """pathurl FCP7 para un archivo en otra computadora: file://localhost/C:/Users/.../archivo (codificado)."""
    r = ruta_windows_real(carpeta) + "/" + nombre
    return "file://localhost/" + quote(r, safe="/:")


def rutas_xml(pre: dict, formato: str, io: bool | None = None, mosca: bool | None = None,
              crudo: Path | None = None, web: dict | None = None) -> list[dict]:
    """La ruta exacta que el XML escribe para cada archivo, en formato Windows: [{"papel", "archivo", "ruta", "existe"}].

    Local (`crudo` = el video): rutas reales en disco y `existe` True / False.
    Web (`web` = {"nombre", "carpeta_crudo", "carpeta_marca"}): la carpeta que indicó el editor + el nombre; `existe`
    queda en None porque desde el servidor no se ve la compu del editor. Sin carpeta, `ruta` es None (el XML lleva
    solo el nombre y Premiere pide «Vincular medios»)."""
    r = piezas_marca(pre, formato, io, mosca)
    filas = []

    def fila(papel: str, p: Path | None, carpeta_web: str | None = None) -> None:
        if p is None:
            return
        if web is None:
            filas.append({"papel": papel, "archivo": p.name, "existe": p.is_file(),
                          "ruta": ruta_windows_real(str(p.resolve())).replace("/", "\\")})
        else:
            c = ruta_windows_real(carpeta_web or "")
            filas.append({"papel": papel, "archivo": p.name, "existe": None,
                          "ruta": (c + "/" + p.name).replace("/", "\\") if c else None})

    if web is None:
        fila("Video", crudo)
    else:
        fila("Video", Path(web["nombre"]), web.get("carpeta_crudo"))
    for papel, rol in (("Intro", "intro"), ("Outro", "outro"), ("Mosca", "mosca")):
        fila(papel, r[rol], (web or {}).get("carpeta_marca"))
    return filas


def _url(p: Path) -> str:
    return "file://localhost/" + quote(ruta_windows_real(str(p.resolve())), safe="/:")


def _rate(fps: float) -> tuple[int, str]:
    base = round(fps)
    ntsc = "TRUE" if abs(fps - base) > 0.01 else "FALSE"
    return base, ntsc


TAMANOS_SECUENCIA = {"h": (1920, 1080), "v": (1080, 1920)}


def xml_premiere(bloques: list[dict], pre: dict, destino: Path | None, nombre: str = "Recorte",
                 fuente: dict | None = None, formato: str | None = None) -> Path | str:
    """Secuencia FCP7 (xmeml 4) con los bloques en orden (y la intro/outro de la sección si existen), lista para
    importar en Premiere o DaVinci (Archivo → Importar). Un clip de video y dos de audio (estéreo) por bloque.

    `formato`: "h" (secuencia 1920 × 1080) o "v" (1080 × 1920); sin formato se toma la orientación del crudo. Si el
    crudo no tiene el tamaño de la secuencia, cada clip lleva la escala para llenar el cuadro (centrado).
    `fuente` (versión web, sin el video a mano): {"nombre", "fps", "ancho", "alto", "duracion"} del crudo. El XML
    apunta solo al nombre del archivo y Premiere pide ubicarlo («Vincular medios»); con fuente["marca"]=True suma la
    intro y el outro de la sección y con fuente["mosca"]=True la mosca en la pista V2 (también por nombre, con los
    datos de «meta» en presets.json). Las piezas salen de piezas_marca(): las del formato de la secuencia.
    Con `destino=None` devuelve el texto en vez de guardarlo. Sin bloques válidos no arma nada (ErrorEditor)."""
    from xml.sax.saxutils import escape

    # In siempre antes que Out (si un bloque viene dado vuelta, se ordena) y bloques con duración real
    bloques = [{**b, "in_s": min(float(b["in_s"]), float(b["out_s"])), "out_s": max(float(b["in_s"]), float(b["out_s"]))}
               for b in bloques]
    bloques = [b for b in bloques if b["out_s"] > b["in_s"]]
    if not bloques:
        raise ErrorEditor("No hay bloques para exportar: generá el corte (o cargá In y Out) antes de bajar el XML.")
    fuentes: dict[str, dict] = {}
    if fuente:
        info_v = {"duracion": float(fuente.get("duracion") or 0), "ancho": int(fuente["ancho"]),
                  "alto": int(fuente["alto"]), "fps": float(fuente["fps"]), "audio": True, "muestreo": 48000}
        info_v["duracion"] = max(info_v["duracion"], max(b["out_s"] for b in bloques) + 1)
        bloques = [{**b, "video": fuente["nombre"]} for b in bloques]
        fuentes[fuente["nombre"]] = info_v
        _ruta = Path
    else:
        _ruta = ruta
        for b in bloques:
            v = ruta(b["video"])
            fuentes.setdefault(str(v), sondear(v))
    info0 = fuentes[str(_ruta(bloques[0]["video"]))]
    tb, ntsc = _rate(info0["fps"])
    fps = info0["fps"]
    if formato not in TAMANOS_SECUENCIA:
        formato = "v" if info0["alto"] > info0["ancho"] else "h"
    sec_w, sec_h = TAMANOS_SECUENCIA[formato]
    vertical = formato == "v"
    items: list[tuple[Path, dict, float, float, str, str]] = []  # (archivo, info, in_s, out_s, nombre, papel)
    # intro, outro y mosca: las del formato de la secuencia, con el mismo buscador que el Render Master. En la web
    # entran solo si se piden (fuente["marca"] / fuente["mosca"]) y Premiere las vincula por nombre.
    marca = piezas_marca(pre, formato, io=fuente.get("marca", False) if fuente else None,
                         mosca=fuente.get("mosca", False) if fuente else None)
    intro, outro, mosca = marca["intro"], marca["outro"], marca["mosca"]

    def _info(p: Path) -> dict | None:
        if fuente or p.suffix.lower() in EXT_MARCA_IMG:
            return info_pieza(p)
        return sondear(p) if p.is_file() else None

    si = _info(intro) if intro else None
    if si:
        items.append((intro, si, 0.0, si["duracion"], "Intro", "intro"))
    for b in bloques:
        v = _ruta(b["video"])
        items.append((v, fuentes[str(v)], b["in_s"], b["out_s"], f"{b['n']:02d} {b.get('rol') or 'bloque'}", "bloque"))
    so = _info(outro) if outro else None
    if so:
        items.append((outro, so, 0.0, so["duracion"], "Outro", "outro"))
    if not fuente:  # local: nunca escribir una ruta a un archivo que no está
        faltan = [str(p) for p in dict.fromkeys(i[0] for i in items) if not p.is_file()]
        if mosca and not mosca.is_file():
            faltan.append(str(mosca))
        if faltan:
            raise ErrorEditor("No armé el XML porque estos archivos no están en disco: " + "; ".join(faltan))
    ids: dict[str, str] = {}
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    tc0 = f"<timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>"

    def archivo_xml(p: Path, info: dict, cuadros: int | None = None) -> str:
        """El archivo declara SU velocidad (la intro y el outro van a 30 cps aunque el crudo sea de 25)."""
        if str(p) in ids:
            return f'<file id="{ids[str(p)]}"/>'
        fid = f"file-{len(ids) + 1}"
        ids[str(p)] = fid
        f_fps = float(info.get("fps") or fps)
        f_tb, f_ntsc = _rate(f_fps)
        f_rate = f"<rate><timebase>{f_tb}</timebase><ntsc>{f_ntsc}</ntsc></rate>"
        frames = cuadros or max(1, int(round(info["duracion"] * f_fps)))
        audio = (f"<audio><samplecharacteristics><depth>16</depth><samplerate>{info['muestreo']}</samplerate>"
                 f"</samplecharacteristics><channelcount>2</channelcount></audio>") if info["audio"] else ""
        if not fuente:
            url = escape(_url(p))
        else:  # web: con la carpeta que indicó el editor, ruta completa; si no, solo el nombre («Vincular medios»)
            carpeta = fuente.get("carpeta_crudo" if p.name == fuente["nombre"] else "carpeta_marca") or ""
            url = escape(url_windows(carpeta, p.name) if carpeta.strip() else p.name)
        return (f'<file id="{fid}"><name>{escape(p.name)}</name><pathurl>{url}</pathurl>{f_rate}'
                f"<duration>{frames}</duration><timecode>{f_rate}<string>00:00:00:00</string><frame>0</frame>"
                f"<displayformat>NDF</displayformat></timecode>"
                f"<media><video><samplecharacteristics>{f_rate}<width>{info['ancho']}</width><height>{info['alto']}</height>"
                f"<pixelaspectratio>square</pixelaspectratio></samplecharacteristics></video>{audio}</media></file>")

    def escala(info: dict) -> str:
        """Llenar el cuadro de la secuencia (centrado): 1920×1080 en vertical → 177,78 %; 4K en HD → 50 %."""
        w, h = int(info.get("ancho") or 0), int(info.get("alto") or 0)
        if not w or not h or (w, h) == (sec_w, sec_h):
            return ""
        valor = round(max(sec_w / w, sec_h / h) * 100, 2)
        return ("<filter><effect><name>Basic Motion</name><effectid>basic</effectid><effectcategory>motion"
                "</effectcategory><effecttype>motion</effecttype><mediatype>video</mediatype>"
                '<parameter authoringApp="PremierePro"><parameterid>scale</parameterid><name>Scale</name>'
                f"<valuemin>0</valuemin><valuemax>1000</valuemax><value>{valor}</value></parameter></effect></filter>")

    v_clips, a1, a2 = [], [], []
    t = 0
    ini_cuerpo = fin_cuerpo = None
    for k, (p, info, i_s, o_s, nom, papel) in enumerate(items, 1):
        fi, fo = int(round(i_s * fps)), int(round(o_s * fps))
        largo = fo - fi
        if largo <= 0:
            continue
        total_src = max(fo, int(round(info["duracion"] * fps)))
        comun = (f"<name>{escape(nom)}</name><enabled>TRUE</enabled><duration>{total_src}</duration>"
                 f"{rate}<start>{t}</start><end>{t + largo}</end><in>{fi}</in><out>{fo}</out>")
        v_clips.append(f'<clipitem id="v{k}">{comun}{archivo_xml(p, info)}{escala(info)}</clipitem>')
        if info["audio"]:
            for pista, lista in ((1, a1), (2, a2)):
                lista.append(f'<clipitem id="a{pista}-{k}">{comun}<file id="{ids[str(p)]}"/>'
                             f"<sourcetrack><mediatype>audio</mediatype><trackindex>{pista}</trackindex></sourcetrack></clipitem>")
        if papel == "bloque":
            ini_cuerpo = t if ini_cuerpo is None else ini_cuerpo
            fin_cuerpo = t + largo
        t += largo
    if t <= 0:
        raise ErrorEditor("Los bloques no tienen duración: revisá que cada Out sea posterior a su In.")
    # mosca: pista V2, solo sobre el cuerpo (del final de la intro al inicio del outro). Una mosca animada se repite
    # en bucle hasta cubrirlo; una PNG va en un solo clip. Tiene que venir en cuadro completo (ya ubicada).
    m_clips = []
    if mosca and ini_cuerpo is not None and mosca_en_cuadro(mosca, formato):
        largo_c = fin_cuerpo - ini_cuerpo
        im = _info(mosca) or {}
        if mosca.suffix.lower() in EXT_MARCA_IMG:
            info_m = {**im, "duracion": largo_c / fps, "fps": fps, "audio": False}
            m_clips.append(f'<clipitem id="m1"><name>Mosca</name><enabled>TRUE</enabled><duration>{largo_c}</duration>'
                           f"{rate}<start>{ini_cuerpo}</start><end>{fin_cuerpo}</end><in>0</in><out>{largo_c}</out>"
                           f"{archivo_xml(mosca, info_m, largo_c)}{escala(info_m)}</clipitem>")
        elif im.get("duracion"):
            info_m = {**im, "audio": False}
            vuelta = max(1, int(round(im["duracion"] * fps)))
            pos, n = ini_cuerpo, 0
            while pos < fin_cuerpo:
                n += 1
                largo_m = min(vuelta, fin_cuerpo - pos)
                m_clips.append(f'<clipitem id="m{n}"><name>Mosca</name><enabled>TRUE</enabled><duration>{vuelta}'
                               f"</duration>{rate}<start>{pos}</start><end>{pos + largo_m}</end><in>0</in>"
                               f"<out>{largo_m}</out>{archivo_xml(mosca, info_m)}{escala(info_m)}</clipitem>")
                pos += largo_m
    pista_mosca = f"<track>{''.join(m_clips)}</track>" if m_clips else ""
    attrs = (f'id="seq-1" MZ.Sequence.PreviewFrameSizeWidth="{sec_w}" MZ.Sequence.PreviewFrameSizeHeight="{sec_h}"')
    xml = (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence {attrs}>'
           f"<name>{escape(nombre)}</name><duration>{t}</duration>{rate}{tc0}<in>-1</in><out>-1</out>"
           f"<media><video><format><samplecharacteristics>{rate}<width>{sec_w}</width><height>{sec_h}</height>"
           f"<anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none"
           f"</fielddominance></samplecharacteristics></format><track>{''.join(v_clips)}</track>{pista_mosca}</video>"
           f"<audio><numOutputChannels>2</numOutputChannels><format><samplecharacteristics><depth>16</depth>"
           f"<samplerate>48000</samplerate></samplecharacteristics></format>"
           f"<track>{''.join(a1)}</track><track>{''.join(a2)}</track></audio></media></sequence></xmeml>\n")
    problemas = revisar_xml(xml)
    if problemas:
        raise ErrorEditor("El XML no pasó el control y no se exportó: " + "; ".join(problemas[:4]))
    if destino is None:
        return xml
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(xml, encoding="utf-8")
    return destino


def revisar_xml(texto: str) -> list[str]:
    """Control del XML armado: en cada clip In < Out y Out − In = End − Start; la pista V1 arranca en 0 y va sin huecos
    ni encimados; la duración de la secuencia es el final del último clip; cada archivo tiene ruta y ninguna lleva el
    prefijo de rutas largas de Windows ni carpetas traducidas. Devuelve la lista de problemas (vacía si está bien)."""
    import xml.etree.ElementTree as ET

    mal = []
    try:
        seq = ET.fromstring(texto.split("\n", 2)[-1]).find("sequence")
    except ET.ParseError as e:
        return [f"XML mal formado ({e})"]
    pistas = seq.findall("media/video/track")
    for n, pista in enumerate(pistas + seq.findall("media/audio/track"), 1):
        for c in pista.findall("clipitem"):
            i, o, a, z = (int(c.findtext(k)) for k in ("in", "out", "start", "end"))
            if not i < o:
                mal.append(f"«{c.findtext('name')}» tiene In {i} y Out {o}")
            if o - i != z - a:
                mal.append(f"«{c.findtext('name')}» dura distinto en el origen ({o - i}) y en la línea de tiempo ({z - a})")
    t = 0
    for c in pistas[0].findall("clipitem") if pistas else []:
        a, z = int(c.findtext("start")), int(c.findtext("end"))
        if a != t:
            mal.append(f"V1: «{c.findtext('name')}» arranca en {a} y el clip anterior termina en {t}")
        t = z
    if int(seq.findtext("duration")) != t:
        mal.append(f"la secuencia dice {seq.findtext('duration')} cuadros y el último clip termina en {t}")
    for fl in seq.iter("file"):
        url = fl.findtext("pathurl")
        if fl.find("pathurl") is None and fl.find("name") is not None:
            mal.append(f"{fl.findtext('name')} no tiene ruta")
        if url and ("%5C%5C%3F" in url or "/?/" in url or "/Usuarios/" in url or "/Descargas/" in url):
            mal.append(f"ruta con prefijo o carpeta traducida: {url}")
    return mal


def srt_capcut(bloques: list[dict], titulo: str = "Recorte") -> str:
    """Guía de cortes para CapCut (no lee XML): un subtítulo por bloque con los tiempos del crudo. Se importa sobre el
    video original y marca dónde arranca y termina cada bloque."""
    def t_srt(s: float) -> str:
        s = max(0.0, s)
        ms = int(round(s * 1000))
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"

    out = []
    for k, b in enumerate(sorted(bloques, key=lambda x: x["in_s"]), 1):
        texto = (b.get("texto") or "").strip()
        texto = (texto[:160] + "…") if len(texto) > 160 else texto
        cab = f"BLOQUE {b['n']:02d} · {(b.get('rol') or 'bloque').upper()} · {b['out_s'] - b['in_s']:.1f} s".replace(".", ",")
        out.append(f"{k}\n{t_srt(b['in_s'])} --> {t_srt(b['out_s'])}\n{cab}" + (f"\n{texto}" if texto else "") + "\n")
    return "\n".join(out)


def _tc_cuadros(t: float, fps: float) -> str:
    base = round(fps)
    f = int(round(t * fps))
    return f"{f // (3600 * base):02d}:{f // (60 * base) % 60:02d}:{f // base % 60:02d}:{f % base:02d}"


def edl(bloques: list[dict], fps: float, clip: str, titulo: str = "Recorte") -> str:
    """Lista de cortes CMX3600 (.edl): la importan Premiere, DaVinci y Avid. Cada bloque = un evento de video y
    audio sobre el mismo crudo, uno detrás del otro en la secuencia."""
    rollo = re.sub(r"[^A-Za-z0-9]", "", Path(clip).stem.upper())[:8] or "AX"
    lineas = [f"TITLE: {titulo[:70]}", "FCM: NON-DROP FRAME", ""]
    t = 0.0
    for i, b in enumerate(bloques, 1):
        dur = b["out_s"] - b["in_s"]
        lineas.append(f"{i:03d}  {rollo:<8} AA/V  C        {_tc_cuadros(b['in_s'], fps)} {_tc_cuadros(b['out_s'], fps)} "
                      f"{_tc_cuadros(t, fps)} {_tc_cuadros(t + dur, fps)}")
        lineas.append(f"* FROM CLIP NAME: {clip}")
        if b.get("rol"):
            lineas.append(f"* COMMENT: {b['n']:02d} {b['rol']}")
        lineas.append("")
        t += dur
    return "\r\n".join(lineas) + "\r\n"


# ---------------------------------------------------------------- consola
def _main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Editor asistido por secciones (Ámbito).")
    ap.add_argument("etapa", choices=["analizar", "preview", "xml", "master"])
    ap.add_argument("archivo", help="VIDEO para analizar; CORTES.json para las otras etapas")
    ap.add_argument("--seccion", default="enfoques")
    ap.add_argument("--vertical", action="store_true")
    ap.add_argument("--forzar", action="store_true", help="vuelve a analizar aunque haya caché")
    a = ap.parse_args()
    if a.etapa == "analizar":
        d = analizar(a.archivo, forzar=a.forzar)
        print(f"{len(d['palabras'])} palabras, {len(d['silencios'])} silencios, {d['duracion']:.1f} s. {d['aviso']}")
        return
    pre = preset(a.seccion)
    base, crudos = leer_cortes(a.archivo)
    base_abs = str(ruta(base) or "")
    an = analizar(base_abs) if base_abs else {}
    bloques = validar(crudos, an, pre, base_abs)
    for b in bloques:
        print(f"{b['n']:02d} {tc(b['in_s'])} → {tc(b['out_s'])} ({b['dur_s']:.2f} s) {b['rol']}  {'; '.join(b['avisos'])}")
    print(f"Total: {sum(b['dur_s'] for b in bloques):.2f} s")
    video = ruta(bloques[0]["video"])
    out = salidas_dir(video)
    tag = f"{video.stem}_{a.seccion}" + ("_vertical" if a.vertical else "")
    if a.etapa == "preview":
        print(preview(bloques, pre, out / f"{tag}_preview.mp4", a.vertical))
    elif a.etapa == "xml":
        print(xml_premiere(bloques, pre, out / f"{tag}.xml", tag))
    else:
        print(json.dumps(master(bloques, pre, out / f"{tag}_master.mp4", a.vertical), ensure_ascii=False))


if __name__ == "__main__":
    try:
        _main()
    except ErrorEditor as e:
        sys.exit(f"Error: {e}")
