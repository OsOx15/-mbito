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


MODOS = (":material/link: Pegar link (nota web, Instagram, TikTok, X o YouTube)",
         ":material/edit_note: Escribir título y texto / copy",
         ":material/image: Subir imagen, placa o captura")
DESTINOS = {"Web / Home": "Nota web", "Instagram Carrusel / Feed": "Post / Carrusel Instagram",
            "Reels / TikTok": "Reel / Video", "X / Twitter": "Portada X"}
NIVEL = [(80, "Muy buen potencial", "ok"), (60, "Bien, puede mejorar", "aj"), (0, "Flojo", "no")]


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


def _comparacion(m: dict | None) -> str:
    try:
        from services import marfeel_client

        return marfeel_client.comparar(m)
    except Exception:
        logging.info("Oráculo: sin comparación con Marfeel", exc_info=True)
        return ""


def _analizar(usuario: dict | None) -> None:
    s = st.session_state
    nota = None
    modo = s.get("orc_modo") or MODOS[0]
    if modo == MODOS[0]:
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
        archivos = (sorted(s.get("orc_archivos") or [], key=lambda a: _orden_natural(a.name))
                    if modo == MODOS[2] else [])
        titulo, bajada, texto = (s.get("orc_titulo", "").strip(), s.get("orc_bajada", "").strip(),
                                 s.get("orc_texto", "").strip())
    if not archivos and not nota and not (titulo or texto):
        s["orc_error"] = ("Subí al menos una imagen." if modo == MODOS[2] else
                          "Escribí al menos el título o el texto / copy.")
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
    try:
        from services import respaldo_local as _rl

        medidas = [_rl.medir_imagen(i) for i in imagenes]  # resolución y contraste para el filtro editorial
    except Exception:
        medidas = []
    canal = s.get("orc_canal") or oraculo.CANALES[0]
    medido = _metricas_marfeel(nota.get("url") or s.get("orc_url", "")) if nota else None
    comparacion = _comparacion(medido)
    real = " ".join(x for x in (_texto_marfeel(medido), comparacion if medido else "") if x)
    try:
        tema = s.get("orc_tema", "").strip() or (s.pop("orc_tema_link", "") if nota else "")
        r = oraculo.analizar(imagenes, canal, titulo, bajada, texto, tema, real)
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
    r["comparacion"] = comparacion
    r.update({"canal": canal, "tipo": tipo, "n": n, "aviso": aviso})
    # motor de 4 filtros: todo análisis pasa por acá y queda en historial_analisis
    estado = s.get("orc_estado") or ("existente" if nota else "nueva")
    pieza = {"titulo": titulo, "bajada": bajada, "texto": texto, "canal": canal, "tipo": tipo, "n_imagenes": n,
             "medidas": medidas, "tema": s.get("orc_tema", "").strip() or r.get("tema", ""),
             "url": (nota or {}).get("url", ""), "medido": medido or {},
             "ia": None if r.get("respaldo") else r}
    try:
        from herramientas.filtros_calidad import motor

        r["motor"] = motor.evaluar(pieza, estado, origen="oraculo", autor=_autor(usuario))
    except Exception:
        logging.exception("Oráculo: no corrió el motor de filtros")
    s["orc_resultado"] = r


def _nivel(g: int) -> tuple[str, str]:
    for minimo, nombre, clase in NIVEL:
        if g >= minimo:
            return nombre, clase
    return NIVEL[-1][1], NIVEL[-1][2]


def _velocimetro(g: int, clase: str) -> str:
    """Medio círculo de 0 a 100 (SVG)."""
    import math

    ang = math.pi * (1 - max(0, min(100, g)) / 100)
    x, y = 100 + 80 * math.cos(ang), 100 - 80 * math.sin(ang)
    largo = 1 if g > 100 else 0
    return (f'<svg class="amb-orc-vel {clase}" viewBox="0 0 200 112" role="img" aria-label="Puntaje {g} de 100">'
            '<path d="M20 100 A80 80 0 0 1 180 100" class="fondo"/>'
            + (f'<path d="M20 100 A80 80 0 {largo} 1 {x:.1f} {y:.1f}" class="valor"/>' if g > 0 else "")
            + f'<text x="100" y="92" class="num">{g}</text><text x="100" y="108" class="de">de 100</text></svg>')


def _resultado(r: dict) -> None:
    if "global" not in r:  # resultado viejo en la sesión (escala de 10): se vuelve a analizar
        st.caption("Este resultado es de la versión anterior. Tocá «Evaluar pieza» de nuevo.")
        return
    g = int(r["global"])
    nombre, clase = _nivel(g)
    st.html('<div class="amb-orc-paso"><span>3</span>Resultado</div>')
    if f := r.get("fuente"):
        st.html(f'<div class="amb-orc-fuente"><span>{"Publicación leída" if f.get("red") else "Nota leída"} del link{" · " + html.escape(f["medio"]) if f["medio"] else ""}'
                f'{" · con imagen principal" if f.get("imagen") else ""}</span><a href="{html.escape(f["url"])}" '
                f'target="_blank" rel="noopener">{html.escape(f["titulo"] or f["url"])}</a></div>')
    if m := r.get("motor"):
        _resultado_motor(r, m)
        return
    barras = "".join(
        f'<div class="amb-orc-b"><span>{html.escape(n)}</span><b>{r["puntajes"][k]}</b>'
        f'<i><u class="{_nivel(int(r["puntajes"][k]))[1]}" style="width:{r["puntajes"][k]}%"></u></i></div>'
        for k, n in oraculo.CRITERIOS.items())
    real = (r.get("fuente") or {}).get("marfeel", "")
    st.markdown(f'<div class="amb-orc-tab {clase}"><div class="amb-orc-g">{_velocimetro(g, clase)}'
            f'<em><i></i>{nombre}</em><p>{html.escape(DESTINOS.get(r["canal"], r["canal"]))} · {r["tipo"]}'
            f'{" · " + str(r["n"]) + " imágenes" if r["n"] > 1 else ""}</p></div>'
            f'<div class="amb-orc-bs">{barras}'
            + (f'<div class="amb-orc-real"><b>Rendimiento real en Marfeel</b>{html.escape(real)}</div>' if real else "")
            + (f'<div class="amb-orc-cmp">{html.escape(r["comparacion"])}</div>' if r.get("comparacion") else "")
            + '</div></div>', unsafe_allow_html=True)
    if r.get("respaldo"):
        st.caption(":material/offline_bolt: Modo respaldo activo · evaluación por reglas locales")
    if r.get("resumen"):
        st.markdown(r["resumen"])
    if r.get("aviso"):
        st.caption(r["aviso"])
    a, b = st.columns(2, gap="medium")
    with a:
        fort = "".join(f'<li><b>{html.escape(f["punto"])}</b><p>{html.escape(f["por_que"])}</p></li>'
                       for f in r.get("fortalezas", []))
        st.html('<div class="amb-orc-bloque ok"><h5><span>1</span>Qué funciona bien</h5>'
                f'<ul class="amb-orc-fd ok">{fort or "<li><p>Nada que se destaque todavía.</p></li>"}</ul></div>')
    with b:
        deb = "".join(f'<li><b>{html.escape(d["punto"])}</b><p>{html.escape(d["riesgo"])}</p>'
                      f'<p class="aj"><span>Ajuste:</span> {html.escape(d["ajuste"])}</p></li>'
                      for d in r.get("debilidades", []))
        extra = "".join(f'<li><p>{html.escape(x)}</p></li>' for x in r.get("recomendaciones", [])[:3])
        st.html('<div class="amb-orc-bloque no"><h5><span>2</span>Qué ajustar para rendir más</h5>'
                f'<ul class="amb-orc-fd no">{deb or ""}{extra or ""}'
                f'{"" if deb or extra else "<li><p>Nada importante para corregir.</p></li>"}</ul></div>')
    st.html('<div class="amb-orc-bloque cp"><h5><span>3</span>Propuestas listas para copiar</h5>'
            '<p class="amb-orc-tip">Tocá el ícono de copiar arriba a la derecha de cada propuesta.</p></div>')
    props = r.get("propuestas", [])
    cols = st.columns(max(1, min(3, len(props))), gap="small") if props else []
    for i, (col, p) in enumerate(zip(cols, props), 1):
        with col:
            st.caption(f"Propuesta {i}")
            st.code(f"{p['titular']}\n\n{p['copy']}" if p.get("copy") else p["titular"], language=None, wrap_lines=True)
    if r.get("diagnostico"):
        with st.expander("Ver el diagnóstico detallado " + ("slide por slide" if r["n"] > 1 else "por parte"),
                         icon=":material/troubleshoot:"):
            for d in r["diagnostico"]:
                st.markdown(f'<div class="amb-orc-dg"><b>{html.escape(d["parte"])}</b>'
                            f'<p><span class="ok">Funciona:</span> {html.escape(d["funciona"])}</p>'
                            f'<p><span class="no">Frena:</span> {html.escape(d["frena"])}</p></div>', unsafe_allow_html=True)
    st.caption("Escala: 80 a 100 muy buen potencial · 60 a 79 bien, puede mejorar · menos de 60 flojo. "
               + (f"Guardado en el historial (#{r['id']}): cuando se publique, marcá abajo cómo rindió y el "
                  "Oráculo aprende." if r.get("id") else ""))


def _resultado_motor(r: dict, m: dict) -> None:
    """Desglose del motor de 4 filtros + lo que solo aporta la IA (propuestas para copiar y diagnóstico por parte)."""
    from herramientas.filtros_calidad import vista

    real = (r.get("fuente") or {}).get("marfeel", "")
    extra = ((f'<div class="amb-orc-real"><b>Rendimiento real en Marfeel</b>{html.escape(real)}</div>' if real else "")
             + (f'<div class="amb-orc-cmp">{html.escape(r["comparacion"])}</div>' if r.get("comparacion") else ""))
    vista.resultado(m, extra)
    if r.get("respaldo"):
        st.caption(":material/offline_bolt: Modo respaldo activo · la lectura del Oráculo se hizo con reglas locales")
    if r.get("aviso"):
        st.caption(r["aviso"])
    props = r.get("propuestas", [])
    if props:
        st.html('<div class="amb-orc-bloque cp"><h5>Propuestas listas para copiar</h5>'
                '<p class="amb-orc-tip">Tocá el ícono de copiar arriba a la derecha de cada propuesta.</p></div>')
        cols = st.columns(max(1, min(3, len(props))), gap="small")
        for i, (col, p) in enumerate(zip(cols, props), 1):
            with col:
                st.caption(f"Propuesta {i}")
                st.code(f"{p['titular']}\n\n{p['copy']}" if p.get("copy") else p["titular"], language=None,
                        wrap_lines=True)
    if r.get("resumen") or r.get("diagnostico"):
        with st.expander("Lectura del Oráculo " + ("slide por slide" if r["n"] > 1 else "parte por parte"),
                         icon=":material/troubleshoot:"):
            if r.get("resumen"):
                st.markdown(r["resumen"])
            for d in r.get("diagnostico") or []:
                st.markdown(f'<div class="amb-orc-dg"><b>{html.escape(d["parte"])}</b>'
                            f'<p><span class="ok">Funciona:</span> {html.escape(d["funciona"])}</p>'
                            f'<p><span class="no">Frena:</span> {html.escape(d["frena"])}</p></div>', unsafe_allow_html=True)
    ids = " y ".join(x for x in (f"#{r['id']} del Oráculo" if r.get("id") else "",
                                 f"#{m['id_historial']} de filtros" if m.get("id_historial") else "") if x)
    if ids:
        st.caption(f"Guardado en el historial ({ids}). Cuando se publique, marcá abajo cómo rindió y el Oráculo aprende.")


def _marcar(id_: int) -> None:
    valor = st.session_state.get(f"orc_res_{id_}")
    try:
        oraculo.marcar(id_, resultado=valor or "")
        st.toast("Rendimiento anotado: el Oráculo lo usa desde el próximo análisis.")
    except Exception:
        logging.exception("Oráculo: no se pudo anotar el resultado")
        st.toast("No se pudo anotar ahora. Probá de nuevo.")


def _historial() -> None:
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


def _cargar_borrador() -> None:
    """Al subir un borrador, vuelca su texto en el cuadro para revisarlo antes de evaluar (no evalúa solo)."""
    from services import extraer_texto

    s = st.session_state
    s.pop("orc_borrador_err", None)
    s.pop("orc_borrador_ok", None)
    archivo = s.get("orc_borrador")
    if archivo is None:  # lo quitaron con la ×: el texto queda como está
        return
    try:
        texto = extraer_texto.extraer(archivo.name, archivo.getvalue())
    except extraer_texto.ArchivoNoLegible as e:
        s["orc_borrador_err"] = str(e)
        return
    except Exception:
        logging.exception("Oráculo: no se pudo leer el borrador %s", archivo.name)
        s["orc_borrador_err"] = "No pudimos leer el archivo. Pegá el texto en el cuadro de abajo."
        return
    avisos = []
    # si no hay título y el borrador empieza con uno (renglón corto, sin punto final), va al campo Título
    primero, _, resto = texto.partition("\n")
    if (not s.get("orc_titulo", "").strip() and resto.strip() and 12 <= len(primero) <= 140
            and not primero.rstrip().endswith((".", ":", ";"))):
        s["orc_titulo"] = primero.strip()
        texto = resto.strip()
        avisos.append("el primer renglón quedó como título")
    if s.get("orc_texto", "").strip():
        avisos.append("reemplazó el texto que había")
    s["orc_texto"] = texto
    palabras = len(texto.split())
    msg = f"Listo: volcamos {palabras:,} palabras de «{archivo.name}» en el cuadro de abajo".replace(",", ".")
    msg += (" (" + " y ".join(avisos) + ")" if avisos else "") + ". Revisalo y tocá «Evaluar pieza»."
    if len(texto) > 12000:
        msg += " Es largo: el evaluador lee los primeros 12.000 caracteres."
    s["orc_borrador_ok"] = msg


def _paso(n: int, texto: str) -> None:
    st.html(f'<div class="amb-orc-paso"><span>{n}</span>{texto}</div>')


def mostrar(usuario: dict | None) -> None:
    s = st.session_state
    st.markdown('<span class="amb-carga-ia" hidden data-btn="Evaluar pieza" data-msgs="Leyendo la pieza…|'
                'Leyendo el gancho…|Revisando jerarquía y legibilidad…|Cruzando con lo que rindió en Ámbito…|'
                'Escribiendo el diagnóstico…"></span>', unsafe_allow_html=True)
    if s.get("orc_modo") not in MODOS:
        s["orc_modo"] = MODOS[0]
    if s.get("orc_canal") not in DESTINOS:
        s["orc_canal"] = "Web / Home"
    _paso(1, "Elegí qué querés evaluar")
    modo = st.segmented_control("Qué querés evaluar", MODOS, key="orc_modo", label_visibility="collapsed") or MODOS[0]
    _paso(2, "Completá o pegá el material")
    with st.container(border=True, key="orc_material"):
        if modo == MODOS[0]:
            st.text_input("Link", key="orc_url", label_visibility="collapsed",
                          placeholder="Pegá acá el link de una nota de ambito.com o un reel de Instagram…")
            st.caption("De una nota se lee el título, la volanta, la bajada, el texto y la imagen principal; de una "
                       "publicación en redes, el copy y la portada. Si es una nota de ambito.com, también se muestran "
                       "sus lecturas reales en Marfeel.")
        elif modo == MODOS[1]:
            st.text_input("Título", key="orc_titulo",
                          placeholder="Ej.: El dólar blue tocó un nuevo máximo: qué hacer con los ahorros")
            st.text_input("Bajada (opcional)", key="orc_bajada",
                          placeholder="Ej.: Los analistas explican por qué sube y cuánto puede llegar a costar")
            st.file_uploader("Subí tu borrador (.docx, .pdf, .txt, .md) o pegá el texto abajo",
                             type=["docx", "pdf", "txt", "md", "doc"], key="orc_borrador", max_upload_size=10,
                             on_change=_cargar_borrador,
                             help="Se lee el texto del archivo y se pone en el cuadro de abajo para que lo revises. "
                                  "No se evalúa hasta que toques «Evaluar pieza».")
            if err := s.get("orc_borrador_err"):
                st.warning(err, icon=":material/description:")
            elif ok := s.get("orc_borrador_ok"):
                st.caption(f":material/check_circle: {ok}")
            st.text_area("Texto de la nota o copy (opcional)", key="orc_texto", height=160,
                         placeholder="Pegá el cuerpo de la nota o el copy del posteo…")
        else:
            st.file_uploader("Placa, carrusel o captura (PNG, JPG o WEBP · hasta 8, en orden por nombre)",
                             type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True, key="orc_archivos")
            st.text_area("Copy que va con la imagen (opcional)", key="orc_texto", height=80,
                         placeholder="Ej.: Las 5 claves del nuevo esquema cambiario: deslizá para ver")
        if s.get("orc_estado_de") != modo:  # por defecto: un link es una pieza ya publicada
            s["orc_estado"] = "existente" if modo == MODOS[0] else "nueva"
            s["orc_estado_de"] = modo
        st.segmented_control("¿La pieza ya salió?", ["nueva", "existente"], key="orc_estado",
                             format_func={"nueva": "Pieza nueva · antes de publicar",
                                          "existente": "Pieza existente · ya publicada"}.get,
                             help="Nueva: prioriza prevenir y ajustar antes de salir. Existente: qué replicar y qué "
                                  "mejorar si se reutiliza o republica.")
        a, b = st.columns([2, 1], vertical_alignment="bottom")
        with a:
            st.segmented_control("¿Dónde se va a publicar?", list(DESTINOS), format_func=DESTINOS.get, key="orc_canal")
        with b:
            st.text_input("Tema (opcional)", key="orc_tema", placeholder="Ej.: Economía, dólar…")
        st.button("Evaluar pieza", icon=":material/auto_awesome:", type="primary", key="orc_btn",
                  on_click=_analizar, args=(usuario,), width="stretch")
    if err := s.pop("orc_error", None):
        st.warning(err)
    if r := s.get("orc_resultado"):
        _resultado(r)
    with st.expander("Historial: marcá cómo rindió cada pieza (así el Oráculo aprende)", icon=":material/history_edu:"):
        _historial()
