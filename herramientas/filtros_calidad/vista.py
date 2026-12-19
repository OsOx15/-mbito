"""Vista del motor (Streamlit): desglose con divulgación progresiva + Control de Filtros & Aprendizaje del Panel Admin.

1. Cabecera: puntaje global, estado, modo (Pieza nueva / Existente) y una barra por filtro.
2. Hasta 3 sugerencias que cruzan los filtros, con los puntos que suman y a qué filtros afectan.
3. «Entender cada filtro», cerrado: qué mira cada uno y sus fortalezas, debilidades y oportunidades.
"""
from __future__ import annotations

import html
import math

import streamlit as st

from . import config, marfeel, motor
from .base import NOMBRES, ORDEN

QUE_MIRA = {
    "editorial": "Reglas de Ámbito según el formato: largo y gancho del titular (cifra, sujeto, sin fórmulas vagas ni "
                 "clickbait), jerarquía (bajada que suma, intertítulos), densidad de texto, contraste y resolución de "
                 "las imágenes, e identidad de marca (sin emojis, sin exclamaciones ni mayúsculas sostenidas). Si el "
                 "Oráculo leyó la pieza con IA, suma su lectura visual.",
    "marfeel": "Cómo rinde el tema en Ámbito según 5 índices de Marfeel Compass: CTR / recirculación, scroll, "
               "engagement time, tasa de retorno y Discover / redes. Cruza la pieza con las notas medidas del mismo "
               "tema y, si ya está publicada, con sus lecturas reales.",
    "agenda": "Qué tan oportuna es hoy: cruza el tema con los eventos de Planificación → Agenda (de 2 días atrás a 30 "
              "adelante) y con las palabras clave de las notas que mejor rinden ahora.",
    "metricool": "Próximamente: alcance, retención, guardados y compartidos de las piezas del mismo tema y formato en "
                 "las redes de Ámbito.",
}
FORMATOS = {"nota_web": "Nota web", "placa": "Placa", "carrusel": "Carrusel", "reel": "Reel / video",
            "x": "Posteo en X", "copy": "Copy de redes"}


def _clase(v: int | None) -> str:
    return "" if v is None else "ok" if v >= 80 else "aj" if v >= 60 else "no"


def _velocimetro(g: int | None, clase: str) -> str:
    v = 0 if g is None else max(0, min(100, g))
    ang = math.pi * (1 - v / 100)
    x, y = 100 + 80 * math.cos(ang), 100 - 80 * math.sin(ang)
    return (f'<svg class="amb-orc-vel {clase}" viewBox="0 0 200 112" role="img" aria-label="Puntaje {g} de 100">'
            '<path d="M20 100 A80 80 0 0 1 180 100" class="fondo"/>'
            + (f'<path d="M20 100 A80 80 0 0 1 {x:.1f} {y:.1f}" class="valor"/>' if v > 0 else "")
            + f'<text x="100" y="92" class="num">{"—" if g is None else g}</text><text x="100" y="108" class="de">de 100</text></svg>')


def _barra(k: str, f: dict, peso: float | None) -> str:
    v = f.get("score")
    if f.get("estado") == "pendiente":
        nota, ancho, clase = "Próximamente", 0, "pend"
    elif not f.get("activo"):
        nota, ancho, clase = "Apagado", 0, "pend"
    elif v is None:
        nota, ancho, clase = "Sin datos", 0, "pend"
    else:
        nota, ancho, clase = str(v), v, _clase(v)
    peso_txt = f'<small>{peso:g} %</small>' if peso else ""
    return (f'<div class="amb-orc-b amb-fc-b {clase}"><span>{html.escape(NOMBRES[k])}{peso_txt}</span>'
            f'<b>{nota}</b><i><u class="{clase}" style="width:{ancho}%"></u></i></div>')


def _veredicto(v: dict | None) -> str:
    if not v:
        return ""
    return (f'<div class="amb-fc-ver"><span>Formato recomendado</span><b>{html.escape(v["formato"])}'
            + (" (placa + carrusel)" if v["formato"] == "Ambas" else "") + f'</b><p>{html.escape(v["motivo"])}</p></div>')


def resultado(r: dict, debajo_cabecera: str = "") -> None:
    """Muestra el resultado de motor.evaluar(). `debajo_cabecera`: HTML opcional (ej. rendimiento real en Marfeel)."""
    g, clase = r.get("global"), r.get("clase", "aj")
    modo_txt = config.NOMBRE_MODO.get(r["modo"], r["modo"])
    barras = "".join(_barra(k, r["filtros"][k], r["pesos_usados"].get(k)) for k in ORDEN if k in r["filtros"])
    st.markdown(
        f'<div class="amb-orc-tab amb-fc-tab {clase}"><div class="amb-orc-g">{_velocimetro(g, clase)}'
        f'<em><i></i>{html.escape(r["etiqueta"])}</em>'
        f'<p><span class="amb-fc-modo {r["modo"]}">{modo_txt}</span> {html.escape(FORMATOS.get(r["formato"], r["formato"]))}</p></div>'
        f'<div class="amb-orc-bs">{barras}{debajo_cabecera}</div>{_veredicto(r.get("veredicto"))}</div>',
        unsafe_allow_html=True)
    sug = r.get("sugerencias") or []
    titulo = "Antes de publicar" if r["modo"] == "nueva" else "Si la reutilizás o republicás"
    if sug:
        items = "".join(
            f'<li><span class="n">{i}</span><div><b>{html.escape(s["accion"])}</b><p>{html.escape(s["por_que"])}</p>'
            f'<p class="amb-fc-chips">' + "".join(f'<em>{html.escape(x)}</em>' for x in s["filtros"])
            + f'<strong>+{s["impacto"]} pts</strong></p></div></li>'
            for i, s in enumerate(sug, 1))
        st.html(f'<div class="amb-fc-sug"><h5>{titulo}: {len(sug)} {"acción" if len(sug) == 1 else "acciones"} de '
                f'mayor impacto</h5><ol>{items}</ol></div>')
    else:
        st.html(f'<div class="amb-fc-sug"><h5>{titulo}</h5><p class="amb-fc-ok">No hay ajustes importantes: los '
                'filtros activos no encontraron nada para corregir.</p></div>')
    with st.expander("Entender cada filtro", icon=":material/tune:"):
        st.caption(f"El puntaje global es el promedio ponderado de los filtros prendidos y con datos ({modo_txt.lower()}"
                   f"). Si un filtro no tiene datos, su peso se reparte entre los demás. Evaluado en {r.get('ms', 0)} ms.")
        for k in ORDEN:
            f = r["filtros"].get(k)
            if not f:
                continue
            v = f.get("score")
            estado = ("Próximamente" if f["estado"] == "pendiente" else "Apagado en el Panel Admin" if not f.get("activo")
                      else "Sin datos" if v is None else f"{v}/100 · pesa {r['pesos_usados'].get(k, 0):g} %")
            partes = [f'<div class="amb-fc-f"><h6>{html.escape(NOMBRES[k])} <span>{estado}</span></h6>'
                      f'<p class="que">{html.escape(QUE_MIRA[k])}</p>'
                      f'<p class="exp">{html.escape(f.get("explicacion_corta", ""))}</p>']
            if f.get("detalle"):
                partes.append('<table class="amb-fc-det"><tbody>' + "".join(
                    f'<tr{" class=ref" if d.get("ref") else ""}><td>{html.escape(d["indice"])}</td><td><b>{html.escape(str(d["valor"]))}</b></td>'
                    f'<td>{html.escape(str(d.get("referencia") or ""))}</td></tr>' for d in f["detalle"]) + '</tbody></table>')
            cols = []
            for nombre, lista, cls in (("Fortalezas", f.get("fortalezas"), "ok"),
                                       ("Debilidades", [f'{d["texto"]} → {d["accion"]}' for d in f.get("debilidades", [])], "no"),
                                       ("Oportunidades", [f'{d["texto"]} → {d["accion"]}' for d in f.get("oportunidades", [])], "op")):
                lis = "".join(f"<li>{html.escape(x)}</li>" for x in (lista or [])) or "<li class='vacio'>—</li>"
                cols.append(f'<div class="{cls}"><b>{nombre}</b><ul>{lis}</ul></div>')
            if f["estado"] != "pendiente":
                partes.append(f'<div class="amb-fc-fdo">{"".join(cols)}</div>')
            st.html("".join(partes) + "</div>")


# ---------------------------------------------------------------- Panel Admin

def admin(yo: dict) -> None:
    """Todo junto (compatibilidad): configuración, índices de Compass y aprendizaje."""
    admin_config(yo)
    indices(yo)
    aprendizaje()


def admin_config(yo: dict) -> None:
    st.markdown("#### :material/tune: Control de Filtros & Aprendizaje")
    st.caption("Todo análisis del Oráculo (y de Julito) pasa por estos filtros y queda guardado en el historial. "
               "Prendé o apagá cada filtro y ajustá cuánto pesa en cada modo: entre los prendidos tienen que sumar 100 %.")
    c = config.leer()
    with st.form("fc_config", border=True):
        cols = st.columns(4)
        activos = {}
        for col, k in zip(cols, ORDEN):
            with col:
                if k == "metricool":
                    activos[k] = st.toggle(NOMBRES[k], value=False, disabled=True, key="fc_on_metricool",
                                           help="Próximamente: se activa cuando se conecte Metricool.")
                else:
                    activos[k] = st.toggle(NOMBRES[k], value=c["activos"][k], key=f"fc_on_{k}")
        pesos = {}
        for m in config.MODOS:
            st.markdown(f"**{config.NOMBRE_MODO[m]}** · " + ("prevenir y ajustar antes de salir" if m == "nueva"
                                                              else "qué replicar y qué mejorar si se reutiliza"))
            cols = st.columns(4)
            pesos[m] = {}
            for col, k in zip(cols, ORDEN):
                with col:
                    pesos[m][k] = st.number_input(f"{NOMBRES[k]} (%)", 0, 100, int(c["pesos"][m][k]), step=5,
                                                  key=f"fc_p_{m}_{k}", disabled=(k == "metricool"))
        enviar = st.form_submit_button("Guardar filtros y pesos", icon=":material/save:", type="primary")
    if enviar:
        nuevo = {"activos": activos, "pesos": pesos}
        if errs := config.errores(nuevo):
            for e in errs:
                st.error(e)
        else:
            try:
                config.guardar(nuevo, yo.get("email", ""))
                st.success("Listo: los próximos análisis usan estos filtros y pesos.")
            except Exception as e:
                st.error(f"No se pudo guardar ({e}).")


def resumen_seguro() -> dict | None:
    from . import historial

    try:
        return historial.resumen()
    except Exception:
        return None


def aprendizaje(res: dict | None = None) -> None:
    """Aprendizaje acumulado: promedio por formato, reglas que más restan y la tabla auditable de últimos análisis."""
    st.markdown("##### Aprendizaje acumulado")
    res = res or resumen_seguro()
    if res is None:
        st.warning("No se pudo leer el historial ahora. Probá de nuevo en un momento.")
        return
    if not res["total"]:
        st.caption("Todavía no hay análisis guardados. Se acumulan solos con cada evaluación del Oráculo.")
        return
    izq, der = st.columns(2, gap="medium")
    with izq:
        filas = "".join(f'<tr><td>{html.escape(FORMATOS.get(f["formato"], f["formato"]))}</td><td>{f["n"]}</td>'
                        f'<td><b>{f["promedio"] if f["promedio"] is not None else "—"}</b></td></tr>' for f in res["formatos"])
        st.html('<p class="amb-fc-tt">Promedio por formato</p><div class="amb-tabla-w"><table class="amb-tabla"><thead>'
                f'<tr><th>Formato</th><th>Análisis</th><th>Promedio</th></tr></thead><tbody>{filas}</tbody></table></div>')
        prom = " · ".join(f"{NOMBRES.get(k, k)} {v}" for k, v in res["filtros"].items() if v is not None)
        if prom:
            st.caption("Promedio de cada filtro: " + prom)
    with der:
        filas = "".join(f'<tr><td>{html.escape(x["regla"])}</td><td>{x["veces"]}</td><td>{x["pct"]} %</td></tr>'
                        for x in res["reglas"]) or '<tr><td colspan="3">Ninguna todavía.</td></tr>'
        st.html('<p class="amb-fc-tt">Reglas que más veces restan</p><div class="amb-tabla-w"><table class="amb-tabla">'
                f'<thead><tr><th>Regla</th><th>Veces</th><th>% de análisis</th></tr></thead><tbody>{filas}</tbody></table></div>')
    _ultimos()


def _celda_pts(v) -> str:
    return f'<td class="pts {_clase(v)}">{v if v is not None else "—"}</td>'


@st.fragment
def _ultimos() -> None:
    """Tabla auditable de los últimos análisis, con filtro por formato y el detalle de uno."""
    from . import historial

    st.markdown("##### Últimos análisis")
    try:
        filas = historial.ultimos(150)
    except Exception as e:
        st.warning(f"No se pudo leer el historial ahora ({type(e).__name__}).")
        return
    formatos = ["Todos"] + sorted({FORMATOS.get(f["formato"], f["formato"]) for f in filas if f["formato"]})
    a, b = st.columns([3, 1.2], vertical_alignment="bottom")
    with a:
        elegido = st.segmented_control("Formato", formatos, default="Todos", key="fc_ult_fmt")
    with b:
        modo = st.selectbox("Modo", ["Todos", "Nueva", "Existente"], key="fc_ult_modo")
    vis = [f for f in filas if (elegido in (None, "Todos") or FORMATOS.get(f["formato"], f["formato"]) == elegido)
           and (modo == "Todos" or config.NOMBRE_MODO.get(f["modo"], "").endswith(modo.lower()))][:40]
    if not vis:
        st.caption("No hay análisis con ese filtro.")
        return
    cab = "".join(f"<th>{h}</th>" for h in ("Fecha", "Formato", "Modo", "Global", *(NOMBRES[k] for k in ORDEN),
                                             "Principal ajuste u oportunidad"))
    cuerpo = "".join(
        f'<tr><td class="fecha">{html.escape(f["creado"])}</td><td>{html.escape(FORMATOS.get(f["formato"], f["formato"]))}</td>'
        f'<td><span class="amb-fc-modo {f["modo"]}">{"Nueva" if f["modo"] == "nueva" else "Existente"}</span></td>'
        + _celda_pts(f["global"]) + "".join(_celda_pts(f["puntajes"].get(k)) for k in ORDEN)
        + f'<td class="ppal" title="{html.escape(f["titulo"])}">{html.escape(f["principal"] or "—")}</td></tr>'
        for f in vis)
    st.html(f'<div class="amb-tabla-w amb-fc-ult"><table class="amb-tabla"><thead><tr>{cab}</tr></thead>'
            f'<tbody>{cuerpo}</tbody></table></div>')
    st.caption(f"Mostrando {len(vis)} de {len(filas)} análisis recientes. Pasá el mouse por el ajuste para ver el título.")
    ids = {f["id"]: f for f in vis}
    sel = st.selectbox("Ver el detalle de un análisis", list(ids), index=None, key="fc_ult_det",
                       format_func=lambda i: f'{ids[i]["creado"]} · {FORMATOS.get(ids[i]["formato"], ids[i]["formato"])}'
                                             f' · {ids[i]["global"] if ids[i]["global"] is not None else "—"} · '
                                             f'{(ids[i]["titulo"] or ids[i]["tema"] or "sin título")[:70]}',
                       placeholder="Elegí uno para ver sus sugerencias y reglas")
    if sel is None:
        return
    f = ids[sel]
    with st.container(border=True, key="fc_ult_card"):
        st.markdown(f"**{html.escape(f['titulo'] or 'Sin título')}**")
        st.caption(" · ".join(x for x in (f["creado"], config.NOMBRE_MODO.get(f["modo"], f["modo"]),
                                          FORMATOS.get(f["formato"], f["formato"]), f["tema"],
                                          f"origen: {f['origen']}" if f["origen"] else "",
                                          f"por {f['autor']}" if f["autor"] else "") if x))
        izq, der = st.columns(2, gap="medium")
        with izq:
            st.markdown("**Sugerencias que dio el motor**")
            if f["sugerencias"]:
                st.markdown("\n".join(f"{i}. {s.get('accion', '')} (+{s.get('impacto', 0)} pts)"
                                       for i, s in enumerate(f["sugerencias"], 1)))
            else:
                st.caption("Ninguna: estaba lista para publicar.")
        with der:
            st.markdown("**Reglas que restaron**")
            st.markdown("\n".join(f"- {r}" for r in f["reglas"]) if f["reglas"] else "Ninguna.")


def indices(yo: dict) -> None:
    """Reporte semanal de Marfeel Compass (scroll, retorno, recirculación) e id de Engagement Time. Todo queda en Neon."""
    g = motor.indices_guardados()
    nombres = lambda cols: ", ".join(marfeel.INDICES[c] for c in cols if c in marfeel.INDICES)
    with st.container(border=True, key="fc_compass"):
        st.markdown("##### :material/upload_file: Marfeel Compass · índices semanales")
        if g.get("filas"):
            dias, txt = motor.antiguedad(g.get("fecha", ""))
            secs = len(g.get("por_seccion") or {})
            linea = (f"Benchmark actualizado: **{txt}** ({g.get('fecha', '')}) · {len(g['filas'])} notas"
                     + (f" en {secs} secciones" if secs else "") + f" · índices: {nombres(g.get('columnas', []))}")
            if dias is not None and dias > 7:
                st.warning(linea + ". Se recomienda actualizarlo 1 vez por semana.", icon=":material/history:")
            else:
                st.success(linea + ". Se recomienda actualizarlo 1 vez por semana.", icon=":material/check_circle:")
        else:
            st.info("Todavía no se cargó ningún reporte. Sin él, Scroll Depth y Tasa de retorno salen «sin dato». "
                    "Con una carga por semana alcanza: queda guardado en la base y lo usan todos los análisis.",
                    icon=":material/info:")
        st.caption("En Compass: Explore → reporte por nota (o por sección) de los últimos 7 días → Exportar CSV. "
                   "Tiene que traer estas columnas (el nombre puede ser este o el que exporta Compass en inglés: "
                   "title, section, scroll depth, return rate, etc.). Cada carga reemplaza a la anterior.")
        st.html('<table class="amb-fc-det amb-fc-cols"><thead><tr><td>Columna</td><td>Qué es</td><td>Formato</td><td></td>'
                '</tr></thead><tbody>' + "".join(
                    f"<tr><td><code>{a}</code></td><td>{html.escape(b)}</td><td>{html.escape(c)}</td><td>{html.escape(d)}</td></tr>"
                    for a, b, c, d in motor.COLUMNAS_EJEMPLO) + "</tbody></table>")
        st.download_button("Descargar CSV de ejemplo", motor.CSV_EJEMPLO.encode("utf-8"), "compass_ejemplo.csv",
                           "text/csv", icon=":material/download:", key="fc_ejemplo")
        arch = st.file_uploader("Reporte de Compass (CSV o JSON)", type=["csv", "json"], key="fc_indices")
        if arch is not None and st.button("Importar índices", icon=":material/upload:", key="fc_importar", type="primary"):
            try:
                n = motor.importar_indices(arch.getvalue(), arch.name, yo.get("email", ""))
                st.success(f"Listo: {len(n['filas'])} notas importadas en {len(n.get('por_seccion') or {})} secciones "
                           f"({nombres(n['columnas'])}). Desde ahora los análisis las usan.")
            except Exception as e:
                st.error(str(e))
        _engagement(yo)


def _engagement(yo: dict) -> None:
    """Id de la métrica de Engagement Time (se guarda una sola vez en Neon; MARFEEL_METRICA_ET en Render gana)."""
    import os

    from services import marfeel, marfeel_client

    st.markdown("**Engagement Time (tiempo de lectura)**")
    env = os.getenv("MARFEEL_METRICA_ET", "").strip()
    actual = marfeel_client.metrica_et()
    if env:
        st.caption(f":material/check_circle: Configurado en Render (MARFEEL_METRICA_ET): `{env}`. Para cambiarlo, "
                   "editá esa variable en Render.")
        return
    st.caption(("Valor actual: `" + actual + "`. ") if actual else
               "Todavía no está cargado: mientras tanto el filtro usa de referencia los 25 s del Cerebro. ")
    st.caption("Dónde encontrarlo: en Compass abrí Explore, agregá la métrica de tiempo de lectura (Engagement time) y "
               "tocá «Get JSON API»: copiá el valor de «metrics».")
    with st.form("fc_et", border=False):
        nuevo = st.text_input("Id de la métrica de Engagement Time", actual, key="fc_et_id",
                              placeholder="ej.: averageEngagedTime")
        if st.form_submit_button("Guardar id", icon=":material/save:"):
            try:
                marfeel.guardar_metrica_et(nuevo, str(yo.get("nombre") or yo.get("email") or ""))
                motor.datos(forzar=True)
                st.success("Guardado. Los próximos análisis y la próxima actualización del benchmark lo usan.")
            except Exception as e:
                st.error(f"No se pudo guardar ({e}).")
