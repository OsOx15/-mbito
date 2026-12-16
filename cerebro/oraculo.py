"""Pestaña «Oráculo de Piezas y Notas»: subir una placa, un carrusel (hasta 8) o pegar una nota, elegir canal y
recibir veredicto, puntajes, diagnóstico por slide o párrafo y 2 propuestas mejoradas. Debajo, el historial para
marcar cómo rindió cada pieza (eso alimenta el aprendizaje)."""
from __future__ import annotations

import gc
import html
import logging
import re

import streamlit as st

from services import oraculo

# semáforo (los dos primeros nombres viejos quedan para el historial anterior al puntaje 0-100)
COLOR = {"Listo para publicar": "#0E7A4E", "Ajustar antes de salir": "#A15C00", "Replantear enfoque": "#B42318",
         "Publicar así": "#0E7A4E", "Ajustar antes de publicar": "#A15C00"}
CLASE = {"#0E7A4E": "ok", "#A15C00": "aj", "#B42318": "no"}


def _orden_natural(nombre: str):
    return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", nombre)]


def _autor(usuario: dict | None) -> str:
    u = usuario or {}
    return str(u.get("nombre") or u.get("email") or "")


MODOS = (":material/upload: Placa, carrusel o texto", ":material/link: Analizar desde link (URL)")


def _desde_link() -> dict | None:
    """Lee la nota del link. Si no se puede, deja el aviso en orc_error y devuelve None."""
    from services import extractor_url

    url = st.session_state.get("orc_url", "").strip()
    if not url:
        st.session_state["orc_error"] = "Pegá el link de la nota."
        return None
    try:
        nota = extractor_url.extraer(url)
    except extractor_url.ErrorExtraccion as e:
        st.session_state["orc_error"] = (f"{e} Copiá el copy o el texto y subí la captura en «Placa, carrusel o "
                                         "texto» para analizarlo igual.")
        return None
    except Exception:
        logging.exception("Oráculo: lectura del link")
        st.session_state["orc_error"] = ("No se pudo leer ese link. Copiá el título y el texto en «Placa, carrusel "
                                         "o texto» y analizalo igual.")
        return None
    nota["imagen"] = extractor_url.imagen(nota.get("imagen_url", ""))
    return nota


def _metricas_marfeel(url: str) -> dict | None:
    """Métricas reales de una nota de ambito.com: caché del Radar o del ranking; en vivo solo si hay cupo libre."""
    try:
        from services import marfeel_client

        return marfeel_client.metricas_url(url)
    except Exception:
        logging.info("Oráculo: sin métricas de Marfeel para el link", exc_info=True)
        return None


def _texto_marfeel(m: dict | None) -> str:
    try:
        from services import marfeel_client

        return marfeel_client.texto_metricas(m)
    except Exception:
        return ""


def _analizar(usuario: dict | None) -> None:
    s = st.session_state
    nota = None
    if s.get("orc_modo") == MODOS[1]:
        nota = _desde_link()
        if not nota:
            return
        archivos = []
        cuerpo = nota["cuerpo"]
        if nota.get("volanta"):
            cuerpo = f"Volanta: {nota['volanta']}\n\n{cuerpo}"
        titulo, bajada, texto = nota["titulo"], nota["bajada"], cuerpo
        if not s.get("orc_tema", "").strip() and nota.get("seccion"):
            s["orc_tema_link"] = nota["seccion"]
    else:
        archivos = sorted(s.get("orc_archivos") or [], key=lambda a: _orden_natural(a.name))
        titulo, bajada, texto = (s.get("orc_titulo", "").strip(), s.get("orc_bajada", "").strip(),
                                 s.get("orc_texto", "").strip())
    if not archivos and not nota and not (titulo or texto):
        s["orc_error"] = "Subí al menos una imagen o pegá el título y el texto de la nota."
        return
    aviso = ""
    if len(archivos) > oraculo.MAX_IMAGENES:
        aviso = f"Se analizaron las primeras {oraculo.MAX_IMAGENES} imágenes (el tope por carrusel)."
        archivos = archivos[:oraculo.MAX_IMAGENES]
    imagenes = []
    try:
        for a in archivos:  # de a una: se achica y se suelta el original enseguida
            crudo = a.getvalue()
            imagenes.append(oraculo.preparar_imagen(crudo))
            del crudo
        if nota and nota.get("imagen"):
            try:
                imagenes.append(oraculo.preparar_imagen(nota.pop("imagen")))
            except Exception:  # imagen principal ilegible: se analiza solo el texto
                logging.info("Oráculo: la imagen principal del link no se pudo leer")
    except Exception:
        logging.exception("Oráculo: imagen ilegible")
        s["orc_error"] = "Alguna imagen no se pudo leer. Probá con PNG, JPG o WEBP."
        return
    canal = s.get("orc_canal") or oraculo.CANALES[0]
    medido = _metricas_marfeel(nota.get("url") or s.get("orc_url", "")) if nota else None
    try:
        tema = s.get("orc_tema", "").strip() or (s.pop("orc_tema_link", "") if nota else "")
        r = oraculo.analizar(imagenes, canal, titulo, bajada, texto, tema, _texto_marfeel(medido))
    except Exception as e:  # cuota, red o respuesta rara: evaluación local por reglas, nada se rompe
        logging.warning("Oráculo: IA no disponible, respaldo local (%s: %s)", type(e).__name__, e)
        try:
            from services import ai_client, respaldo_local

            exitosos = [f["titulo"] for f in oraculo.patrones()[0]]
            r = respaldo_local.oraculo([respaldo_local.medir_imagen(i) for i in imagenes], canal, titulo, bajada,
                                       texto, exitosos)
            ai_client.anotar_respaldo(3, "reglas locales")
        except Exception:
            logging.exception("Oráculo: tampoco funcionó el respaldo local")
            s["orc_error"] = ("El Oráculo no pudo analizar la pieza ahora. Esperá un minuto y probá de nuevo; lo "
                              "cargado queda acá.")
            return
    finally:
        n = len(imagenes)
        imagenes.clear()
        gc.collect()
    tipo = (f"publicación de {nota['red']}" if nota.get("red") else "nota web") if nota else ("carrusel" if n > 1 else ("placa" if n == 1 else "nota"))
    nombre = titulo or (r.get("propuestas") or [{}])[0].get("titular", "") or f"{tipo.capitalize()} sin título"
    try:
        r["id"] = oraculo.guardar(_autor(usuario), canal, tipo, r.get("tema", ""), nombre[:200], r["veredicto"],
                                  r["puntajes"], r.get("rasgos", ""), r.get("global"))
    except Exception:
        logging.exception("Oráculo: no se pudo guardar en el historial")
        r["id"] = None
    if nota:
        aviso = ("La nota está restringida o se leyó incompleta: el análisis usa lo que se pudo leer."
                 if nota.get("restringida") else aviso)
        r["fuente"] = {k: nota.get(k, "") for k in ("titulo", "medio", "url", "fecha", "red")}
        r["fuente"]["imagen"] = n > 0
        r["fuente"]["marfeel"] = _texto_marfeel(medido)
    r.update({"canal": canal, "tipo": tipo, "n": n, "aviso": aviso})
    s["orc_resultado"] = r


def _resultado(r: dict) -> None:
    if "global" not in r:  # resultado viejo en la sesión (escala de 10): se vuelve a analizar
        st.caption("Este resultado es de la versión anterior del Oráculo. Tocá «Analizar efectividad» de nuevo.")
        return
    g, color = r["global"], COLOR.get(r["veredicto"], "#004B93")
    cuantas = f" · {r['n']} imágenes" if r["n"] > 1 else ""
    if f := r.get("fuente"):
        st.html(f'<div class="amb-orc-fuente"><span>{"Publicación leída" if f.get("red") else "Nota leída"} del link{" · " + html.escape(f["medio"]) if f["medio"] else ""}'
                f'{" · con imagen principal" if f.get("imagen") else ""}</span><a href="{html.escape(f["url"])}" '
                f'target="_blank" rel="noopener">{html.escape(f["titulo"] or f["url"])}</a></div>')
    barras = "".join(
        f'<div class="amb-orc-b"><span>{html.escape(nombre)}</span><b>{r["puntajes"][k]}</b>'
        f'<i><u class="{CLASE.get(COLOR[oraculo.semaforo(r["puntajes"][k])], "")}" style="width:{r["puntajes"][k]}%"></u></i></div>'
        for k, nombre in oraculo.CRITERIOS.items())
    st.html(f'<div class="amb-orc-tab {CLASE.get(color, "")}"><div class="amb-orc-g"><span>Puntaje global de efectividad</span>'
            f'<b>{g}<small>/100</small></b><em><i></i>{html.escape(r["veredicto"])}</em>'
            f'<p>{html.escape(r["canal"])} · {r["tipo"]}{cuantas}</p></div><div class="amb-orc-bs">{barras}</div></div>')
    if (r.get("fuente") or {}).get("marfeel"):
        st.caption(":material/monitoring: **Rendimiento real en Marfeel:** " + r["fuente"]["marfeel"])
    if r.get("respaldo"):
        st.caption(":material/offline_bolt: Modo respaldo activo · evaluación por reglas locales")
    st.markdown(r.get("resumen", ""))
    if r.get("aviso"):
        st.caption(r["aviso"])
    st.caption("Semáforo: 80–100 listo para publicar · 60–79 ajustar antes de salir · menos de 60 replantear enfoque. "
               "Calibrado con los umbrales de Marfeel Compass y lo que el equipo marcó en el historial.")
    izq, der = st.columns(2, gap="medium")
    with izq:
        fort = "".join(f'<li><b>{html.escape(f["punto"])}</b><p>{html.escape(f["por_que"])}</p></li>'
                       for f in r.get("fortalezas", []))
        st.markdown("##### :material/check_circle: Fortalezas (respaldadas por datos)")
        st.html(f'<ul class="amb-orc-fd ok">{fort or "<li><p>Sin fortalezas destacadas.</p></li>"}</ul>')
    with der:
        deb = "".join(f'<li><b>{html.escape(d["punto"])}</b><p>{html.escape(d["riesgo"])}</p>'
                      f'<p class="aj"><span>Ajuste:</span> {html.escape(d["ajuste"])}</p></li>'
                      for d in r.get("debilidades", []))
        st.markdown("##### :material/warning: Debilidades y riesgos detectados")
        st.html(f'<ul class="amb-orc-fd no">{deb or "<li><p>Sin debilidades relevantes.</p></li>"}</ul>')
    st.markdown("##### :material/troubleshoot: Diagnóstico " + ("slide por slide" if r["n"] > 1 else "por parte"))
    for d in r.get("diagnostico", []):
        st.markdown(f'<div class="amb-orc-dg"><b>{html.escape(d["parte"])}</b>'
                    f'<p><span class="ok">Funciona:</span> {html.escape(d["funciona"])}</p>'
                    f'<p><span class="no">Frena:</span> {html.escape(d["frena"])}</p></div>', unsafe_allow_html=True)
    st.markdown("##### :material/tips_and_updates: Recomendaciones")
    st.markdown("\n".join(f"- {x}" for x in r.get("recomendaciones", [])))
    st.markdown("##### :material/edit_note: Dos propuestas mejoradas")
    for i, p in enumerate(r.get("propuestas", []), 1):
        st.caption(f"Propuesta {i}")
        st.code(f"{p['titular']}\n\n{p['copy']}", language=None, wrap_lines=True)
    if r.get("id"):
        st.caption(f"Guardado en el historial (#{r['id']}). Cuando se publique, marcá abajo cómo rindió: así el "
                   "Oráculo aprende.")


def _marcar(id_: int) -> None:
    valor = st.session_state.get(f"orc_res_{id_}")
    try:
        oraculo.marcar(id_, resultado=valor or "")
        st.toast("Rendimiento anotado: el Oráculo lo usa desde el próximo análisis.")
    except Exception:
        logging.exception("Oráculo: no se pudo anotar el resultado")
        st.toast("No se pudo anotar ahora. Probá de nuevo.")


def _historial() -> None:
    st.markdown("#### :material/history_edu: Historial y Retroalimentación del Oráculo")
    try:
        filas = oraculo.listar(12)
    except Exception:
        logging.exception("Oráculo: no se pudo leer el historial")
        st.info("El historial no está disponible en este momento.")
        return
    if not filas:
        st.caption("Todavía no hay piezas analizadas.")
        return
    st.caption("Marcá cómo rindió cada pieza publicada. Los casos que superaron el promedio y los que rindieron bajo "
               "se usan para calibrar los diagnósticos siguientes.")
    for f in filas:
        with st.container(border=True, key=f"orc_h_{f['id']}"):
            a, b, c = st.columns([2.6, 2.4, 0.9], vertical_alignment="center")
            a.markdown(f'<div class="amb-orc-h"><b>{html.escape(f["titulo"] or "Sin título")}</b>'
                       f'<span>{html.escape(f["creado"])} · {html.escape(f["canal"])} · {html.escape(f["tipo"])} · '
                       f'<i style="color:{COLOR.get(f["veredicto"], "#004B93")}">{html.escape(f["veredicto"])}'
                       + (f' · {f["puntaje_global"]}/100' if f.get("puntaje_global") is not None else "")
                       + '</i></span></div>',
                       unsafe_allow_html=True)
            k = f"orc_res_{f['id']}"
            if k not in st.session_state:
                st.session_state[k] = f.get("resultado") or None
            b.segmented_control("Rendimiento", list(oraculo.RESULTADOS), key=k, label_visibility="collapsed",
                                on_change=_marcar, args=(f["id"],))
            with c.popover("Métricas", icon=":material/monitoring:", width="stretch"):
                m = f.get("metricas") or {}
                with st.form(f"orc_m_{f['id']}", border=False):
                    alc = st.number_input("Alcance", 0, 100_000_000, int(m.get("alcance", 0)), step=100)
                    gua = st.number_input("Guardados", 0, 10_000_000, int(m.get("guardados", 0)), step=1)
                    et = st.number_input("Engagement time (s)", 0, 3600, int(m.get("engagement_s", 0)), step=1)
                    if st.form_submit_button("Guardar métricas", icon=":material/save:", type="primary"):
                        try:
                            oraculo.marcar(f["id"], metricas={"alcance": alc, "guardados": gua, "engagement_s": et})
                            st.toast("Métricas guardadas.")
                        except Exception:
                            logging.exception("Oráculo: no se pudieron guardar las métricas")
                            st.toast("No se pudieron guardar ahora.")


def mostrar(usuario: dict | None) -> None:
    s = st.session_state
    st.markdown('<span class="amb-carga-ia" hidden data-btn="Analizar efectividad" data-msgs="Leyendo la pieza…|'
                'Leyendo el gancho…|Revisando jerarquía y legibilidad…|Cruzando con lo que rindió en Ámbito…|'
                'Escribiendo el diagnóstico…"></span>', unsafe_allow_html=True)
    st.caption("Subí una placa, un carrusel (hasta 8 imágenes, en orden) o pegá una nota, elegí el canal y tocá "
               "«Analizar efectividad». Las imágenes se achican antes de analizarse y no se guardan.")
    st.segmented_control("Canal de destino", list(oraculo.CANALES), default=oraculo.CANALES[0], key="orc_canal")
    modo = st.segmented_control("Qué vas a analizar", MODOS, default=MODOS[0], key="orc_modo") or MODOS[0]
    if modo == MODOS[1]:
        st.text_input("Link de la nota", key="orc_url", placeholder="Nota de ámbito.com u otro medio, o publicación de Instagram, TikTok, X o YouTube")
        st.caption("De una nota se lee el título, la volanta, la bajada, el cuerpo y la imagen principal. De una "
                   "publicación en redes, el copy y la portada (placa, primera imagen del carrusel o tapa del reel). "
                   "Si no se puede leer, te aviso para que pegues el texto o subas la captura.")
        st.text_input("Tema o sección (opcional)", key="orc_tema", placeholder="Si lo dejás vacío, se usa la "
                      "sección de la nota")
    else:
        izq, der = st.columns(2, gap="large")
        with izq:
            st.file_uploader("Placa o carrusel (PNG, JPG o WEBP · hasta 8, se ordenan por nombre)",
                             type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True, key="orc_archivos")
            st.text_input("Tema o sección (opcional)", key="orc_tema", placeholder="Ej.: Economía, dólar, elecciones…")
        with der:
            st.text_input("Título de la nota (opcional)", key="orc_titulo")
            st.text_input("Bajada (opcional)", key="orc_bajada")
            st.text_area("Texto de la nota (opcional)", key="orc_texto", height=110)
    st.button("Analizar efectividad", icon=":material/auto_awesome:", type="primary", key="orc_btn",
              on_click=_analizar, args=(usuario,))
    if err := s.pop("orc_error", None):
        st.warning(err)
    if r := s.get("orc_resultado"):
        _resultado(r)
    st.divider()
    _historial()
