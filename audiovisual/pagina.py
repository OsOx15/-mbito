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
MODOS = ["Preview rápido", "Exportar XML Premiere", "Render Master"]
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
    "van en el orden en que se verán (pueden saltar en el tiempo). Respetá la duración objetivo (±10 %) y la "
    "indicación de la persona. rol: una palabra (gancho, contexto, idea, cierre…). Respondé solo el JSON."
)


def _proponer(frases: list[dict], objetivo: float, indicacion: str) -> tuple[list[dict], str]:
    """IA por el orquestador central; si no responde, reparto local: las frases más largas en orden hasta el objetivo."""
    from services import ai_client

    lineas = "\n".join(f"{i}. [{f['ini']:.1f}-{f['fin']:.1f}] {f['texto']}" for i, f in enumerate(frases))
    contenido = (f"DURACIÓN OBJETIVO: {objetivo:.0f} segundos\nINDICACIÓN: {indicacion or 'sin indicación'}\n\n"
                 f"FRASES:\n{lineas[:60000]}")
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
            return res, f"Propuesta de la IA ({motor})."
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
    with st.popover("Importar cortes de la web", icon=":material/upload_file:"):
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


def _kit_y_marca(pre: dict, seccion: str) -> dict:
    """Kit de marca de la sección (descargas) y qué se aplica al XML y al master: intro/outro y mosca."""
    from audiovisual import presets_video as pv

    if not pv.tiene_kit(pre):
        return pre
    hay_io = bool(pre.get("intro") or pre.get("outro"))
    hay_mosca = bool(pre.get("mosca"))
    with st.expander(f"Kit de marca · {pre.get('nombre', seccion)}", icon=":material/branding_watermark:"):
        a, b = st.columns(2)
        marca = a.toggle("Sumar intro y outro", value=True, key=f"rr_io_{seccion}", disabled=not hay_io,
                         help="En el XML para Premiere y en el Render Master (el preview va sin marca).")
        mosca = b.toggle("Sumar mosca", value=bool(pre.get("mosca_por_defecto")), key=f"rr_mosca_{seccion}",
                         disabled=not hay_mosca, help="Solo en el Render Master, arriba a la derecha y solo sobre el "
                                                     "contenido: la intro y el outro ya llevan la marca.")
        pv.kit(seccion, pre, "rr_kit")
    pre = dict(pre)
    if not marca:
        for k in ("intro", "outro", "intro_vertical", "outro_vertical"):
            pre[k] = None
    if not mosca:
        pre["mosca"] = None
    return pre


def recorte() -> None:
    _barra("Recorte rápido", "Sección · video · bloques · preview, XML o master")
    if EN_SERVIDOR:
        from audiovisual import recorte_web

        recorte_web.abrir_en_local()
        recorte_web.preparar_cortes()
        return
    if _aviso_servidor("El Recorte rápido"):
        return
    presets = ed.cargar_presets()
    s = st.session_state
    c1, c2, c3 = st.columns([1, 1.3, 1.5], vertical_alignment="bottom")
    with c1:
        seccion = st.selectbox("Sección", list(presets), format_func=lambda k: presets[k].get("nombre", k), key="rr_seccion")
    with c2:
        carpeta = st.text_input("Carpeta del video", value=s.get("rr_carpeta", CARPETA_DEFECTO), key="rr_carpeta",
                                help="Ruta en esta computadora. Puede ser relativa a la carpeta de la app.")
    videos = ed.videos_en(carpeta)
    with c3:
        if not videos:
            st.selectbox("Video", ["(no hay videos en esa carpeta)"], disabled=True, key="rr_video_vacio")
            return
        video = st.selectbox("Video", videos, format_func=lambda p: f"{p.name} · {_mb(p)}", key="rr_video")
    pre = _kit_y_marca(ed.preset(seccion), seccion)

    # 1 · análisis (una sola vez por video)
    an = ed.analisis_cacheado(video)
    with st.container(border=True):
        if an:
            st.markdown(f"**1 · Análisis listo** · {an['duracion'] / 60:.1f} min · {len(an['palabras'])} palabras · "
                        f"{len(an['silencios'])} silencios detectados")
            if an.get("aviso"):
                st.caption("Sin transcripción en esta compu: se usan los silencios para no cortar en medio de una "
                           "palabra. El guion y la propuesta se arman en la web." if EDITOR_LOCAL and not an["palabras"]
                           else an["aviso"])
        else:
            st.markdown("**1 · Analizar el video** · se hace una sola vez: extrae el audio liviano y marca los silencios."
                        if EDITOR_LOCAL else "**1 · Analizar el video** · se hace una sola vez: extrae el audio liviano, "
                        "lo transcribe con el modelo local y marca los silencios.")
            if st.button("Analizar video", icon=":material/graphic_eq:", type="primary", key="rr_analizar"):
                with st.status("Analizando…", expanded=True) as estado:
                    try:
                        ed.analizar(video, avisar=st.write)
                        estado.update(label="Análisis listo", state="complete")
                    except ed.ErrorEditor as e:
                        estado.update(label=str(e), state="error")
                        return
                st.rerun()
            return

    # 2 · bloques
    clave = f"rr_bloques::{video}"
    if clave not in s:
        s[clave] = _cargar_bloques(video)
    with st.container(border=True):
        st.markdown("**2 · Bloques** · in y out en segundos o timecode (`00:01:15.2`). Los bordes se ajustan solos "
                    "para no cortar palabras.")
        with st.expander("Proponer bloques con IA" + (" (se hace en la web)" if EDITOR_LOCAL else ""),
                         icon=":material/auto_awesome:"):
            f1, f2 = st.columns([1, 2], vertical_alignment="bottom")
            with f1:
                formato = st.segmented_control("Formato", ["Horizontal", "Vertical"], default="Horizontal", key="rr_fmt_ia")
            with f2:
                indicacion = st.text_input("Indicación", key="rr_indicacion",
                                           placeholder="Ej.: arrancá con la filosofía del chef y cerrá con la estrella")
            dv = pre.get("duracion_vertical_s") or [45, 60]
            vmin, vmax = (list(dv) * 2)[:2] if isinstance(dv, list) else (float(dv), float(dv))
            objetivo = (vmin + vmax) / 2 if formato == "Vertical" else float(pre.get("duracion_horizontal_s") or 240)
            objetivo = min(objetivo, an["duracion"] * 0.9)
            st.caption(f"Duración objetivo: {objetivo:.0f} s ({presets[seccion].get('nombre', seccion)}, {(formato or 'Horizontal').lower()}).")
            if EDITOR_LOCAL:
                st.caption("La propuesta con IA se arma en la web (Audiovisual → Recorte rápido → Preparar cortes): "
                           "bajá ahí «Cortes para la app local» y cargalo abajo con «Importar cortes de la web».")
            elif st.button("Proponer", icon=":material/auto_awesome:", key="rr_proponer", disabled=not an.get("frases")):
                with st.spinner("Armando la propuesta…"):
                    nuevos, nota = _proponer(an["frases"], objetivo, indicacion)
                s[clave] = nuevos
                s[clave + "::v"] = s.get(clave + "::v", 0) + 1  # tabla nueva: descarta ediciones viejas
                s["rr_nota"] = nota
                _guardar_bloques(video, nuevos)
                st.rerun()
            if not an.get("frases") and not EDITOR_LOCAL:
                st.caption("Sin transcripción no se puede proponer: cargá los bloques a mano.")
        _importar_web(video, clave)
        if s.get("rr_nota"):
            st.caption(s.pop("rr_nota"))
        filas = [{"rol": b.get("rol", ""), "in": str(b.get("in", "")), "out": str(b.get("out", ""))} for b in s[clave]]
        editados = st.data_editor(filas or [{"rol": "", "in": "", "out": ""}], num_rows="dynamic", width="stretch",
                                  key=f"rr_editor::{video}::{s.get(clave + '::v', 0)}", hide_index=True,
                                  column_config={"rol": st.column_config.TextColumn("Rol", width="small"),
                                                 "in": st.column_config.TextColumn("In"),
                                                 "out": st.column_config.TextColumn("Out")})
        limpios = [r for r in editados if str(r.get("in") or "").strip() and str(r.get("out") or "").strip()]
        if st.button("Guardar bloques", icon=":material/save:", key="rr_guardar"):
            s[clave] = limpios
            _guardar_bloques(video, limpios)
            st.toast("Bloques guardados junto al video.")
    if not limpios:
        st.caption("Cargá al menos un bloque para ver el corte.")
        return
    try:
        validos = ed.validar(limpios, an, pre, str(video))
    except (ed.ErrorEditor, ValueError) as e:
        st.error(f"Revisá los bloques: {e}")
        return

    # 3 · revisión y salida
    total = sum(b["dur_s"] for b in validos)
    with st.container(border=True):
        st.markdown(f"**3 · Corte ajustado** · {len(validos)} bloques · **{total // 60:.0f}:{total % 60:04.1f}** "
                    f"(objetivo horizontal {pre.get('duracion_horizontal_s', 0) / 60:.0f} min)")
        st.dataframe([{"#": b["n"], "Rol": b["rol"], "In": ed.tc(b["in_s"]), "Out": ed.tc(b["out_s"]),
                       "Seg.": b["dur_s"], "Qué dice": b["texto"][:140], "Ajustes": "; ".join(b["avisos"])}
                      for b in validos], hide_index=True, width="stretch")
        vertical = st.toggle("Vertical 9:16", key="rr_vertical")
        b1, b2, b3 = st.columns(3, gap="small")
        modo = None
        if b1.button("Preview rápido (720p)", icon=":material/play_circle:", type="primary", width="stretch",
                     key="rr_b_preview"):
            modo = MODOS[0]
        if b2.button("Exportar XML Premiere", icon=":material/movie:", width="stretch", key="rr_b_xml"):
            modo = MODOS[1]
        if b3.button("Render Master", icon=":material/high_quality:", width="stretch", key="rr_b_master",
                     help="En alta, con la intro y el outro de la sección: puede tardar varios minutos."):
            modo = MODOS[2]
        generar = modo is not None
        if generar:
            out = ed.salidas_dir(video)
            tag = f"{video.stem}_{seccion}" + ("_vertical" if vertical else "")
            try:
                with st.status(f"{modo}…", expanded=False) as estado:
                    if modo == MODOS[0]:
                        res = ed.preview(validos, pre, out / f"{tag}_preview.mp4", vertical, avisar=st.write)
                        s["rr_resultado"] = {"tipo": "preview", "archivo": str(res)}
                    elif modo == MODOS[1]:
                        res = ed.xml_premiere(validos, pre, out / f"{tag}.xml", tag)
                        s["rr_resultado"] = {"tipo": "xml", "archivo": str(res)}
                    else:
                        res = ed.master(validos, pre, out / f"{tag}_master.mp4", vertical, avisar=st.write)
                        s["rr_resultado"] = {"tipo": "master", **res}
                    estado.update(label="Listo", state="complete")
            except ed.ErrorEditor as e:
                st.error(str(e))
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
        r = s.get("rr_resultado")
        if r and Path(r["archivo"]).exists():
            p = Path(r["archivo"])
            st.markdown(f"Guardado en `{p}`")
            if r["tipo"] == "preview":
                st.video(str(p))
            elif r["tipo"] == "xml":
                st.download_button("Descargar XML para Premiere", p.read_bytes(), file_name=p.name, mime="application/xml",
                                   icon=":material/download:", key="rr_bajar_xml")
                st.caption("En Premiere: Archivo → Importar → elegí el .xml. La secuencia trae los bloques en orden.")
            else:
                ok = r.get("sincro_ok")
                (st.success if ok else st.error)(
                    f"Video {r['video_s']:.2f} s · audio {r['audio_s']:.2f} s · diferencia {r['diferencia_s']:.3f} s "
                    + ("· sincro correcta" if ok else "· revisar sincro"))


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
PIEZAS_KIT = [("intro", "Intro 16:9"), ("outro", "Outro 16:9"), ("intro_vertical", "Intro 9:16"),
              ("outro_vertical", "Outro 9:16"), ("mosca", "Mosca / overlay")]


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
        st.caption("En Recorte rápido, el kit se aplica solo: la intro y el outro entran en el XML para Premiere y en el "
                   "Render Master, y la mosca se puede sumar al master.")
        if not EN_SERVIDOR:
            intro = ed.ruta(p.get("intro"))
            if intro and intro.exists() and intro.stat().st_size < 150e6:
                with st.expander("Ver intro"):
                    st.video(str(intro))
    st.caption("Para sumar o cambiar un kit: copiá los archivos en assets/presets_video/<sección>/ y anotá las rutas en "
               "herramientas/editor_secciones/presets.json.")
