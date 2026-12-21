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
           fundido_outro: float = 0.0) -> str:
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
    if mosca is not None:
        # la mosca va solo sobre el contenido: la intro y el outro ya traen su marca (una sola por pieza)
        # un isotipo se escala por alto; un logotipo apaisado (más de 2:1), por ancho, para que no tape la imagen
        lado = min(ancho, alto)
        partes.append(f"[{mosca}:v]scale=w='if(gt(iw/ih,2),{lado // 5},-1)':h='if(gt(iw/ih,2),-1,{max(lado // 14, 40)})'"
                      f"[mo];[vc][mo]overlay=W-w-{ancho // 30}:{alto // 30}:"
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
    sufijo = "_vertical" if vertical else ""
    intro = ruta(pre.get("intro" + sufijo))
    outro = ruta(pre.get("outro" + sufijo))
    mosca = ruta(pre.get("mosca")) if calidad == "master" else None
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
        entradas += ["-i", str(mosca)]
        idx_mosca = idx
    fundido = float(pre.get("fundido_outro_s") or 0) if calidad == "master" else 0.0
    grafo = _grafo(bloques, ancho, alto, fps_txt, float(pre["crossfade_s"]), vertical, extras, primera, idx_mosca,
                   fundido)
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
def _url(p: Path) -> str:
    return "file://localhost/" + quote(str(p.resolve()).replace("\\", "/"), safe="/:")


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
    intro y el outro de la sección (también por nombre, con los datos de «meta» en presets.json).
    Con `destino=None` devuelve el texto en vez de guardarlo. Sin bloques válidos no arma nada (ErrorEditor)."""
    from xml.sax.saxutils import escape

    bloques = [b for b in bloques if float(b["out_s"]) > float(b["in_s"])]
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
    items: list[tuple[Path, dict, float, float, str]] = []  # (archivo, info, in_s, out_s, nombre)
    suf = "_vertical" if vertical and pre.get("intro_vertical") else ""
    if fuente:
        # en la web, intro y outro entran solo si se piden (marca=True): Premiere los vincula por nombre
        intro, outro = ((Path(pre["intro" + suf]) if pre.get("intro" + suf) else None,
                         Path(pre["outro" + suf]) if pre.get("outro" + suf) else None) if fuente.get("marca")
                        else (None, None))
    else:
        intro, outro = ruta(pre.get("intro" + suf)), ruta(pre.get("outro" + suf))

    def _info(p: Path, rel: str) -> dict | None:
        if fuente:
            return meta_pieza(rel)
        return sondear(p) if p.is_file() else None

    si = _info(intro, pre.get("intro" + suf)) if intro else None
    if si:
        items.append((intro, si, 0.0, si["duracion"], "Intro"))
    for b in bloques:
        v = _ruta(b["video"])
        items.append((v, fuentes[str(v)], b["in_s"], b["out_s"], f"{b['n']:02d} {b.get('rol') or 'bloque'}"))
    so = _info(outro, pre.get("outro" + suf)) if outro else None
    if so:
        items.append((outro, so, 0.0, so["duracion"], "Outro"))
    ids: dict[str, str] = {}
    rate = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    tc0 = f"<timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>"

    def archivo_xml(p: Path, info: dict) -> str:
        if str(p) in ids:
            return f'<file id="{ids[str(p)]}"/>'
        fid = f"file-{len(ids) + 1}"
        ids[str(p)] = fid
        frames = max(1, int(round(info["duracion"] * fps)))
        audio = (f"<audio><samplecharacteristics><depth>16</depth><samplerate>{info['muestreo']}</samplerate>"
                 f"</samplecharacteristics><channelcount>2</channelcount></audio>") if info["audio"] else ""
        url = escape(p.name) if fuente else escape(_url(p))
        return (f'<file id="{fid}"><name>{escape(p.name)}</name><pathurl>{url}</pathurl>{rate}'
                f"<duration>{frames}</duration>{tc0}"
                f"<media><video><samplecharacteristics>{rate}<width>{info['ancho']}</width><height>{info['alto']}</height>"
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
    for k, (p, info, i_s, o_s, nom) in enumerate(items, 1):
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
        t += largo
    if t <= 0:
        raise ErrorEditor("Los bloques no tienen duración: revisá que cada Out sea posterior a su In.")
    attrs = (f'id="seq-1" MZ.Sequence.PreviewFrameSizeWidth="{sec_w}" MZ.Sequence.PreviewFrameSizeHeight="{sec_h}"')
    xml = (f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence {attrs}>'
           f"<name>{escape(nombre)}</name><duration>{t}</duration>{rate}{tc0}<in>-1</in><out>-1</out>"
           f"<media><video><format><samplecharacteristics>{rate}<width>{sec_w}</width><height>{sec_h}</height>"
           f"<anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio><fielddominance>none"
           f"</fielddominance></samplecharacteristics></format><track>{''.join(v_clips)}</track></video>"
           f"<audio><numOutputChannels>2</numOutputChannels><format><samplecharacteristics><depth>16</depth>"
           f"<samplerate>48000</samplerate></samplecharacteristics></format>"
           f"<track>{''.join(a1)}</track><track>{''.join(a2)}</track></audio></media></sequence></xmeml>\n")
    if destino is None:
        return xml
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(xml, encoding="utf-8")
    return destino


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
