"""Audio · modo «Escaleta de Edición para Video (PDF Ámbito)»: entrevista larga → bloques con IN/OUT → PDF A4."""
from __future__ import annotations

import gc
import hashlib
import html
import json
import logging
import re

import streamlit as st

import momentos_entrevista as me
from services import ai_client, escaleta

SUBIDAS = me.CARPETA / "subidas"


def _generar(archivo, entrevistado: str, formato: str, objetivo: int, enfoque: str) -> None:
    s = st.session_state
    datos = archivo.getvalue()
    huella = hashlib.sha1(datos).hexdigest()[:10]
    tipo = me.detect_audio_mime(datos[:16], getattr(archivo, "type", "") or "", archivo.name)
    tallo = re.sub(r"[^\w\-]+", "_", me.nombre_limpio(archivo.name)).strip("_") or "audio"
    audio = SUBIDAS / f"esc_{tallo}_{huella}{me.EXT_POR_MIME.get(tipo, '.mp3')}"
    json_dg = me.SALIDAS / f"{tallo}_{huella}_deepgram.json"  # misma caché que «Desgrabación y Notas»
    with st.status("Paso 1/3 · Preparando el audio…", expanded=True) as estado:
        try:
            SUBIDAS.mkdir(exist_ok=True)
            me.SALIDAS.mkdir(exist_ok=True)
            if json_dg.exists():
                estado.update(label="Paso 1/3 · Este audio ya estaba transcripto: reutilizo la transcripción.")
                dg = json.loads(json_dg.read_text(encoding="utf-8"))
            else:
                audio.write_bytes(datos)
                del datos
                gc.collect()
                dur = me.duracion_audio(audio)
                largo = f" ({dur / 60:.0f} min)" if dur else ""
                estado.update(label=f"Paso 1/3 · Transcribiendo la entrevista{largo} con hablantes…")
                dg = me.transcribir_con_respaldo(audio, tipo, lambda t: st.write(t))
                if dg.get("sin_hablantes"):
                    ai_client.anotar_respaldo(2, "Groq Whisper (sin separar hablantes)")
                json_dg.write_text(json.dumps(dg, ensure_ascii=False), encoding="utf-8")
            bloques = me.intervenciones(dg)
            estado.update(label=f"Paso 2/3 · Eligiendo los bloques para {objetivo} minutos "
                                f"({len(bloques)} intervenciones)…")
            e = escaleta.armar(bloques, formato, objetivo, entrevistado, enfoque,
                               on_espera=lambda: st.write(ai_client.ESPERA_MOTOR))
            estado.update(label="Paso 3/3 · Armando el PDF…")
            e["pdf"] = escaleta.pdf(e)
            e["archivo"] = f"escaleta_{tallo}.pdf"
            s["esc_resultado"] = e
            estado.update(label=f"Listo: {len(e['bloques'])} bloques, {escaleta._tc(e['total'], False)} min de corte.",
                          state="complete", expanded=False)
        except ai_client.MotorNoDisponible:
            estado.update(label="La IA no está disponible ahora", state="error")
            st.warning("Ningún motor de IA pudo armar la escaleta ahora. La transcripción quedó guardada: probá de "
                       "nuevo en unos minutos y no se vuelve a transcribir.")
        except Exception as error:  # noqa: BLE001
            logging.exception("Escaleta: falló")
            estado.update(label="No se pudo armar la escaleta", state="error")
            detalle = str(error)
            if "ningún servicio" in detalle:
                st.warning(detalle)
            else:
                st.warning("No se pudo armar la escaleta. Probá de nuevo; si sigue, avisá con el nombre del archivo.")
        finally:
            audio.unlink(missing_ok=True)  # el audio no queda en el servidor
            gc.collect()


def _vista(e: dict) -> None:
    dif = e["total"] - e["objetivo"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Crudo", escaleta._tc(e["duracion_audio"]))
    c2.metric("Corte", escaleta._tc(e["total"]), f"{'+' if dif >= 0 else '−'}{escaleta._tc(abs(dif), False)} vs. objetivo",
              delta_color="off")
    c3.metric("Bloques", len(e["bloques"]))
    c4.metric("Soundbites", len(e["soundbites"]))
    if e.get("fuera_de_rango"):
        st.warning("El corte quedó a más de un 10 % de la duración objetivo. Podés generarla de nuevo (la "
                   "transcripción ya está guardada) o ajustar sumando o quitando un bloque en el montaje.")
    st.download_button("Descargar escaleta en PDF", e["pdf"], file_name=e["archivo"], mime="application/pdf",
                       icon=":material/picture_as_pdf:", type="primary", key="esc_pdf")
    filas = "".join(
        f'<tr><td class="n">{i}</td><td><b>{html.escape(b["titulo"])}</b><small>Entra: «{html.escape(b["entra"])}»'
        f'<br>Sale: «{html.escape(b["sale"])}»</small></td><td>{escaleta._tc(b["in"])}</td>'
        f'<td>{escaleta._tc(b["out"])}</td><td>{escaleta._tc(b["dur"], False)}</td>'
        f'<td>{escaleta._tc(b["tl_in"])}</td><td>{html.escape(b["recurso"])}<small>«{html.escape(b["zocalo"])}»</small></td></tr>'
        for i, b in enumerate(e["bloques"], 1))
    st.html(f'<div class="amb-esc"><table><thead><tr><th>#</th><th>Bloque</th><th>IN crudo</th><th>OUT crudo</th>'
            f'<th>Dur.</th><th>En el corte</th><th>Recurso y zócalo</th></tr></thead><tbody>{filas}</tbody></table></div>')
    if e["soundbites"]:
        st.markdown("**Soundbites**")
        for sb in e["soundbites"]:
            aviso = "" if sb.get("literal", True) else " · _verificar: no coincide textual_"
            st.markdown(f"`{sb['tc']}` «{sb['cita']}» · {sb.get('uso', '')}{aviso}")
    if e["descartes"]:
        with st.expander(f"Minutos descartados ({len(e['descartes'])} tramos)", icon=":material/content_cut:"):
            for d in e["descartes"]:
                st.markdown(f"`{escaleta._tc(d['in'])} → {escaleta._tc(d['out'])}` {d['motivo']}")


def mostrar() -> None:
    s = st.session_state
    st.markdown('<span class="amb-carga-ia" hidden data-btn="Generar escaleta" data-msgs="Paso 1/3 · Transcribiendo '
                'la entrevista…|Paso 2/3 · Eligiendo los bloques…|Paso 3/3 · Armando el PDF…"></span>',
                unsafe_allow_html=True)
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Escaleta de edición para video</div>', unsafe_allow_html=True)
        archivo = st.file_uploader("Audio de la entrevista (.mp3, .m4a, .wav, .ogg, .aac o .webm · hasta 200 MB, "
                                   "60 minutos o más)", type=["mp3", "wav", "m4a", "ogg", "mpeg", "mp4", "aac", "webm"],
                                   key=f"esc_audio_{s.get('esc_subida', 0)}")
        c1, c2, c3 = st.columns([1.4, 1.4, 0.8])
        entrevistado = c1.text_input("Entrevistado / empresa", key="esc_quien",
                                     placeholder="Ej.: Juan Pérez, CEO de Grupo Mendizábal")
        formato = c2.selectbox("Formato", escaleta.FORMATOS, key="esc_formato")
        objetivo = c3.number_input("Duración objetivo (min)", min_value=3, max_value=60, value=20, step=1,
                                   key="esc_objetivo")
        enfoque = st.text_input("Enfoque editorial (opcional)", key="esc_enfoque", max_chars=400,
                                placeholder="Ej.: priorizá lo que dice sobre apertura económica y empleo")
        if st.button("Generar escaleta", type="primary", icon=":material/movie_edit:", disabled=archivo is None,
                     key="esc_btn"):
            _generar(archivo, entrevistado.strip(), formato, int(objetivo), " ".join(enfoque.split()))
            if s.get("esc_resultado"):
                s["esc_subida"] = s.get("esc_subida", 0) + 1  # vacía el cargador y libera la memoria
                st.rerun()
    if e := s.get("esc_resultado"):
        _vista(e)
    else:
        st.caption("Se transcribe con hablantes y se eligen de 7 a 11 bloques en orden cronológico que suman la "
                   "duración objetivo, con IN y OUT en cierres de frase, recursos visuales, zócalos, soundbites "
                   "literales y los tramos descartados. El audio no queda guardado en el servidor.")
