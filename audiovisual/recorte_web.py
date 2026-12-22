"""Recorte rápido en la web (Render): sin crudos ni render, pero útil para cualquiera del equipo.

Flujo principal a todo ancho, en 3 pasos: sección y formato → audio liviano (< 25 MB) o transcripción pegada →
propuesta de bloques (IA por el orquestador central, con respaldo local) → XML para Premiere / DaVinci (secuencia
1920 × 1080 o 1080 × 1920) y SRT guía para CapCut; además guion, EDL, timecodes y cortes .json.
Al final, en un desplegable cerrado, el editor local (.zip) para video pesado.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import tempfile
from pathlib import Path

import streamlit as st

from herramientas.editor_secciones import editor as ed

log = logging.getLogger(__name__)
PUERTO_LOCAL = 8501
URL_LOCAL = f"http://127.0.0.1:{PUERTO_LOCAL}/recorte"
INICIADOR = Path(__file__).resolve().parents[1] / "herramientas" / "abrir_editor_local.bat"
TOPE_MB = 25
FPS = {"25": 25.0, "29,97": 29.97, "30": 30.0, "24": 24.0, "23,976": 23.976, "50": 50.0, "59,94": 59.94, "60": 60.0}
RESOLUCIONES = {"1920 × 1080 (horizontal HD)": (1920, 1080), "3840 × 2160 (horizontal 4K)": (3840, 2160),
                "1080 × 1920 (vertical)": (1080, 1920), "2160 × 3840 (vertical 4K)": (2160, 3840)}
_TC = r"(?:\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?"


# ---------------------------------------------------------------- 1 · abrir en la compu de edición
# Se configura una sola vez: el comando crea en el Escritorio un acceso directo al iniciador que ya viene con la app
# (herramientas\abrir_editor_local.bat). No se descarga ningún .bat de internet, así que Windows no lo bloquea.
COMANDO = ('$c=(Get-Location).Path; if (-not (Test-Path "$c\\app.py") -and (Test-Path "$c\\..\\app.py")) { '
           '$c=(Resolve-Path "$c\\..").Path }; if (-not (Test-Path "$c\\app.py")) { "No encuentro app.py ni aca ni en '
           'la carpeta de arriba: abri la Terminal en la carpeta del proyecto y volve a pegarlo." } else { '
           '$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath("Desktop")+'
           '"\\Editor local de Ambito.lnk"); $s.TargetPath="$c\\herramientas\\abrir_editor_local.bat"; '
           '$s.WorkingDirectory=$c; $s.IconLocation="shell32.dll,115"; $s.Save(); '
           '"Listo: quedo el acceso directo en tu Escritorio. Abriendo el editor..."; '
           'Start-Process "$c\\herramientas\\abrir_editor_local.bat" }')


def _boton_copiar(texto: str) -> None:
    """Botón «Copiar comando» (Streamlit no tiene uno nativo): copia al portapapeles y confirma."""
    import streamlit.components.v1 as components

    t = json.dumps(texto)
    components.html(f"""
<style>
 body{{margin:0;font-family:'Plus Jakarta Sans','Lato',system-ui,sans-serif}}
 button{{width:100%;height:40px;border-radius:8px;border:1px solid #0033A0;background:#fff;color:#0033A0;
   font:700 14px inherit;font-family:inherit;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:8px}}
 button:hover{{background:#0033A0;color:#fff}}
 button.ok{{background:#0033A0;color:#fff}}
 .dark button{{background:transparent;border-color:#7FCDE5;color:#7FCDE5}}
 .dark button:hover,.dark button.ok{{background:#7FCDE5;color:#070C22}}
</style>
<button id="b" type="button"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor"
 stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="12" height="12" rx="2"/>
 <path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg><span>Copiar comando</span></button>
<script>
const T={t}, b=document.getElementById('b');
function tema(){{try{{document.body.classList.toggle('dark',
  window.parent.document.documentElement.getAttribute('data-modo')==='dark');}}catch(e){{}}}}
tema();try{{new MutationObserver(tema).observe(window.parent.document.documentElement,{{attributes:true,attributeFilter:['data-modo']}});}}catch(e){{}}
function avisar(){{b.classList.add('ok');b.querySelector('span').textContent='Copiado';
  setTimeout(()=>{{b.classList.remove('ok');b.querySelector('span').textContent='Copiar comando';}},2200);}}
b.onclick=async()=>{{
  try{{await navigator.clipboard.writeText(T);avisar();return;}}catch(e){{}}
  const a=document.createElement('textarea');a.value=T;document.body.appendChild(a);a.select();
  try{{document.execCommand('copy');avisar();}}catch(e){{}}a.remove();}};
</script>""", height=44)


def _zip_local() -> bytes:
    from audiovisual import paquete_local

    return paquete_local.armar()


def editor_local() -> None:
    """Editor local (.zip) en un desplegable cerrado al final: es la opción secundaria para video pesado."""
    from audiovisual import paquete_local

    with st.expander("¿Video pesado (+25 MB) o querés cortar local en tu compu? (Opcional)",
                     icon=":material/computer:"):
        st.markdown("El editor local corta el video directamente en tu compu (vista previa, MP4 en alta y XML). "
                    "No lleva claves ni el resto de la plataforma.")
        try:
            peso = f" · {paquete_local.peso_mb():.0f} MB".replace(".", ",")
        except Exception:  # noqa: BLE001
            peso = ""
        a, b = st.columns(2, gap="small")
        a.download_button(f"Descargar editor local (.zip){peso}", _zip_local, file_name=paquete_local.NOMBRE,
                          mime="application/zip", icon=":material/download:", width="stretch", key="rw_zip",
                          on_click="ignore", help="Solo el editor de video y el kit de marca.")
        b.link_button("Abrir en mi compu (Local)", URL_LOCAL, icon=":material/open_in_new:", width="stretch",
                      help=f"Abre {URL_LOCAL}. Si no carga, encendé antes el editor con abrir_editor_local.bat.")
        st.html('<ol class="amb-rw-pasos"><li>Descargá y descomprimí la carpeta en tu compu.</li>'
                '<li>Abrí <b>abrir_editor_local.bat</b> (se configura una sola vez; requiere Python y FFmpeg).</li>'
                '<li>Listo: los próximos días hacé clic en <b>Abrir en mi compu (Local)</b>.</li></ol>'
                '<p class="amb-rw-admin"><b>En Windows, para abrir el editor local la primera vez:</b> clic derecho '
                'sobre <b>abrir_editor_local.bat</b> → <b>Ejecutar como administrador</b> (si Windows lo bloquea: '
                'Propiedades → Desbloquear → Aplicar).</p>')
        st.markdown("**¿Ya tenés el proyecto completo en tu compu?** Abrí su carpeta (clic derecho → Abrir en "
                    "Terminal) y pegá el comando una sola vez: deja un acceso directo en tu Escritorio.")
        _boton_copiar(COMANDO)
        if INICIADOR.exists():
            st.download_button("Descargar iniciador como .txt", INICIADOR.read_bytes(), file_name="abrir_editor_local.txt",
                               mime="text/plain", icon=":material/description:", type="tertiary", key="rw_txt",
                               help='Cambiale ".txt" por ".bat" en tu compu para evitar el bloqueo de Windows.')


# ---------------------------------------------------------------- material → frases con tiempos
def _frases_de_texto(texto: str) -> tuple[list[dict], bool]:
    """SRT, o líneas con timecode al principio («[00:01:15] …», «01:15 - 01:22 Texto…»). Sin tiempos: por oración."""
    texto = texto.replace("\r\n", "\n").strip()
    frases: list[dict] = []
    if re.search(r"\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->", texto):  # SRT / VTT
        for bloque in re.split(r"\n\s*\n", texto):
            m = re.search(rf"({_TC})\s*-->\s*({_TC})", bloque)
            if not m:
                continue
            cuerpo = " ".join(x.strip() for x in bloque[m.end():].splitlines() if x.strip())
            cuerpo = re.sub(r"<[^>]+>", "", cuerpo).strip()
            if cuerpo:
                frases.append({"ini": ed.segundos(m.group(1).replace(",", ".")),
                               "fin": ed.segundos(m.group(2).replace(",", ".")), "texto": cuerpo})
        return frases, bool(frases)
    patron = re.compile(rf"^\s*\[?\s*({_TC})\s*(?:[-–—a]+\s*({_TC}))?\s*\]?\s*[-–—:|]?\s*(.*)$")
    con_tc = []
    for linea in texto.splitlines():
        m = patron.match(linea)
        if m and m.group(3).strip():
            con_tc.append((ed.segundos(m.group(1).replace(",", ".")),
                           ed.segundos(m.group(2).replace(",", ".")) if m.group(2) else None,
                           re.sub(r"^(Hablante|Speaker)\s*\d+\s*:\s*", "", m.group(3).strip())))
        elif con_tc and linea.strip():  # continuación de la línea anterior
            i, f, t = con_tc[-1]
            con_tc[-1] = (i, f, f"{t} {linea.strip()}")
    if len(con_tc) >= 2:
        for k, (i, f, t) in enumerate(con_tc):
            fin = f if f is not None else (con_tc[k + 1][0] if k + 1 < len(con_tc) else i + max(2.0, len(t.split()) / 2.5))
            frases.append({"ini": i, "fin": max(fin, i + 0.5), "texto": t})
        return frases, True
    t = 0.0  # sin tiempos: se estiman (2,5 palabras por segundo) solo para ordenar y medir
    for o in re.split(r"(?<=[.!?…])\s+", re.sub(r"\s+", " ", texto)):
        if o.strip():
            d = max(1.5, len(o.split()) / 2.5)
            frases.append({"ini": round(t, 2), "fin": round(t + d, 2), "texto": o.strip()})
            t += d
    return frases, False


def _frases_de_audio(archivo) -> list[dict]:
    import momentos_entrevista as me

    datos = archivo.getvalue()
    tipo = me.detect_audio_mime(datos[:16], nombre=archivo.name)
    fd, nombre = tempfile.mkstemp(suffix=Path(archivo.name).suffix or ".mp3", prefix="amb_rw_")
    os.close(fd)
    tmp = Path(nombre)
    try:
        tmp.write_bytes(datos)
        del datos
        dg = me.transcribir_con_respaldo(tmp, tipo)
        return [{"ini": float(u["inicio"]), "fin": float(u["fin"]), "texto": u["texto"]} for u in me.intervenciones(dg)]
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------- bloques
def _texto_entre(frases: list[dict], a: float, z: float) -> str:
    return " ".join(f["texto"] for f in frases if f["fin"] > a + 0.05 and f["ini"] < z - 0.05)


def _bloques(filas: list[dict], frases: list[dict]) -> tuple[list[dict], list[str]]:
    res, errores = [], []
    for k, r in enumerate(filas, 1):
        if not str(r.get("in") or "").strip() or not str(r.get("out") or "").strip():
            continue
        try:
            a, z = ed.segundos(r["in"]), ed.segundos(r["out"])
        except (ValueError, TypeError, ed.ErrorEditor):
            errores.append(f"Fila {k}: no entiendo el in/out («{r.get('in')}» / «{r.get('out')}»).")
            continue
        if z <= a:
            errores.append(f"Fila {k}: el out tiene que ser posterior al in.")
            continue
        res.append({"n": len(res) + 1, "rol": str(r.get("rol") or "").strip(), "in_s": round(a, 3), "out_s": round(z, 3),
                    "dur_s": round(z - a, 1), "texto": _texto_entre(frases, a, z)})
    return res, errores


def _filas(bloques: list[dict]) -> list[dict]:
    return [{"rol": b.get("rol", ""), "in": ed.tc(b["in"]), "out": ed.tc(b["out"])} for b in bloques]


def _mmss(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:04.1f}"


# ---------------------------------------------------------------- exportaciones
def _guion(bloques: list[dict], titulo: str, seccion: str, con_tiempos: bool) -> str:
    total = sum(b["dur_s"] for b in bloques)
    out = [f"GUION APROBADO · {titulo}", f"Sección: {seccion} · {len(bloques)} bloques · {_mmss(total)}", ""]
    for b in bloques:
        tiempos = f"  [{ed.tc(b['in_s'])} → {ed.tc(b['out_s'])} · {b['dur_s']:.1f} s]" if con_tiempos else ""
        out += [f"{b['n']:02d}. {(b['rol'] or 'bloque').upper()}{tiempos}", b["texto"] or "(sin texto)", ""]
    if not con_tiempos:
        out.append("Los tiempos no salieron del material (no tenía timecodes): marcá los in/out en el crudo.")
    return "\n".join(out)


def _csv(bloques: list[dict], fps: float) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Bloque", "Rol", "In", "Out", "In (cuadros)", "Out (cuadros)", "Duración (s)", "Qué dice"])
    for b in bloques:
        w.writerow([b["n"], b["rol"], ed.tc(b["in_s"]), ed.tc(b["out_s"]), ed._tc_cuadros(b["in_s"], fps),
                    ed._tc_cuadros(b["out_s"], fps), f"{b['dur_s']:.1f}".replace(".", ","), b["texto"]])
    return "\ufeff" + buf.getvalue()  # BOM: Excel abre bien las tildes


def _cortes_json(bloques: list[dict], seccion: str, crudo: str) -> str:
    return json.dumps({"origen": "web", "seccion": seccion, "video": crudo,
                       "bloques": [{"rol": b["rol"], "in": ed.tc(b["in_s"]), "out": ed.tc(b["out_s"])} for b in bloques]},
                      ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- vista
FORMATOS_WEB = {"h": "Horizontal 16:9", "v": "Vertical 9:16"}


def _paso(n: int, titulo: str, sub: str = "") -> None:
    st.html(f'<div class="amb-rw-paso-cab"><b>{n}</b><div><strong>{titulo}</strong>'
            + (f"<small>{sub}</small>" if sub else "") + "</div></div>")


def preparar_cortes() -> None:
    from audiovisual.pagina import _motor, _proponer, nombre_secuencia  # misma propuesta (IA + respaldo) que la local
    from audiovisual import recorte_editorial as editorial

    s = st.session_state
    presets = ed.cargar_presets()
    st.html('<div id="preparar-cortes"></div>')

    # 1 · sección y formato
    with st.container(border=True, key="rw_p1"):
        _paso(1, "Elegí la sección y el formato")
        c1, c2 = st.columns([1, 1.4], vertical_alignment="bottom")
        with c1:
            seccion = st.selectbox("Sección", list(presets), format_func=lambda k: presets[k].get("nombre", k),
                                   key="rw_seccion")
        with c2:
            fmt = st.segmented_control("Formato", list(FORMATOS_WEB), format_func=FORMATOS_WEB.get, default="h",
                                       required=True, key="rw_fmt") or "h"
        from audiovisual import presets_video as pv

        pre = ed.preset(seccion)
        if pv.tiene_kit(pre):
            with st.expander(f"Kit de marca · {pre.get('nombre', seccion)} (intro, outro y mosca para descargar)",
                             icon=":material/branding_watermark:"):
                pv.kit(seccion, pre, "rw_kit")
    dv = pre.get("duracion_vertical_s") or [45, 60]
    vmin, vmax = (list(dv) * 2)[:2] if isinstance(dv, list) else (float(dv), float(dv))
    objetivo_fmt = (vmin + vmax) / 2 if fmt == "v" else float(pre.get("duracion_horizontal_s") or 240)

    # 2 · audio → propuesta de bloques
    with st.container(border=True, key="rw_p2"):
        _paso(2, "Subí el audio (.mp3 / .wav / .m4a)", "o pegá la transcripción")
        fuente = st.segmented_control("Material", ["Subir audio", "Pegar transcripción"], default="Subir audio",
                                      required=True, key="rw_fuente", label_visibility="collapsed") or "Subir audio"
        if fuente == "Subir audio":
            arch = st.file_uploader(f"Audio liviano (hasta {TOPE_MB} MB)",
                                    type=["mp3", "wav", "m4a", "aac", "ogg", "mpeg", "mp4"], key="rw_audio",
                                    max_upload_size=TOPE_MB,
                                    help="Exportá solo el audio del crudo (en Premiere: Archivo → Exportar → Medios → "
                                         "MP3). Una hora de entrevista en MP3 mono pesa unos 15 MB.")
            if arch is not None:
                mb = arch.size / 1e6
                if mb > TOPE_MB:
                    st.error(f"El audio pesa {mb:.0f} MB y el tope es {TOPE_MB} MB: exportalo en MP3 mono 64 kb/s.")
                else:
                    huella = hashlib.md5(arch.getvalue()[:2_000_000] + str(arch.size).encode()).hexdigest()
                    if s.get("rw_huella") != huella:
                        if st.button("Transcribir el audio", icon=":material/graphic_eq:", type="primary",
                                     key="rw_transcribir"):
                            with st.spinner("Transcribiendo el audio (1 o 2 minutos por hora de entrevista)…"):
                                try:
                                    frases = _frases_de_audio(arch)
                                    s.update(rw_frases=frases, rw_con_tiempos=True, rw_huella=huella,
                                             rw_titulo=Path(arch.name).stem.split(".")[0],
                                             rw_audio_nombre=arch.name)
                                    s.pop("rw_bloques", None)
                                except Exception as e:
                                    log.warning("recorte web: transcripción falló", exc_info=True)
                                    st.error(f"No se pudo transcribir: {str(e)[:300]}")
                            st.rerun()
        else:
            texto = st.text_area("Transcripción o guion", height=160, key="rw_texto",
                                 placeholder="Pegá un .srt o líneas con timecode, por ejemplo:\n[00:01:15] Arrancamos "
                                             "en 2010 con un solo local…\n[00:01:32] La clave fue…")
            if st.button("Usar este texto", icon=":material/check:", type="primary", key="rw_usar",
                         disabled=len(texto.strip()) < 40):
                frases, con_tiempos = _frases_de_texto(texto)
                s.update(rw_frases=frases, rw_con_tiempos=con_tiempos, rw_huella="texto:" + str(hash(texto)),
                         rw_titulo=s.get("rw_titulo") or "Entrevista")
                s.pop("rw_bloques", None)
                st.rerun()
        frases = s.get("rw_frases")
        bloques: list[dict] = []
        con_tiempos = s.get("rw_con_tiempos", True)
        if frases:
            duracion = max(f["fin"] for f in frases)
            objetivo = min(objetivo_fmt, duracion * 0.9)
            st.divider()
            st.markdown(f"**Material listo** · {len(frases)} frases · {_mmss(duracion)}"
                        + ("" if con_tiempos else " · **sin timecodes** (tiempos estimados)"))
            if not con_tiempos:
                st.caption("El texto no trae tiempos: la propuesta sirve como guion, pero no alcanza para el XML. "
                           "Para el XML pegá un .srt o líneas con timecode, o subí el audio.")
            with st.expander("Ver transcripción", icon=":material/subject:"):
                st.text("\n".join(f"[{ed.tc(f['ini'])}] {f['texto']}" for f in frases)[:20000])
            nombre_sec = presets[seccion].get("nombre", seccion)
            params = editorial.parametros("rw", seccion, nombre_sec, objetivo, duracion)
            objetivo = params["objetivo_s"]
            if st.button(f"Generar propuesta de bloques (~{_mmss(objetivo)})", icon=":material/auto_awesome:",
                         type="primary", width="stretch", key="rw_proponer"):
                with st.spinner("Armando la propuesta…"):
                    nuevos, nota = _proponer(frases, objetivo, params["indicaciones"],
                                             editorial.instrucciones(params, nombre_sec))
                s["rw_corte"] = {"id": editorial.registrar_propuesta(
                    params, nuevos, origen="web", formato=fmt, material=s.get("rw_titulo") or "", motor=_motor(nota)),
                    "params": params, "propuestos": nuevos}
                s["rw_bloques"] = nuevos
                s["rw_v"] = s.get("rw_v", 0) + 1
                s["rw_nota"] = nota
                st.rerun()
            if "rw_bloques" in s:
                if s.get("rw_nota"):
                    st.info(s.pop("rw_nota"), icon=":material/check_circle:")
                editados = st.data_editor(_filas(s["rw_bloques"]) or [{"rol": "", "in": "", "out": ""}],
                                          num_rows="dynamic", width="stretch", hide_index=True,
                                          key=f"rw_editor::{s.get('rw_v', 0)}",
                                          column_config={"rol": st.column_config.TextColumn("Rol", width="small"),
                                                         "in": st.column_config.TextColumn("In"),
                                                         "out": st.column_config.TextColumn("Out")})
                st.html('<p class="amb-rr-ayuda">Podés editar rol, In y Out (segundos o timecode, por ejemplo '
                        '<span class="amb-rr-tc">00:01:15.2</span>): el texto y los archivos se actualizan solos.</p>')
                bloques, errores = _bloques(editados, frases)
                for e in errores:
                    st.warning(e)
                if bloques:
                    total = sum(b["dur_s"] for b in bloques)
                    with st.expander(f"Qué dice cada bloque · {len(bloques)} bloques · {_mmss(total)} "
                                     f"(objetivo {_mmss(objetivo)})", icon=":material/format_list_numbered:"):
                        st.dataframe([{"#": b["n"], "Rol": b["rol"], "In": ed.tc(b["in_s"]), "Out": ed.tc(b["out_s"]),
                                       "Seg.": b["dur_s"], "Qué dice": b["texto"][:160]} for b in bloques],
                                     hide_index=True, width="stretch")

    # 3 · descargas
    with st.container(border=True, key="rw_p3"):
        _paso(3, "Descargá el proyecto listo", "XML para Premiere o DaVinci · guía SRT para CapCut")
        if not bloques:
            st.button("Descargar XML para Premiere / DaVinci", icon=":material/movie:", type="primary",
                      width="stretch", disabled=True, key="rw_xml_off")
            st.caption("Primero subí el audio y generá la propuesta de bloques: el XML nunca sale vacío.")
            return
        _descargas(bloques, presets[seccion].get("nombre", seccion), seccion, con_tiempos, fmt,
                   nombre_secuencia(pre, seccion, fmt))


def _registrar_export(bloques: list[dict], fmt: str, crudo: str, seccion: str) -> None:
    """Al bajar el XML o el SRT: bloques finales y qué cambió el editor (Panel Admin → Aprendizaje)."""
    from audiovisual import recorte_editorial as editorial

    c = st.session_state.get("rw_corte") or {}
    params = c.get("params") or {"seccion": seccion}
    editorial.registrar_export(c.get("id"), params, c.get("propuestos"), bloques, origen="web", formato=fmt,
                               material=crudo)


def _clave_rutas() -> str:
    u = st.session_state.get("usuario") or {}
    return str(u.get("email") or "anonimo").lower()


def _rutas_guardadas() -> dict:
    """Carpetas del crudo y del kit que cargó este usuario (plantillas_config «recorte_rutas», por email)."""
    s = st.session_state
    if "rw_rutas" not in s:
        try:
            from services import plantillas_config

            todo = (plantillas_config.leer("recorte_rutas") or {}).get("config") or {}
            s["rw_rutas"] = dict((todo.get("usuarios") or {}).get(_clave_rutas()) or {})
        except Exception:
            s["rw_rutas"] = {}
    return s["rw_rutas"]


def _guardar_rutas(rutas: dict) -> None:
    st.session_state["rw_rutas"] = rutas
    try:
        from services import plantillas_config

        todo = (plantillas_config.leer("recorte_rutas") or {}).get("config") or {}
        usuarios = dict(todo.get("usuarios") or {})
        usuarios[_clave_rutas()] = rutas
        plantillas_config.guardar("recorte_rutas", {"usuarios": usuarios}, _clave_rutas())
    except Exception:
        pass  # sin base, quedan solo en esta sesión


EXT_AUDIO = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".mpeg", ".mpga", ".opus", ".flac", ".wma"}


def crudo_video(nombre: str) -> str:
    """El XML apunta al video, no al audio: «mi_entrevista.mp3» → «mi_entrevista.mp4» (también «x.mp3.mpeg»)."""
    p = Path(nombre.strip())
    stem = p.name
    while Path(stem).suffix.lower() in EXT_AUDIO:
        stem = Path(stem).stem
    if stem != p.name or not Path(stem).suffix:
        return f"{stem}.mp4"
    return p.name


def _descargas(bloques: list[dict], nombre_seccion: str, seccion: str, con_tiempos: bool, fmt: str,
               secuencia: str) -> None:
    s = st.session_state
    titulo = s.get("rw_titulo") or "Entrevista"
    base = re.sub(r"[^\w\-]+", "_", f"{titulo}_{seccion}").strip("_")[:60] + ("_vertical" if fmt == "v" else "")
    guion = _guion(bloques, titulo, nombre_seccion, con_tiempos)
    if not con_tiempos:
        st.download_button("Descargar guion (.txt)", guion, file_name=f"{base}_guion.txt", mime="text/plain",
                           icon=":material/description:", type="primary", width="stretch", key="rw_d_guion")
        st.caption("Sin timecodes no se puede armar el XML: subí el audio o pegá un .srt para tener los tiempos.")
        return
    c1, c2, c3 = st.columns([1.4, 0.8, 1.4], vertical_alignment="bottom")
    with c1:
        crudo = st.text_input("Nombre del crudo", key="rw_crudo",
                              placeholder=(crudo_video(s["rw_audio_nombre"]) if s.get("rw_audio_nombre")
                                           else "Ej.: C0002.MP4"),
                              help="El archivo original de la cámara: Premiere lo pide al abrir el XML y lo vincula "
                                   "por este nombre («Vincular medios»).")
    with c2:
        fps_txt = st.selectbox("Cuadros por segundo", list(FPS), key="rw_fps")
    with c3:
        res_txt = st.selectbox("Resolución del crudo", list(RESOLUCIONES), key="rw_res",
                               help="La del archivo de cámara. La secuencia sale en 1920 × 1080 (horizontal) o "
                                    "1080 × 1920 (vertical) y el crudo se escala para llenar el cuadro.")
    crudo = crudo_video((crudo or "").strip() or s.get("rw_audio_nombre") or f"{titulo}.mp4")
    fps = FPS[fps_txt]
    ancho, alto = RESOLUCIONES[res_txt]
    pre = ed.preset(seccion)
    hay = ed.piezas_marca(pre, fmt, io=True, mosca=True)
    marca = mosca = False
    t1, t2 = st.columns(2, gap="small")
    if hay["intro"] or hay["outro"]:
        marca = t1.toggle(f"Incluir la intro y el outro de {nombre_seccion}", value=True, key="rw_marca",
                          help="Descomprimí el kit de la sección (botón de abajo) en la misma carpeta que el video crudo.")
    if hay["mosca"]:
        mosca = t2.toggle("Sumar la mosca (pista V2, solo sobre el cuerpo)", value=bool(pre.get("mosca_por_defecto")),
                          key=f"rw_mosca_{seccion}", help="Va del final de la intro al inicio del outro. Si hay mosca "
                          "animada en el kit, se usa esa; si no, la PNG en cuadro completo.")
    rutas = _rutas_guardadas()
    carpeta_crudo = st.text_input(
        "Carpeta del video crudo en tu compu (opcional)", value=rutas.get("crudo", ""), key="rw_carpeta_crudo",
        placeholder=r"Ej.: C:\Users\tu_usuario\Downloads\Videos",
        help="Copiala de la barra del Explorador. Si Windows la muestra en español («Usuarios», «Descargas»), se pasa "
             "sola a los nombres reales («Users», «Downloads»). Si la dejás vacía, Premiere te pide el video al abrir.")
    carpeta_crudo = ed.ruta_windows_real(carpeta_crudo)
    if carpeta_crudo != rutas.get("crudo", ""):
        _guardar_rutas({**rutas, "crudo": carpeta_crudo})
    # el kit se descomprime en la misma carpeta del video: con la carpeta cargada, todo va con ruta completa (sin eso,
    # Premiere no encuentra la intro y la secuencia arranca en «Media offline»); sin carpeta, van por nombre
    carpeta_marca = carpeta_crudo
    linea, avisos = ed.resumen_marca(pre, fmt, io=marca, mosca=mosca)
    st.html(f'<p class="amb-rr-marca"><b>{"Vertical" if fmt == "v" else "Horizontal"}</b> · {linea}</p>')
    from audiovisual import presets_video as pv
    from audiovisual.pagina import _tabla_rutas

    filas = ed.rutas_xml(pre, fmt, io=marca, mosca=mosca,
                         web={"nombre": crudo, "carpeta_crudo": carpeta_crudo, "carpeta_marca": carpeta_marca})
    with st.container(border=True, key="rw_rutas"):
        st.html('<p class="amb-rr-sub">Rutas que va a escribir el XML</p>' + _tabla_rutas(filas))
        piezas, peso = pv.kit_formato(pre, fmt, marca, mosca)
        if piezas:
            k1, k2 = st.columns([1.15, 1], vertical_alignment="center", gap="small")
            k1.download_button(
                f"Descargar kit de {nombre_seccion} · {'vertical' if fmt == 'v' else 'horizontal'} ({peso})",
                pv.zip_archivos(piezas), file_name=f"kit_{seccion}_{'9x16' if fmt == 'v' else '16x9'}.zip",
                mime="application/zip", icon=":material/folder_zip:", width="stretch",
                key=f"rw_kit_{seccion}_{fmt}", on_click="ignore")
            k2.caption("Bajalo una sola vez y descomprimilo **en la misma carpeta que el video crudo**.")
        if carpeta_crudo:
            st.caption(f"Todo apunta a **{carpeta_crudo}**: tené ahí el video crudo **{crudo}** y el kit de "
                       f"{nombre_seccion} descomprimido, y Premiere abre la secuencia sin pedir nada.")
        else:
            st.caption(f"Sin la carpeta del video, el XML lleva solo los nombres y Premiere abre con «Media offline»: "
                       f"cargá arriba la carpeta donde están **{crudo}** y el kit de {nombre_seccion}, o ubicalos con "
                       "«Vincular medios».")
    for a in avisos:
        st.warning(a, icon=":material/warning:")
    try:
        xml = ed.xml_premiere(bloques, pre, None, secuencia, formato=fmt,
                              fuente={"nombre": crudo, "fps": fps, "ancho": ancho, "alto": alto,
                                      "duracion": max(b["out_s"] for b in bloques) + 1, "marca": marca,
                                      "mosca": mosca, "carpeta_crudo": carpeta_crudo,
                                      "carpeta_marca": carpeta_marca})
    except ed.ErrorEditor as e:
        st.warning(str(e))
        return
    lado = "1920 × 1080" if fmt == "h" else "1080 × 1920"
    registro = {"on_click": _registrar_export, "args": (bloques, fmt, crudo, seccion)}
    st.download_button(f"Descargar XML para Premiere / DaVinci · {lado}", xml, file_name=f"{base}.xml",
                       mime="application/xml", icon=":material/movie:", type="primary", width="stretch",
                       key="rw_d_xml", **registro)
    st.download_button("Descargar guía / SRT para CapCut", ed.srt_capcut(bloques, titulo),
                       file_name=f"{base}_capcut.srt", mime="application/x-subrip", icon=":material/subtitles:",
                       width="stretch", key="rw_d_srt", **registro)
    st.caption(f"**Premiere / DaVinci:** Archivo → Importar → el .xml: aparece la secuencia «{secuencia}». Cuando lo "
               "pida, ubicá el crudo («Vincular medios»). **CapCut no lee XML;** usá el SRT y los timecodes para "
               "cortar en segundos: importá el .srt sobre el crudo y cada subtítulo marca un bloque.")
    with st.expander("Más archivos (guion, EDL, timecodes y cortes para el editor local)", icon=":material/folder_zip:"):
        d1, d2, d3, d4 = st.columns(4, gap="small")
        d1.download_button("Guion (.txt)", guion, file_name=f"{base}_guion.txt", mime="text/plain",
                           icon=":material/description:", width="stretch", key="rw_d_guion")
        d2.download_button("EDL", ed.edl(bloques, fps, crudo, base), file_name=f"{base}.edl", mime="text/plain",
                           icon=":material/list:", width="stretch", key="rw_d_edl")
        d3.download_button("Timecodes (.csv)", _csv(bloques, fps), file_name=f"{base}_timecodes.csv",
                           mime="text/csv", icon=":material/table:", width="stretch", key="rw_d_csv")
        d4.download_button("Cortes (.json)", _cortes_json(bloques, seccion, crudo), file_name=f"{base}_cortes.json",
                           mime="application/json", icon=":material/upload_file:", width="stretch", key="rw_d_json")
        st.caption("El .json se importa en el editor local («Importar cortes de la web») sobre el crudo.")
