"""
Pestaña Audiovisual: Recorte rápido, Proyectos y Media Kits (el Analista de audio sigue en app.py).

Recorte rápido usa herramientas/editor_secciones/editor.py, que trabaja con los videos de la computadora de edición:
elegir sección (preset), carpeta y video → analizar una sola vez (audio liviano + transcripción + silencios, en caché)
→ bloques (a mano o propuestos con IA por services/ai_client.py) → preview 720p, XML para Premiere o master en alta.
En Render no hay videos ni ffmpeg para esto: la vista lo explica y no se rompe.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import streamlit as st

import iconos
from herramientas.editor_secciones import editor as ed

log = logging.getLogger(__name__)
CARPETA_DEFECTO = os.getenv("AMBITO_CARPETA_VIDEOS", "contenidos/Videos")
# editor local descargable (sin claves ni el resto de la plataforma): la propuesta con IA se arma en la web
EDITOR_LOCAL = bool(os.getenv("AMBITO_EDITOR_LOCAL"))
EN_SERVIDOR = bool(os.getenv("RENDER"))


def _barra(titulo: str, sub: str) -> None:
    st.markdown(iconos.barra(titulo, sub, "video"), unsafe_allow_html=True)


def _aviso_servidor(que: str) -> bool:
    """En Render los videos no están: se explica en una línea y se corta la vista."""
    if EN_SERVIDOR:
        st.info(f"{que} trabaja con los videos de la computadora de edición. Abrí la app en esa compu "
                "(la versión local) para usarlo; en la web no hay crudos ni render.", icon=":material/computer:")
        return True
    if not ed.hay_ffmpeg():
        st.warning("Falta ffmpeg en esta computadora: sin él no se puede analizar ni renderizar.", icon=":material/warning:")
        return True
    return False


def _mb(p: Path) -> str:
    try:
        return f"{p.stat().st_size / 1e6:,.0f} MB".replace(",", ".")
    except OSError:
        return "—"


# ---------------------------------------------------------------- Recorte rápido
def _archivo_cortes(video: Path) -> Path:
    return video.parent / ed.CACHE / f"{video.stem}_cortes.json"


def _cargar_bloques(video: Path) -> list[dict]:
    f = _archivo_cortes(video)
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8")).get("bloques", [])
        except (OSError, ValueError):
            log.warning("cortes ilegibles: %s", f)
    return []


def _guardar_bloques(video: Path, bloques: list[dict]) -> None:
    f = _archivo_cortes(video)
    f.parent.mkdir(exist_ok=True)
    f.write_text(json.dumps({"video": str(video), "bloques": bloques}, ensure_ascii=False, indent=1), encoding="utf-8")


ESQUEMA_BLOQUES = {
    "type": "object",
    "properties": {"bloques": {"type": "array", "items": {
        "type": "object",
        "properties": {"desde": {"type": "integer"}, "hasta": {"type": "integer"}, "rol": {"type": "string"}},
        "required": ["desde", "hasta", "rol"]}}},
    "required": ["bloques"],
}
SISTEMA_BLOQUES = (
    "Sos editor de video de Ámbito. Recibís las frases numeradas de una entrevista con su tiempo. Elegí bloques "
    "de frases CONSECUTIVAS (desde y hasta son números de frase, inclusive) que armen un corte fluido: arranque con "
    "la frase más potente (gancho), ideas completas, sin muletillas ni repeticiones, cierre con peso. Los bloques "
    "van en el orden en que se verán (pueden saltar en el tiempo). Respetá la duración objetivo (±10 %), TODAS las "
    "reglas fijas de la sección, el enfoque, la limpieza pedida y las indicaciones de la persona. rol: una palabra "
    "(gancho, contexto, idea, cierre…). Respondé solo el JSON."
)


def _ajustar_a_objetivo(res: list[dict], objetivo: float, margen: float = 1.3) -> tuple[list[dict], int]:
    """Si la propuesta se pasa más de un 30 % del objetivo, saca bloques del medio (los más largos primero) y conserva
    el primero (gancho) y el último (cierre). Devuelve (bloques, cuántos sacó)."""
    res = list(res)
    total = lambda: sum(b["out"] - b["in"] for b in res)  # noqa: E731
    sacados = 0
    while len(res) > 2 and total() > objetivo * margen:
        medio = max(range(1, len(res) - 1), key=lambda i: res[i]["out"] - res[i]["in"])
        if total() - (res[medio]["out"] - res[medio]["in"]) < objetivo * 0.7:
            break
        res.pop(medio)
        sacados += 1
    return res, sacados


def _proponer(frases: list[dict], objetivo: float, indicacion: str, extra: str = "") -> tuple[list[dict], str]:
    """IA por el orquestador central; si no responde, reparto local: las frases más largas en orden hasta el objetivo.
    `extra`: reglas fijas activas de la sección + enfoque + limpieza + indicaciones (recorte_editorial.instrucciones)."""
    from services import ai_client

    lineas = "\n".join(f"{i}. [{f['ini']:.1f}-{f['fin']:.1f}] {f['texto']}" for i, f in enumerate(frases))
    pedido = extra or f"INDICACIÓN: {indicacion or 'sin indicación'}"
    contenido = f"DURACIÓN OBJETIVO: {objetivo:.0f} segundos\n\n{pedido}\n\nFRASES:\n{lineas[:60000]}"
    try:
        datos, motor = ai_client.pedir_json(SISTEMA_BLOQUES, contenido, ESQUEMA_BLOQUES, perfil="redaccion",
                                            max_tokens=4000)
        res = []
        for b in datos.get("bloques", []):
            a, z = int(b["desde"]), int(b["hasta"])
            if 0 <= a <= z < len(frases):
                res.append({"in": round(frases[a]["ini"], 3), "out": round(frases[z]["fin"], 3),
                             "rol": str(b.get("rol", ""))[:20]})
        if res:
            res, sacados = _ajustar_a_objetivo(res, objetivo)
            extra = (f" Saqué {sacados} bloque{'s' if sacados > 1 else ''} del medio para acercarla a la duración "
                     "objetivo." if sacados else "")
            return res, f"Propuesta de la IA ({motor}).{extra}"
    except Exception:
        log.warning("recorte: la IA no propuso bloques", exc_info=True)
    orden = sorted(range(len(frases)), key=lambda i: frases[i]["fin"] - frases[i]["ini"], reverse=True)
    elegidas, total = [], 0.0
    for i in orden:
        if total >= objetivo:
            break
        elegidas.append(i)
        total += frases[i]["fin"] - frases[i]["ini"]
    res = [{"in": round(frases[i]["ini"], 3), "out": round(frases[i]["fin"], 3), "rol": "idea"} for i in sorted(elegidas)]
    return res, "La IA no respondió: propuesta local con las frases más largas, en orden. Revisala."


def _programas() -> dict[str, Path]:
    """Premiere y CapCut instalados en esta compu (rutas típicas de Windows)."""
    import glob

    pf = [os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)")]
    loc = os.getenv("LOCALAPPDATA", "")
    candidatos = {
        "Premiere": [g for b in pf for g in sorted(glob.glob(os.path.join(b, "Adobe", "Adobe Premiere Pro*",
                                                                          "Adobe Premiere Pro.exe")), reverse=True)],
        "CapCut": [os.path.join(loc, "CapCut", "Apps", "CapCut.exe")]
                  + [g for b in pf for g in glob.glob(os.path.join(b, "CapCut", "CapCut.exe"))],
    }
    return {k: Path(v[0]) for k, lista in candidatos.items() if (v := [x for x in lista if x and os.path.isfile(x)])}


def _abrir(ruta: Path, *args: str) -> None:
    import subprocess

    try:
        if args or ruta.suffix.lower() == ".exe":
            subprocess.Popen([str(ruta), *args], close_fds=True)
        else:
            os.startfile(str(ruta))  # carpeta o archivo con su programa predeterminado
    except (OSError, AttributeError) as e:
        st.error(f"No se pudo abrir {ruta.name}: {e}")


def _importar_web(video: Path, clave: str) -> None:
    """Cortes preparados en la web (Recorte rápido → Preparar cortes) aplicados a este crudo."""
    with st.popover("Importar cortes de la web", icon=":material/upload_file:", width="stretch"):
        st.caption("El archivo «Cortes para la app local» (.json) que se baja en la versión web.")
        arch = st.file_uploader("Cortes (.json)", type=["json"], key=f"rr_json::{video}", label_visibility="collapsed")
        if arch is not None and st.button("Usar estos cortes", icon=":material/check:", key=f"rr_json_ok::{video}"):
            try:
                d = json.loads(arch.getvalue().decode("utf-8-sig"))
                nuevos = [{"rol": str(b.get("rol", ""))[:20], "in": str(b["in"]), "out": str(b["out"])}
                          for b in d.get("bloques", [])]
                if not nuevos:
                    raise ValueError("no trae bloques")
            except (ValueError, KeyError, TypeError) as e:
                st.error(f"Ese archivo no tiene cortes válidos ({e}).")
                return
            s = st.session_state
            s[clave] = nuevos
            s[clave + "::v"] = s.get(clave + "::v", 0) + 1
            _guardar_bloques(video, nuevos)
            crudo = d.get("video") or ""
            s["rr_nota"] = (f"Importados {len(nuevos)} bloques de la web"
                            + (f" (preparados para {crudo})." if crudo and crudo != video.name else "."))
            st.rerun()


def _kit_descargas(pre: dict, seccion: str) -> None:
    """Kit de marca de la sección para descargar (qué se aplica se elige en «Reglas editoriales aplicadas»)."""
    from audiovisual import presets_video as pv

    if pv.tiene_kit(pre):
        with st.expander(f"Kit de marca · {pre.get('nombre', seccion)} (descargas)", icon=":material/branding_watermark:"):
            pv.kit(seccion, pre, "rr_kit")


def _con_marca(pre: dict, io: bool, mosca: bool) -> dict:
    """Qué piezas de marca se usan: el buscador (ed.piezas_marca) elige los archivos según el formato."""
    return {**pre, "usar_io": io, "usar_mosca": mosca}


def _tabla_rutas(filas: list[dict]) -> str:
    """Rutas exactas que va a escribir el XML, con su estado."""
    from html import escape

    def estado(f: dict) -> str:
        if f["ruta"] is None and f["papel"] == "Video":
            return '<span class="amb-rr-neutro">lo ubicás al abrir («Vincular medios»)</span>'
        if f["ruta"] is None:
            return '<span class="amb-rr-neutro">del kit · al lado del .xml</span>'
        if f["existe"] is None:
            return '<span class="amb-rr-dudoso">revisá que esté ahí</span>'
        return '<span class="amb-rr-ok">está</span>' if f["existe"] else '<span class="amb-rr-mal">no está</span>'

    cuerpo = "".join(f"<tr><td><b>{escape(f['papel'])}</b></td><td><code>{escape(f['ruta'] or f['archivo'])}</code>"
                     f"</td><td>{estado(f)}</td></tr>" for f in filas)
    return f'<table class="amb-rr-rutas">{cuerpo}</table>'


def _linea_marca(pre: dict, fmts: list[str], video: Path | None = None) -> None:
    """Una línea por formato con los archivos que se van a usar, su ruta exacta en disco y aviso si falta alguno."""
    for f in fmts:
        linea, avisos = ed.resumen_marca(pre, f)
        st.html(f'<p class="amb-rr-marca"><b>{"Vertical" if f == "v" else "Horizontal"}</b> · {linea}</p>')
        filas = ed.rutas_xml(pre, f, crudo=video)
        st.html(_tabla_rutas(filas))
        for a in avisos:
            st.warning(a, icon=":material/warning:")
        faltan = [x["ruta"] for x in filas if x["existe"] is False]
        if faltan:
            st.error("Estos archivos no están en disco y el XML no se va a armar: " + "; ".join(faltan),
                     icon=":material/error:")


FORMATOS = {"h": "Horizontal (16:9)", "v": "Vertical (9:16)", "a": "Ambos"}


def nombre_secuencia(pre: dict, seccion: str, fmt: str) -> str:
    """Nombre claro para la secuencia de Premiere: Enfoques_Horizontal_Corte / Enfoques_Vertical_Corte."""
    import re

    base = re.sub(r"[^\w]+", "_", pre.get("nombre", seccion)).strip("_") or "Recorte"
    return f"{base}_{'Vertical' if fmt == 'v' else 'Horizontal'}_Corte"


def _formatos(sel: str | None) -> list[str]:
    return ["h", "v"] if sel == "a" else [sel or "h"]


def _rango(pre: dict, fmt: str) -> tuple[float, float]:
    """Duración objetivo por formato: vertical según el preset; horizontal de la mitad al total del preset
    (Enfoques: 240 s → 2 a 4 min)."""
    if fmt == "v":
        dv = pre.get("duracion_vertical_s") or [45, 60]
        a, b = (list(dv) * 2)[:2] if isinstance(dv, list) else (float(dv), float(dv))
        return float(a), float(b)
    h = float(pre.get("duracion_horizontal_s") or 240)
    return h / 2, h


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{int(round(t % 60)):02d}"


def _guia() -> None:
    pasos = [("1", "Elegí el video y el formato", "Horizontal 16:9 · Vertical 9:16"),
             ("2", "Definí los bloques", "Importar de la web · corte rápido acá · In / Out a mano"),
             ("3", "Exportar", "Vista previa · MP4 · XML para Premiere")]
    st.html('<ol class="amb-rr-pasos">' + "".join(
        f"<li><b>{n}</b><span><strong>{t}</strong><small>{d}</small></span></li>" for n, t, d in pasos) + "</ol>")


def _motor(nota: str) -> str:
    import re

    m = re.search(r"\(([^)]+)\)", nota or "")
    return m.group(1) if m else ("respaldo local" if "local" in (nota or "") else "corte rápido")


def _corte_rapido(an: dict, objetivo: float, union: float = 0.6) -> tuple[list[dict], str]:
    """Bloques iniciales sin transcripción: los tramos con voz entre silencios, en orden, hasta el objetivo.
    Las pausas cortas (respiraciones) no parten el tramo; si no hay pausas claras arma un tramo de prueba."""
    dur = float(an.get("duracion") or 0)
    sil = sorted([float(a), float(z)] for a, z in (an.get("silencios") or []))
    voz, t = [], 0.0
    for a, z in sil:
        if a - t > 0.05:
            voz.append([t, a])
        t = max(t, z)
    if dur - t > 0.05:
        voz.append([t, dur])
    unidos: list[list[float]] = []
    for a, z in voz:
        if unidos and a - unidos[-1][1] < union:
            unidos[-1][1] = z
        else:
            unidos.append([a, z])
    tramos = [x for x in unidos if x[1] - x[0] >= 2.0]
    if not tramos:
        a = next((z for a0, z in sil if a0 <= 0.05), 0.0)
        z = min(dur, a + objetivo) if dur else a + objetivo
        return ([{"rol": "prueba", "in": ed.tc(a), "out": ed.tc(z)}],
                f"No se encontraron pausas claras: armé un tramo de prueba de {_mmss(z - a)}. Ajustá In y Out en la tabla.")
    bloques, total = [], 0.0
    for a, z in tramos:
        resta = objetivo - total
        if resta < 2:
            break
        if z - a > resta + 8:  # tramo largo: se corta en la pausa interna más cercana al objetivo
            internas = [s for s, _ in sil if a + 2 < s < z - 0.5]
            if internas:
                z = min(internas, key=lambda s: abs(s - (a + resta)))
        bloques.append({"rol": "idea", "in": ed.tc(a), "out": ed.tc(z)})
        total += z - a
    bloques[0]["rol"] = "gancho"
    if len(bloques) > 1:
        bloques[-1]["rol"] = "cierre"
    return bloques, (f"Corte rápido armado con los silencios: {len(bloques)} bloques, {_mmss(total)} "
                     "(los tramos con voz en orden, sin las pausas largas). Revisalos en la tabla.")


def _voz_desde(t: float, an: dict) -> float:
    """Segundos hasta que alguien habla a partir de t (con palabras si hay transcripción; si no, con silencios)."""
    pal = an.get("palabras") or []
    if pal:
        w = next((w for w in pal if w["fin"] > t), None)
        return max(0.0, w["ini"] - t) if w else 0.0
    for a, z in an.get("silencios") or []:
        if a <= t < z:
            return z - t
    return 0.0


def _pill(estado: str, texto: str) -> str:
    return f'<span class="amb-rr-regla {estado}">{texto}</span>'


REGLAS = [("bordes", "Ajustar bordes al silencio", "No corta palabras: mueve In y Out a la pausa más cercana."),
          ("duracion", "Duración objetivo por formato", "Avisa si el corte queda corto o largo para el formato."),
          ("gancho", "Gancho en los primeros 3 segundos", "Avisa si el primer bloque arranca en silencio o tarde."),
          ("marca", "Intro y outro de la sección", "En el XML y en el Render Master (la vista previa va sin marca)."),
          ("mosca", "Mosca", "En el XML (pista V2) y en el Render Master, solo sobre el cuerpo: no pisa la intro ni el "
                             "outro. Si hay una mosca animada (.mov / .mp4) en la carpeta del kit, se usa esa.")]


def _reglas(pre: dict, seccion: str) -> tuple[dict, dict]:
    """Bloque compacto de reglas: devuelve qué está activo y un lugar para escribir el resultado de cada una."""
    hay_io = bool(pre.get("intro") or pre.get("outro"))
    hay_mosca = bool(pre.get("mosca"))
    activas, lugares = {}, {}
    with st.container(border=True, key="rr_reglas"):
        st.markdown(f"**Reglas editoriales aplicadas** · {pre.get('nombre', seccion)}")
        for k, titulo, ayuda in REGLAS:
            izq, der = st.columns([1.15, 1], vertical_alignment="center", gap="small")
            if k == "marca":
                activas[k] = izq.checkbox(titulo, value=hay_io, key=f"rr_io_{seccion}", disabled=not hay_io, help=ayuda)
            elif k == "mosca":
                activas[k] = izq.checkbox(titulo, value=bool(pre.get("mosca_por_defecto")), key=f"rr_mosca_{seccion}",
                                          disabled=not hay_mosca, help=ayuda)
            else:
                activas[k] = izq.checkbox(titulo, value=True, key=f"rr_r_{k}", help=ayuda)
            lugares[k] = der.empty()
        if not hay_io:
            lugares["marca"].html(_pill("na", "Esta sección no tiene intro ni outro cargados"))
        else:
            lugares["marca"].html(_pill("ok", "Se suman en el XML y el master") if activas["marca"]
                                  else _pill("na", "Apagada: el corte sale sin intro ni outro"))
        if not hay_mosca:
            lugares["mosca"].html(_pill("na", "Esta sección no tiene mosca cargada"))
        else:
            lugares["mosca"].html(_pill("ok", "Se suma en el XML y el master") if activas["mosca"]
                                  else _pill("na", "Apagada"))
    return activas, lugares


def _evaluar(lugares: dict, activas: dict, validos: list[dict], an: dict, pre: dict, fmts: list[str]) -> None:
    lug = lugares
    if activas["bordes"]:
        movidos = sum(1 for b in validos if any("se movió" in a for a in b["avisos"]))
        if not (an.get("palabras") or an.get("silencios")):
            lug["bordes"].html(_pill("aj", "Sin silencios detectados: no se puede verificar"))
        else:
            lug["bordes"].html(_pill("ok", f"Bordes ajustados en {movidos} de {len(validos)} bloques" if movidos
                                     else "Ningún borde cortaba una palabra"))
    else:
        lug["bordes"].html(_pill("na", "Apagada: se usan los In y Out tal cual"))
    total = sum(b["dur_s"] for b in validos)
    if activas["duracion"]:
        partes = []
        for f in fmts:
            a, z = _rango(pre, f)
            nombre = "Horizontal" if f == "h" else "Vertical"
            rango = f"{a / 60:.0f}–{z / 60:.0f} min" if f == "h" else f"{a:.0f}–{z:.0f} s"
            est = "ok" if a <= total <= z * 1.05 else "aj"
            dice = "en rango" if est == "ok" else ("corto" if total < a else "largo")
            partes.append(_pill(est, f"{nombre}: {_mmss(total)} · {dice} ({rango})"))
        lug["duracion"].html(" ".join(partes))
    else:
        lug["duracion"].html(_pill("na", "Sin control de duración"))
    if activas["gancho"]:
        espera = _voz_desde(validos[0]["in_s"], an)
        if espera > 1.5:
            lug["gancho"].html(_pill("no", f"La voz entra a los {espera:.1f} s: recortá el inicio del primer bloque".replace(".", ",", 1)))
        else:
            lug["gancho"].html(_pill("ok", f"La voz entra a los {espera:.1f} s".replace(".", ",")))
    else:
        lug["gancho"].html(_pill("na", "Sin control del gancho"))


def _analizar(video: Path) -> None:
    if st.button("Analizar video", icon=":material/graphic_eq:", type="primary", key="rr_analizar"):
        with st.status("Analizando…", expanded=True) as estado:
            try:
                ed.analizar(video, avisar=st.write)
                estado.update(label="Análisis listo", state="complete")
            except ed.ErrorEditor as e:
                estado.update(label=str(e), state="error")
                return
        st.rerun()


def _generar(modo: str, validos: list[dict], pre: dict, video: Path, seccion: str, fmts: list[str]) -> bool:
    """modo: todo (preview de cada formato + XML), preview, xml o master."""
    out = ed.salidas_dir(video)
    res: list[dict] = []
    try:
        with st.status("Generando…", expanded=False) as estado:
            for f in fmts if modo in ("todo", "preview", "master") else []:
                v = f == "v"
                tag = f"{video.stem}_{seccion}" + ("_vertical" if v else "")
                nombre = "Vertical 9:16" if v else "Horizontal 16:9"
                if modo == "master":
                    r = ed.master(validos, pre, out / f"{tag}_master.mp4", v, avisar=st.write)
                    res.append({"tipo": "master", "formato": nombre, **r})
                else:
                    p = ed.preview(validos, pre, out / f"{tag}_preview.mp4", v, avisar=st.write)
                    res.append({"tipo": "preview", "formato": nombre, "archivo": str(p)})
            if modo in ("todo", "xml"):
                for f in fmts:  # un XML por formato: secuencia 1920 × 1080 o 1080 × 1920
                    v = f == "v"
                    tag = f"{video.stem}_{seccion}" + ("_vertical" if v else "")
                    p = ed.xml_premiere(validos, pre, out / f"{tag}.xml", nombre_secuencia(pre, seccion, f), formato=f)
                    res.append({"tipo": "xml", "formato": "Vertical 9:16" if v else "Horizontal 16:9", "archivo": str(p)})
            estado.update(label="Listo", state="complete")
    except ed.ErrorEditor as e:
        st.error(str(e))
        res = []
    if res:
        st.session_state["rr_resultados"] = res
    return bool(res)


def _resultados(fmts: list[str]) -> None:
    res = [r for r in st.session_state.get("rr_resultados") or [] if Path(r["archivo"]).exists()]
    if not res:
        return
    vids = [r for r in res if r["tipo"] == "preview"]
    if vids:
        cols = st.columns([1.6, 0.9] if len(vids) == 2 else [1], gap="medium")
        for col, r in zip(cols, sorted(vids, key=lambda r: r["formato"])):
            with col:
                st.caption(f"Vista previa · {r['formato']} · `{Path(r['archivo']).name}`")
                st.video(r["archivo"])
    xmls = [r for r in res if r["tipo"] == "xml"]
    if xmls:
        cols = st.columns(len(xmls), gap="small")
        for col, r in zip(cols, xmls):
            p = Path(r["archivo"])
            col.download_button(f"Descargar XML · {r['formato']}", p.read_bytes(), file_name=p.name,
                                mime="application/xml", icon=":material/download:", width="stretch",
                                key=f"rr_bajar_xml_{p.stem}")
        st.caption("En Premiere o DaVinci: Archivo → Importar → elegí el .xml. La secuencia trae los bloques en orden, "
                   "en 1920 × 1080 o 1080 × 1920, con el crudo escalado para llenar el cuadro.")
    for r in res:
        p = Path(r["archivo"])
        if r["tipo"] == "xml":
            continue
        elif r["tipo"] == "master":
            ok = r.get("sincro_ok")
            (st.success if ok else st.error)(
                f"Master {r['formato']} · `{p.name}` · video {r['video_s']:.2f} s · audio {r['audio_s']:.2f} s · "
                f"diferencia {r['diferencia_s']:.3f} s " + ("· sincro correcta" if ok else "· revisar sincro"))
    st.caption(f"Todo queda en `{Path(res[0]['archivo']).parent}`")


def recorte() -> None:
    _barra("Recorte rápido", "Sección · video · bloques · preview, XML o master")
    if EN_SERVIDOR:
        from audiovisual import recorte_web

        recorte_web.preparar_cortes()
        recorte_web.editor_local()
        return
    if _aviso_servidor("El Recorte rápido"):
        return
    _guia()
    presets = ed.cargar_presets()
    s = st.session_state

    # 1 · video y formato (el análisis se hace una sola vez por video)
    with st.container(border=True, key="rr_paso1"):
        st.markdown("**1 · Elegí el video y el formato**")
        c1, c2, c3 = st.columns([1, 1.3, 1.5], vertical_alignment="bottom")
        with c1:
            seccion = st.selectbox("Sección", list(presets), format_func=lambda k: presets[k].get("nombre", k),
                                   key="rr_seccion")
        with c2:
            carpeta = st.text_input("Carpeta del video", value=s.get("rr_carpeta", CARPETA_DEFECTO), key="rr_carpeta",
                                    help="Ruta en esta computadora. Puede ser relativa a la carpeta de la app.")
        videos = ed.videos_en(carpeta)
        with c3:
            if not videos:
                st.selectbox("Video", ["(no hay videos en esa carpeta)"], disabled=True, key="rr_video_vacio")
                return
            video = st.selectbox("Video", videos, format_func=lambda p: f"{p.name} · {_mb(p)}", key="rr_video")
        sel = st.segmented_control("Formato", list(FORMATOS), format_func=FORMATOS.get, default="h", required=True,
                                   key="rr_formato")
        fmts = _formatos(sel)
        pre_base = ed.preset(seccion)
        an = ed.analisis_cacheado(video)
        if an:
            st.caption(f"Video analizado · {an['duracion'] / 60:.1f} min · {len(an['silencios'])} silencios detectados"
                       + (f" · {len(an['palabras'])} palabras" if an["palabras"] else " · sin transcripción en esta compu"))
        else:
            st.caption("Antes de cortar hay que analizar el video una sola vez: extrae el audio liviano y marca los "
                       "silencios para no cortar palabras" + ("." if EDITOR_LOCAL else " (y lo transcribe si hay modelo local)."))
            _analizar(video)
            return
    _kit_descargas(pre_base, seccion)

    # 2 · bloques
    clave = f"rr_bloques::{video}"
    if clave not in s:
        s[clave] = _cargar_bloques(video)
    objetivo = min(sum(_rango(pre_base, fmts[0])) / 2 if fmts[0] == "v" else _rango(pre_base, "h")[1],
                   an["duracion"] * 0.9)
    from audiovisual import recorte_editorial as editorial

    corte = f"rr_corte::{video}"
    with st.container(border=True, key="rr_paso2"):
        st.markdown("**2 · Definí los bloques** · elegí una de las tres formas")
        params = editorial.parametros("rr", seccion, pre_base.get("nombre", seccion), objetivo, an["duracion"])
        objetivo = params["objetivo_s"]
        o1, o2, o3 = st.columns(3, gap="small", vertical_alignment="center")
        with o1:
            _importar_web(video, clave)
        with o2:
            if st.button("Generar corte rápido automático", icon=":material/bolt:", width="stretch", key="rr_rapido",
                         help=f"Arma bloques con los silencios detectados hasta {_mmss(objetivo)} "
                              f"({FORMATOS[sel or 'h'].split(' (')[0].lower()}). Después los ajustás en la tabla."):
                nuevos, nota = _corte_rapido(an, objetivo, 0.6 if params["opciones"]["silencios"] else 2.5)
                s[corte] = {"id": editorial.registrar_propuesta(params, nuevos, origen="local", formato="+".join(fmts),
                                                                 material=video.name, motor="corte rápido"),
                            "params": params, "propuestos": nuevos}
                s[clave] = nuevos
                s[clave + "::v"] = s.get(clave + "::v", 0) + 1
                s["rr_nota"] = nota
                _guardar_bloques(video, nuevos)
                st.rerun()
        with o3:
            st.html('<p class="amb-rr-mano">o cargá <b>In / Out</b> a mano en la tabla</p>')
        if not EDITOR_LOCAL:
            with st.expander("Proponer bloques con IA", icon=":material/auto_awesome:"):
                st.caption(f"Usa los parámetros de arriba: {_mmss(objetivo)} de objetivo, las reglas activas de "
                           f"{pre_base.get('nombre', seccion)} ({len(params['reglas'])}) y tus indicaciones.")
                if st.button("Proponer", icon=":material/auto_awesome:", key="rr_proponer", disabled=not an.get("frases")):
                    with st.spinner("Armando la propuesta…"):
                        nuevos, nota = _proponer(an["frases"], objetivo, params["indicaciones"],
                                                 editorial.instrucciones(params, pre_base.get("nombre", seccion)))
                    s[corte] = {"id": editorial.registrar_propuesta(params, nuevos, origen="local",
                                                                     formato="+".join(fmts), material=video.name,
                                                                     motor=_motor(nota)),
                                "params": params, "propuestos": nuevos}
                    s[clave] = nuevos
                    s[clave + "::v"] = s.get(clave + "::v", 0) + 1  # tabla nueva: descarta ediciones viejas
                    s["rr_nota"] = nota
                    _guardar_bloques(video, nuevos)
                    st.rerun()
                if not an.get("frases"):
                    st.caption("Sin transcripción no se puede proponer: usá el corte rápido o cargá los bloques a mano.")
        if s.get("rr_nota"):
            st.info(s.pop("rr_nota"), icon=":material/check_circle:")
        filas = [{"rol": b.get("rol", ""), "in": str(b.get("in", "")), "out": str(b.get("out", ""))} for b in s[clave]]
        editados = st.data_editor(filas or [{"rol": "", "in": "", "out": ""}], num_rows="dynamic", width="stretch",
                                  key=f"rr_editor::{video}::{s.get(clave + '::v', 0)}", hide_index=True,
                                  column_config={"rol": st.column_config.TextColumn("Rol", width="small"),
                                                 "in": st.column_config.TextColumn("In"),
                                                 "out": st.column_config.TextColumn("Out")})
        st.html('<p class="amb-rr-ayuda">In y Out en segundos o en timecode, por ejemplo '
                '<span class="amb-rr-tc">00:01:15.2</span></p>')
        limpios = [r for r in editados if str(r.get("in") or "").strip() and str(r.get("out") or "").strip()]
        if st.button("Guardar bloques", icon=":material/save:", key="rr_guardar"):
            s[clave] = limpios
            _guardar_bloques(video, limpios)
            st.toast("Bloques guardados junto al video.")

    activas, lugares = _reglas(pre_base, seccion)
    pre = _con_marca(pre_base, activas["marca"], activas["mosca"])
    if not limpios:
        for k in ("bordes", "duracion", "gancho"):
            lugares[k].html(_pill("na", "Cargá bloques para validar"))
        st.caption("Definí al menos un bloque para ver el corte y exportarlo.")
        return
    try:
        validos = ed.validar(limpios, an, pre, str(video), ajustar=activas["bordes"])
    except (ed.ErrorEditor, ValueError) as e:
        st.error(f"Revisá los bloques: {e}")
        return
    _evaluar(lugares, activas, validos, an, pre, fmts)

    # 3 · exportar
    total = sum(b["dur_s"] for b in validos)
    with st.container(border=True, key="rr_paso3"):
        st.markdown(f"**3 · Exportar** · {len(validos)} bloques · **{_mmss(total)}** · "
                    + " y ".join(FORMATOS[f].split(" (")[0].lower() for f in fmts))
        st.dataframe([{"#": b["n"], "Rol": b["rol"], "In": ed.tc(b["in_s"]), "Out": ed.tc(b["out_s"]),
                       "Seg.": b["dur_s"], "Qué dice": b["texto"][:140], "Ajustes": "; ".join(b["avisos"])}
                      for b in validos], hide_index=True, width="stretch")
        _linea_marca(pre, fmts, Path(video))
        modo = None
        if st.button("Generar preview y exportar MP4 / XML", icon=":material/rocket_launch:", type="primary",
                     width="stretch", key="rr_b_todo"):
            modo = "todo"
        st.caption("Arma la vista previa en MP4 (720p) de " + ("cada formato" if len(fmts) > 1 else "ese formato")
                   + " y el XML para Premiere. El master en alta va aparte.")
        b1, b2, b3 = st.columns(3, gap="small")
        if b1.button("Solo vista previa (720p)", icon=":material/play_circle:", width="stretch", key="rr_b_preview"):
            modo = "preview"
        if b2.button("Solo XML para Premiere", icon=":material/movie:", width="stretch", key="rr_b_xml"):
            modo = "xml"
        if b3.button("Render Master (alta)", icon=":material/high_quality:", width="stretch", key="rr_b_master",
                     help="En alta, con la intro y el outro de la sección si están activos: puede tardar varios minutos."):
            modo = "master"
        if modo and _generar(modo, validos, pre, video, seccion, fmts) and modo != "preview":
            c = s.get(corte) or {}
            editorial.registrar_export(c.get("id"), c.get("params") or params, c.get("propuestos"), validos,
                                       origen="local", formato="+".join(fmts), material=video.name)
        _resultados(fmts)
        progs = _programas()
        a1, *resto = st.columns(1 + len(progs), gap="small")
        if a1.button("Abrir carpeta en el Explorador", icon=":material/folder_open:", width="stretch",
                     key="rr_carpeta_abrir"):
            out = ed.salidas_dir(video)
            out.mkdir(parents=True, exist_ok=True)
            _abrir(out)
        for col, (nombre, exe) in zip(resto, progs.items()):
            if col.button(f"Abrir {nombre}", icon=":material/open_in_new:", width="stretch", key=f"rr_prog_{nombre}"):
                _abrir(exe)


# ---------------------------------------------------------------- Proyectos
DOCS = {".pdf", ".md", ".txt", ".srt", ".docx"}
IMGS = {".jpg", ".jpeg", ".png"}


def proyectos() -> None:
    _barra("Proyectos", "Guiones · storyboards · entregas finales")
    if _aviso_servidor("Proyectos"):
        return
    carpeta = ed.ruta(st.text_input("Carpeta de proyectos", value=CARPETA_DEFECTO, key="pr_carpeta"))
    lista = sorted(p for p in carpeta.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))) if carpeta and carpeta.is_dir() else []
    if not lista:
        st.caption("Cada subcarpeta es un proyecto (por ejemplo «A fuego fuerte», con sus carpetas crudos/ y guion/).")
        return
    for proy in lista:
        archivos = [p for p in proy.rglob("*") if p.is_file() and ed.CACHE not in p.parts]
        entregas = [p for p in proy.iterdir() if p.is_file() and p.suffix.lower() in ed.EXT_VIDEO]
        crudos = [p for p in archivos if p.suffix.lower() in ed.EXT_VIDEO and p not in entregas and ed.SALIDAS not in p.parts]
        docs = [p for p in archivos if p.suffix.lower() in DOCS]
        imgs = [p for p in archivos if p.suffix.lower() in IMGS]
        with st.expander(f"{proy.name} · {len(entregas)} entregas · {len(crudos)} crudos · {len(docs)} documentos",
                         icon=":material/folder_open:"):
            if entregas:
                st.markdown("**Entregas finales**")
                for p in entregas:
                    st.markdown(f"- `{p.name}` · {_mb(p)}")
            if docs:
                st.markdown("**Guion y documentos**")
                cols = st.columns(3)
                for i, p in enumerate(docs):
                    with cols[i % 3]:
                        if p.stat().st_size < 25e6:
                            st.download_button(p.name, p.read_bytes(), file_name=p.name, icon=":material/description:",
                                               key=f"pr_doc::{p}", width="stretch")
            for p in imgs[:2]:
                st.image(str(p), caption=p.name, width="stretch")
            if crudos:
                st.caption(f"Crudos: {len(crudos)} archivos · {sum(p.stat().st_size for p in crudos) / 1e9:.1f} GB · "
                           f"`{crudos[0].parent}`")


# ---------------------------------------------------------------- Media Kits


def media_kits() -> None:
    from audiovisual import presets_video as pv

    _barra("Media Kits", "Intros · outros · zócalos y overlays por sección")
    presets = ed.cargar_presets()
    claves = list(presets)
    con_kit = [k for k in claves if pv.tiene_kit(ed.preset(k))]
    seccion = st.segmented_control("Sección", claves, default=(con_kit or claves)[0], key="mk_seccion",
                                   format_func=lambda k: presets[k].get("nombre", k) + (" ·" if k in con_kit else ""))
    seccion = seccion or (con_kit or claves)[0]
    p = ed.preset(seccion)
    with st.container(border=True):
        st.markdown(f"**{p.get('nombre', seccion)}** · horizontal {int(p.get('duracion_horizontal_s', 0)) // 60} min · "
                    f"vertical {'–'.join(str(x) for x in p.get('duracion_vertical_s', []))} s · aire "
                    f"{p.get('padding_inicio_s')} / {p.get('padding_fin_s')} s · fundido {p.get('crossfade_s')} s")
        pv.kit(seccion, p, "mk_kit")
        if p.get("notas"):
            st.caption(p["notas"])
        st.caption("En Recorte rápido, el kit se aplica solo y por formato (16:9 o 9:16): la intro y el outro entran "
                   "en el XML para Premiere y en el Render Master, y la mosca va en la pista V2 solo sobre el cuerpo.")
        if not EN_SERVIDOR:
            intro = ed.ruta(p.get("intro"))
            if intro and intro.exists() and intro.stat().st_size < 150e6:
                with st.expander("Ver intro"):
                    st.video(str(intro))
    st.caption("Para sumar o cambiar un kit: copiá los archivos en assets/presets_video/<sección>/ con su papel y su "
               "formato en el nombre (por ejemplo enfoques_outro_9x16.mp4 o enfoques_mosca_16x9.mov) y anotá las rutas "
               "en herramientas/editor_secciones/presets.json.")
