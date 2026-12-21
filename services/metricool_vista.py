"""Panel Admin · Metricool: conexión (API o CSV semanal) en «Filtros & Marfeel» y el contraste contra el Oráculo en
«Aprendizaje». La lógica y el guardado en Neon están en services/metricool.py."""
from __future__ import annotations

import html
import logging
import os

import streamlit as st

from services import metricool as mc

NIVEL_CLASE = {"Alto": "ok", "Medio": "aj", "Bajo": "no"}


def _miles(v) -> str:
    return "—" if v is None else f"{v:,.0f}".replace(",", ".")


def _linea_estado() -> None:
    e = mc.estado()
    if not e.get("fecha"):
        st.info("Todavía no se cargó ninguna publicación de Instagram. Conectá la API o subí el CSV semanal de "
                "Metricool: desde la primera carga se arma el contraste en «Aprendizaje».", icon=":material/info:")
        return
    from herramientas.filtros_calidad import motor

    dias, txt = motor.antiguedad(e["fecha"])
    linea = (f"Última sincronización: **{txt}** ({e['fecha']}) · origen: **{e.get('origen', '—')}** · "
             f"{e.get('leidas', 0)} publicaciones ({e.get('nuevas', 0)} nuevas, {e.get('actualizadas', 0)} actualizadas)")
    if dias is not None and dias > 7:
        st.warning(linea + ". Se recomienda actualizar 1 vez por semana.", icon=":material/history:")
    else:
        st.success(linea + ".", icon=":material/check_circle:")


def _resultado(r: dict) -> None:
    """Guarda el aviso y recarga, así la línea de «Última sincronización» ya muestra esta carga."""
    st.session_state["mc_msg"] = (f"Listo: {r['leidas']} publicaciones ({r['nuevas']} nuevas, {r['actualizadas']} actualizadas). "
               f"{r['vinculados']} quedaron vinculadas con un análisis del Oráculo.")
    st.rerun()


def admin(yo: dict) -> None:
    """Bloque «Metricool / Redes (Instagram)» de Panel Admin → Filtros & Marfeel."""
    autor = str(yo.get("nombre") or yo.get("email") or "")
    with st.container(border=True, key="mc_card"):
        st.markdown("##### :material/photo_camera: Metricool / Redes (Instagram)")
        st.caption("Trae el alcance, los guardados, los compartidos y las interacciones de cada publicación de Instagram "
                   "y los compara con el puntaje que les dio el Oráculo (ver «Aprendizaje»).")
        _linea_estado()
        if msg := st.session_state.pop("mc_msg", None):
            st.success(msg, icon=":material/task_alt:")
        t_api, t_csv, t_auto = st.tabs([":material/cable: Conexión por API", ":material/upload_file: CSV semanal",
                                        ":material/schedule: Automático"])
        with t_api:
            _api(autor)
        with t_csv:
            _csv(autor)
        with t_auto:
            _automatico()


def _api(autor: str) -> None:
    c = mc.conexion()
    render = c["desde_render"]
    st.caption("Requiere el plan Advanced de Metricool (o superior). El API Token está en Metricool → Configuración de "
               "la cuenta → API; el User ID y el Blog ID aparecen en la URL al abrir la marca (userId=… y blogId=…). "
               "Si están cargados en Render (METRICOOL_API_TOKEN, METRICOOL_USER_ID, METRICOOL_BLOG_ID), ganan "
               "sobre lo de acá.")
    with st.form("mc_api", border=False):
        token = st.text_input("API Token (X-Mc-Auth)", type="password", disabled=render["token"],
                              placeholder="Configurado en Render" if render["token"] else
                              ("•••• guardado (dejalo vacío para conservarlo)" if c["token"] else "Pegá el token"),
                              key="mc_token")
        a, b, d = st.columns([1, 1, 1])
        user = a.text_input("User ID", c["user_id"], disabled=render["user_id"], key="mc_user")
        blog = b.text_input("Blog ID", c["blog_id"], disabled=render["blog_id"], key="mc_blog")
        dias = d.selectbox("Período a traer", [7, 14, 30, 60, 90], index=[7, 14, 30, 60, 90].index(c["dias"])
                           if c["dias"] in (7, 14, 30, 60, 90) else 2, format_func=lambda x: f"Últimos {x} días",
                           key="mc_dias")
        g, p, s, _ = st.columns([1, 1.2, 1.3, 1.5])
        guardar = g.form_submit_button("Guardar", icon=":material/save:")
        probar = p.form_submit_button("Probar conexión", icon=":material/cable:")
        sincronizar = s.form_submit_button("Sincronizar ahora", icon=":material/sync:", type="primary")
    if guardar or probar or sincronizar:
        try:
            mc.guardar_conexion("" if render["token"] else token, c["user_id"] if render["user_id"] else user,
                                c["blog_id"] if render["blog_id"] else blog, dias, autor)
        except Exception as e:
            st.error(f"No se pudo guardar ({type(e).__name__}).")
            return
        if guardar:
            st.success("Conexión guardada.")
    if probar:
        with st.spinner("Probando la conexión con Metricool…"):
            try:
                st.success(mc.probar())
            except mc.ErrorMetricool as e:
                st.error(str(e))
    if sincronizar:
        with st.spinner(f"Trayendo las publicaciones de los últimos {dias} días…"):
            r = None
            try:
                r = mc.sincronizar(dias, "api", autor)
            except mc.ErrorMetricool as e:
                st.error(str(e))
            except Exception:
                logging.exception("metricool: sincronizar")
                st.error("No se pudo sincronizar ahora. Probá de nuevo en un rato o usá el CSV semanal.")
        if r:
            _resultado(r)


def _csv(autor: str) -> None:
    st.caption("Para planes sin API: en Metricool abrí Analítica → Instagram → Publicaciones, elegí los últimos 7 días "
               "y exportá a CSV. Acepta las columnas en español o en inglés (Date, Text, Link, Reach, Likes, Comments, "
               "Saved, Shares, Interactions). Las publicaciones repetidas se actualizan, no se duplican.")
    st.html('<table class="amb-fc-det amb-fc-cols"><thead><tr><td>Columna</td><td>Qué es</td><td>Formato</td><td></td>'
            '</tr></thead><tbody>' + "".join(
                f"<tr><td><code>{a}</code></td><td>{html.escape(b)}</td><td>{html.escape(c)}</td><td>{html.escape(d)}</td></tr>"
                for a, b, c, d in mc.COLUMNAS_EJEMPLO) + "</tbody></table>")
    st.download_button("Descargar CSV de ejemplo", mc.CSV_EJEMPLO.encode("utf-8"), "metricool_instagram_ejemplo.csv",
                       "text/csv", icon=":material/download:", key="mc_ejemplo")
    arch = st.file_uploader("Export de Metricool (CSV o JSON)", type=["csv", "json"], key="mc_archivo")
    if arch is not None and st.button("Importar publicaciones", icon=":material/upload:", key="mc_importar",
                                      type="primary"):
        try:
            r = mc.importar_archivo(arch.getvalue(), arch.name, autor)
        except mc.ErrorMetricool as e:
            r = None
            st.error(str(e))
        except Exception as e:
            logging.exception("metricool: importar CSV")
            st.error(f"No se pudo leer el archivo ({type(e).__name__}).")
            return
        if r:
            _resultado(r)


def _automatico() -> None:
    base = (os.getenv("PUBLIC_BASE_URL", "") or os.getenv("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")
    ok = bool(os.getenv("METRICOOL_WEBHOOK_SECRET", "").strip())
    st.caption("Para que se actualice solo cada semana, un cron (cron-job.org), Make o Zapier llama a este endpoint. "
               "Sin cuerpo, sincroniza por la API de Metricool; con un JSON o un CSV en el cuerpo, guarda esas "
               "publicaciones. En los dos casos no duplica y vuelve a cruzar con el Oráculo.")
    st.code(f"POST {base or 'https://<tu-servicio>.onrender.com'}/api/metricool/ingestar\n"
            "X-Metricool-Secret: <METRICOOL_WEBHOOK_SECRET>", language="http")
    if ok:
        st.markdown(":material/check_circle: `METRICOOL_WEBHOOK_SECRET` está cargado en Render: el endpoint está activo.")
    else:
        st.markdown(":material/error: Falta `METRICOOL_WEBHOOK_SECRET` en Render: hasta cargarlo, el endpoint responde "
                    "503 y no acepta datos.")


# ---------------------------------------------------------------- Aprendizaje

def _celda_nivel(n: str | None) -> str:
    return f'<td><span class="amb-mc-nivel {NIVEL_CLASE.get(n or "", "")}">{n or "—"}</span></td>'


@st.fragment
def contraste() -> None:
    """«Contraste: Puntaje vs. Resultado Real en IG» en Panel Admin → Aprendizaje."""
    st.markdown("##### Contraste: Puntaje vs. Resultado Real en IG")
    try:
        c = mc.contraste()
    except Exception:
        logging.exception("metricool: contraste")
        st.warning("No se pudo armar el contraste ahora. Probá de nuevo en un momento.")
        return
    if not c["total"]:
        st.caption("Todavía no hay publicaciones de Instagram cargadas. Conectá Metricool en «Filtros & Marfeel» "
                   "(API o CSV semanal) y acá aparece cuánto acierta el Oráculo.")
        return
    e = c["estado"]
    tarjetas = [
        ("Precisión del Oráculo", "—" if c["precision"] is None else f"{c['precision']} %",
         f"de {c['altos']} piezas con puntaje alto (80+), rindieron sobre el promedio" if c["altos"]
         else "todavía sin piezas de puntaje alto vinculadas",
         "" if c["precision"] is None else "ok" if c["precision"] >= 70 else "aj" if c["precision"] >= 50 else "no"),
        ("Aciertos totales", "—" if c["aciertos"] is None else f"{c['aciertos']} %",
         f"sobre {c['vinculados']} piezas vinculadas", ""),
        ("Publicaciones del período", str(c["total"]), f"{c['vinculados']} con análisis del Oráculo", ""),
        ("Última sincronización", f'{e["fecha"][8:10]}/{e["fecha"][5:7]} {e["fecha"][11:16]}' if e.get("fecha") else "—",
         e.get("origen") or "sin cargas", ""),
    ]
    st.html('<div class="amb-kpis">' + "".join(
        f'<div class="amb-kpi {k}"><span>{html.escape(t)}</span><b>{html.escape(v)}</b><small>{html.escape(s)}</small></div>'
        for t, v, s, k in tarjetas) + "</div>")
    st.caption("Rendimiento real: alcance (35 %), guardados (25 %), compartidos (20 %) e interacciones (20 %), cada uno "
               "contra el promedio de las publicaciones del período (últimos 90 días). Alto: 20 % o más sobre el "
               "promedio; Bajo: 20 % o más por debajo. Puntaje del Oráculo: alto 80+, medio 60-79, bajo menos de 60.")
    solo = st.toggle("Solo las vinculadas con un análisis", value=bool(c["vinculados"]), key="mc_solo")
    vis = [f for f in c["filas"] if f["analisis"] or not solo][:60]
    cab = "".join(f"<th>{h}</th>" for h in ("Fecha", "Pieza", "Formato", "Puntaje Oráculo", "Alcance", "Guardados",
                                             "Compartidos", "Rendimiento real", "Resultado"))
    cuerpo = ""
    for f in vis:
        p, a, r = f["post"], f["analisis"], f["real"]
        tit = (a["titulo"] if a else "") or p["texto"] or p["url"]
        link = (f'<a href="{html.escape(p["url"])}" target="_blank" rel="noopener">{html.escape(tit[:80])}</a>'
                if p["url"].startswith("http") else html.escape(tit[:80]))
        res = f["resultado"]
        cuerpo += (f'<tr><td class="fecha">{html.escape(p["fecha"])}</td><td class="ppal">{link}'
                   + (' <small>· manual</small>' if p["vinculo"] == "manual" and a else "") + "</td>"
                   f'<td>{html.escape((a or {}).get("formato") or p["tipo"] or "—")}</td>'
                   f'<td class="pts {"" if not a else NIVEL_CLASE.get(f["pred"] or "", "")}">{a["global"] if a and a["global"] is not None else "—"}</td>'
                   f'<td>{_miles(p["alcance"])}</td><td>{_miles(p["guardados"])}</td><td>{_miles(p["compartidos"])}</td>'
                   + _celda_nivel(r["nivel"] if r else None)
                   + (f'<td><span class="amb-mc-res {"ok" if res == "Acierto" else "no"}">{res}</span></td>' if res
                      else "<td>—</td>") + "</tr>")
    if not cuerpo:
        cuerpo = '<tr><td colspan="9">Ninguna publicación quedó vinculada todavía: asociala abajo a mano.</td></tr>'
    st.html(f'<div class="amb-tabla-w amb-fc-ult"><table class="amb-tabla"><thead><tr>{cab}</tr></thead>'
            f'<tbody>{cuerpo}</tbody></table></div>')
    st.markdown("**Insights para recalibrar pesos**")
    if c["insights"]:
        st.markdown("\n".join(f"- {i}" for i in c["insights"]))
        st.caption("Los pesos se cambian en «Filtros & Marfeel» → Control de Filtros. Son lecturas orientativas: "
                   "ganan confianza con más piezas vinculadas.")
    else:
        st.caption("Hacen falta al menos 4 piezas vinculadas con su análisis para leer qué reglas y filtros coinciden "
                   "con Instagram.")
    _vincular(c)


def _vincular(c: dict) -> None:
    """Asociar o corregir a mano el análisis de una publicación."""
    from herramientas.filtros_calidad import historial

    with st.expander("Asociar o corregir el vínculo de una publicación"):
        posts = {f["post"]["id"]: f for f in c["filas"]}
        pid = st.selectbox("Publicación", list(posts), index=None, key="mc_v_post",
                           format_func=lambda i: f'{posts[i]["post"]["fecha"]} · {(posts[i]["post"]["texto"] or posts[i]["post"]["url"])[:80]}'
                                                 + (" · vinculada" if posts[i]["analisis"] else ""),
                           placeholder="Elegí la publicación de Instagram")
        if pid is None:
            return
        post = posts[pid]["post"]
        analisis = historial.ultimos(400)
        sugeridos = [a for _, a in mc.candidatos(post, analisis, 5)]
        resto = [a for a in analisis if a not in sugeridos]
        opciones = [None] + [a["id"] for a in sugeridos + resto][:300]
        por_id = {a["id"]: a for a in analisis}
        actual = post["analisis_id"] if post["analisis_id"] in por_id else None
        elegido = st.selectbox(
            "Análisis del Oráculo", opciones, index=opciones.index(actual) if actual in opciones else 0, key=f"mc_v_a_{pid}",
            format_func=lambda i: "Sin análisis (no vincular)" if i is None else
            ("★ " if por_id[i] in sugeridos else "") + f'{por_id[i]["creado"]} · {por_id[i]["global"] if por_id[i]["global"] is not None else "—"}'
            f' · {(por_id[i]["titulo"] or por_id[i]["tema"] or "sin título")[:70]}')
        st.caption("★ = sugeridos por parecido de texto y fecha. Un vínculo manual no lo cambia el cruce automático.")
        if st.button("Guardar vínculo", icon=":material/link:", key="mc_v_guardar"):
            try:
                mc.vincular(pid, elegido)
                st.success("Vínculo guardado.")
                st.rerun(scope="fragment")
            except Exception as e:
                st.error(f"No se pudo guardar ({type(e).__name__}).")
