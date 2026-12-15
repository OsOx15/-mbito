"""Agenda de la redacción: cuatro calendarios con línea de tiempo y grilla mensual, carga manual o con IA, hitos
anuales y envío a Google Calendar. Datos y radar automático: services/agenda_editorial.py."""
from __future__ import annotations

import calendar
import datetime as dt
import html
import json
import logging
import os
from urllib.parse import quote, urlencode

import streamlit as st
import streamlit.components.v1 as components

from services import agenda_editorial as ae
from services import auth_manager as am

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")
DIAS = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
DIAS_LARGOS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
TODOS = "Todos"
PERIODOS = ("Esta semana", "Próximos 30 días", "Todo el año")
VISTAS = (":material/view_agenda: Línea de tiempo", ":material/calendar_view_month: Calendario mensual")
CORTOS = {"Eventos Relevantes del Año": "Relevantes del año", "Política Internacional": "Política internacional",
          "Política Nacional": "Política nacional", "Economía y Finanzas": "Economía y finanzas"}
SECCIONES = [(TODOS, "#004B93", ":material/apps:", "Todos")] + [
    (c, v[0], v[1], CORTOS[c]) for c, v in ae.CATEGORIAS.items()]
TOPE_LISTA = 60

# Clic en un evento del calendario: si su tarjeta está en el desglose, scroll suave y resaltado; si no (filtro o
# tope), le pasa el id al servidor por un campo oculto para que la muestre y después la enfoca. El código se instala
# en la página principal (no en el iframe del componente, que Streamlit reemplaza y deja sin efecto sus escuchas).
AG_JS = """(function(){
const D=document;
window.ambAgFoco=function(id){const el=D.querySelector('.st-key-ag_t_'+id);if(!el)return false;
 el.scrollIntoView({behavior:'smooth',block:'center'});el.classList.remove('amb-ag-foco');void el.offsetWidth;
 el.classList.add('amb-ag-foco');clearTimeout(el._agT);el._agT=setTimeout(function(){el.classList.remove('amb-ag-foco')},2800);
 return true};
window.ambAgIr=function(id){let n=0;clearInterval(window._agIr);
 window._agIr=setInterval(function(){if(window.ambAgFoco(id)||++n>40)clearInterval(window._agIr)},150)};
D.addEventListener('click',function(e){const a=e.target.closest&&e.target.closest('a[data-ev]');if(!a)return;
 e.preventDefault();e.stopPropagation();const id=a.getAttribute('data-ev');if(window.ambAgFoco(id))return;
 const inp=D.querySelector('.st-key-ag_foco_in input');if(!inp)return;
 const set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
 inp.focus();set.call(inp,id+'|'+Date.now());inp.dispatchEvent(new Event('input',{bubbles:true}));
 inp.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter',keyCode:13,which:13,bubbles:true}));
 inp.blur()},true);
})();"""
FOCO_JS = """<script>(function(){const P=window.parent,D=P.document;
if(!D.getElementById('amb-ag-js')){const s=D.createElement('script');s.id='amb-ag-js';s.textContent=__CODIGO__;D.head.appendChild(s)}
const foco=__FOCO__;if(foco&&P.ambAgIr)P.ambAgIr(foco);})();</script>"""


# ---------------------------------------------------------------- datos y ayudas

def _eventos() -> list[dict]:
    try:
        return ae.listar((ae.hoy() - dt.timedelta(days=62)).isoformat())
    except Exception:
        logging.exception("Agenda: no se pudieron leer los eventos")
        st.warning("No se pudo leer la agenda ahora. Probá de nuevo en un momento.")
        return []


def _f(iso: str) -> dt.date:
    return dt.date.fromisoformat(iso)


def _cuenta(ev: dict) -> str:
    hoy = ae.hoy()
    ini, fin = _f(ev["fecha_inicio"]), _f(ev.get("fecha_fin") or ev["fecha_inicio"])
    if ini <= hoy <= fin:
        return "Hoy" if ini == fin else "En curso"
    d = (ini - hoy).days
    if d == 1:
        return "Mañana"
    if 1 < d < 60:
        return f"En {d} días"
    if d >= 60:
        return f"En {round(d / 30)} meses"
    return "Ya pasó"


def _fecha_texto(ev: dict) -> str:
    ini = _f(ev["fecha_inicio"])
    t = f"{DIAS_LARGOS[ini.weekday()]} {ini.day} de {MESES[ini.month - 1]}"
    if ev.get("fecha_fin"):
        fin = _f(ev["fecha_fin"])
        t += f" al {fin.day} de {MESES[fin.month - 1]}" if fin.month != ini.month else f" al {fin.day}"
    if ev.get("hora_inicio"):
        t += f" · {ev['hora_inicio']} hs"
    return t


def _puede_editar(ev: dict, u: dict | None) -> bool:
    """Agenda Manager (y admins): cualquier evento. El resto: solo los que cargó cada uno."""
    if not u:
        return False
    if am.es_agenda_manager(u):
        return True
    quien = {str(u.get("nombre") or "").strip().lower(), str(u.get("email") or "").strip().lower()} - {""}
    return str(ev.get("creado_por") or "").strip().lower() in quien


def _autor(u: dict | None) -> str:
    return str((u or {}).get("nombre") or (u or {}).get("email") or "Equipo")


def _hora_txt(iso: str) -> str:
    try:
        m = dt.datetime.fromisoformat(iso).astimezone(ae.ART)
    except (TypeError, ValueError):
        return "—"
    hoy = ae.hoy()
    dia = "hoy" if m.date() == hoy else "ayer" if m.date() == hoy - dt.timedelta(days=1) else f"{m:%d/%m}"
    return f"{dia} {m:%H:%M} hs"


# ---------------------------------------------------------------- cabecera de estado

def _cabecera(u: dict | None) -> None:
    s = st.session_state
    try:
        hist = [h for h in ae.historial(12) if h.get("estado") in ("OK", "Respaldo")]
    except Exception:
        hist = []
    ultima = _hora_txt(hist[0]["ejecutado_en"]) if hist else "todavía no corrió"
    detalle = ""
    if hist:
        h = hist[0]
        detalle = (f" · {h.get('eventos_nuevos', 0)} nuevo" + ("" if h.get("eventos_nuevos", 0) == 1 else "s")) + (" · respaldo" if h.get("estado") == "Respaldo" else "")
    prox = ae.proximo_ciclo()
    prox_txt = f"{'hoy' if prox.date() == ae.hoy() else 'mañana'} {prox:%H:%M} hs"
    st.markdown(
        f'<div class="amb-ag-estado"><span><i class="ok"></i>Última actualización: <b>{html.escape(ultima)}</b>'
        f'{html.escape(detalle)}</span><span><i></i>Próxima: <b>{prox_txt}</b> (ART)</span></div>',
        unsafe_allow_html=True)
    c1, c2, c3, _ = st.columns([1.15, 1.3, 1.45, 2.1])
    if c1.button("Agregar evento", icon=":material/add:", type="primary", key="ag_b_alta", use_container_width=True):
        s["ag_panel"] = None if s.get("ag_panel") == "alta" else "alta"
    st.markdown('<span class="amb-carga-ia" hidden data-btn="Actualizar radar ahora" data-msgs="Paso 1/3 · Leyendo '
                'las secciones de ámbito.com…|Paso 2/3 · Buscando eventos y fechas con IA…|Paso 3/3 · Guardando sin '
                'duplicar…"></span>', unsafe_allow_html=True)
    if c2.button("Actualizar radar ahora", icon=":material/radar:", key="ag_b_radar", use_container_width=True):
        with st.status("Paso 1/3 · Leyendo las secciones de ámbito.com…", expanded=False) as estado:
            fuentes = ae._fuentes_radar()
            estado.update(label=f"Paso 2/3 · Buscando eventos y fechas en {fuentes.count(chr(10)) + 1 if fuentes else 0} "
                                "notas con IA…")
            r = ae.actualizar_agenda_automatica(forzar=True, fuente_texto=fuentes)
            estado.update(label="Paso 3/3 · Listo", state="complete" if r.get("estado") != "Error" else "error")
        if r.get("estado") == "Error":
            s["ag_msg"] = ("warning", "El radar no pudo completar la búsqueda ahora. Probá en unos minutos.")
        else:
            extra = " (con respaldo)" if r.get("estado") == "Respaldo" else ""
            s["ag_msg"] = ("success", f"Radar actualizado{extra}: {r.get('nuevos', 0)} eventos nuevos y "
                                      f"{r.get('actualizados', 0)} con cambios de fecha o sede.")
        st.rerun()  # vuelve a dibujar la cabecera y los contadores con el turno recién hecho
    if c3.button("Conectar Google Calendar", icon=":material/event_available:", key="ag_b_gcal",
                 use_container_width=True):
        s["ag_panel"] = None if s.get("ag_panel") == "gcal" else "gcal"
    if msg := s.pop("ag_msg", None):
        getattr(st, msg[0])(msg[1])


# ---------------------------------------------------------------- alta (individual, IA, hitos)

def _form_evento(prefijo: str, ev: dict | None = None, prioridad: bool = False) -> dict:
    ev = ev or {}
    c1, c2 = st.columns([2, 1.2])
    titulo = c1.text_input("Título", value=ev.get("titulo", ""), key=f"{prefijo}_tit", max_chars=160,
                           placeholder="Ej.: Reunión de directorio del BCRA")
    cats = list(ae.CATEGORIAS)
    categoria = c2.selectbox("Calendario", cats, key=f"{prefijo}_cat",
                             index=cats.index(ev["categoria"]) if ev.get("categoria") in cats else 0)
    c1, c2, c3, c4 = st.columns([1, 1, 1, 1])
    ini = c1.date_input("Fecha de inicio", value=_f(ev["fecha_inicio"]) if ev.get("fecha_inicio") else ae.hoy(),
                        key=f"{prefijo}_ini", format="DD/MM/YYYY")
    fin = c2.date_input("Fecha de fin (opcional)", value=_f(ev["fecha_fin"]) if ev.get("fecha_fin") else None,
                        key=f"{prefijo}_fin", format="DD/MM/YYYY")
    todo_dia = c3.checkbox("Todo el día", value=not ev.get("hora_inicio"), key=f"{prefijo}_td")
    hora = None
    if not todo_dia:
        hora = c4.time_input("Hora", value=dt.time.fromisoformat(ev["hora_inicio"]) if ev.get("hora_inicio")
                             else dt.time(10, 0), key=f"{prefijo}_hora", step=900)
    c1, c2 = st.columns([1.4, 1])
    lugar = c1.text_input("Lugar o sede", value=ev.get("lugar", ""), key=f"{prefijo}_lug", max_chars=200)
    rel = c2.segmented_control("Relevancia", ae.RELEVANCIAS, key=f"{prefijo}_rel",
                               default=ev.get("relevancia") if ev.get("relevancia") in ae.RELEVANCIAS else "Alta")
    desc = st.text_area("Descripción breve", value=ev.get("descripcion", ""), key=f"{prefijo}_desc", height=80,
                        max_chars=1200, placeholder="Por qué importa, en una o dos oraciones.")
    c1, c2 = st.columns([1.4, 1])
    anual = c1.checkbox("Es evento anual fijo", value=bool(ev.get("es_anual_fijo")), key=f"{prefijo}_anual")
    datos = {"titulo": titulo, "categoria": categoria, "fecha_inicio": ini, "fecha_fin": fin or "",
             "hora_inicio": hora or "", "lugar": lugar, "descripcion": desc, "relevancia": rel or "Alta",
             "es_anual_fijo": anual}
    if prioridad:
        datos["orden_prioridad"] = c2.number_input(
            "Prioridad en el día", 1, 999, int(ev.get("orden_prioridad") or ae.ORDEN_DEFECTO), step=10,
            key=f"{prefijo}_prio", help="Ordena los eventos de un mismo día: el número más bajo va primero.")
    return datos


def _alta_individual(u: dict | None) -> None:
    s = st.session_state
    datos = _form_evento("ag_n")
    parecidos = []
    if datos["titulo"].strip():
        try:
            parecidos = ae.similares(datos["titulo"], ae._fecha(datos["fecha_inicio"]))
        except Exception:
            parecidos = []
    confirmar = True
    if parecidos:
        st.warning("Ya hay un evento parecido ese día: " + " · ".join(f"«{p['titulo']}»" for p in parecidos[:3]))
        confirmar = st.checkbox("Es otro evento: guardarlo igual", key="ag_n_igual")
    if st.button("Guardar evento", icon=":material/save:", type="primary", key="ag_n_guardar", disabled=not confirmar):
        try:
            _, nuevo = ae.guardar({**datos, "fuente": "Manual"}, _autor(u))
        except ae.ErrorAgenda as e:
            st.error(str(e))
            return
        except Exception:
            logging.exception("Agenda: no se pudo guardar")
            st.error("No se pudo guardar ahora. Probá de nuevo en un momento.")
            return
        for k in [k for k in s if str(k).startswith("ag_n_")]:
            del s[k]
        s["ag_msg"] = ("success", "Evento agregado a la agenda." if nuevo else
                       "Ese evento ya estaba (mismo título y día): completé los datos que faltaban.")
        s["ag_panel"] = None
        st.rerun()


def _alta_ia(u: dict | None) -> None:
    s = st.session_state
    st.caption("Pegá una gacetilla, una invitación, un hilo o una lista de fechas. La IA arma la tabla y la revisás "
               "antes de guardar. Solo toma eventos futuros con día concreto.")
    texto = st.text_area("Texto con fechas", key="ag_ia_txt", height=150, label_visibility="collapsed",
                         placeholder="Ej.: El BCRA licita el 15 de enero; el INDEC publica el IPC el 13/1 a las 16 hs…")
    if st.button("Procesar con IA", icon=":material/auto_awesome:", key="ag_ia_go", disabled=not texto.strip()):
        with st.spinner("Buscando eventos y fechas…"):
            eventos, motor, local = ae.extraer_eventos(texto)
        s["ag_ia_tabla"] = [{**e, "fecha_inicio": _f(e["fecha_inicio"]),
                             "fecha_fin": _f(e["fecha_fin"]) if e.get("fecha_fin") else None} for e in eventos]
        s["ag_ia_local"] = local
        s["ag_ia_ver"] = s.get("ag_ia_ver", 0) + 1
    filas = s.get("ag_ia_tabla")
    if filas is None:
        return
    if not filas:
        st.info("No encontré eventos futuros con fecha concreta en ese texto.")
        return
    if s.get("ag_ia_local"):
        st.caption(":material/offline_bolt: Modo respaldo: la IA no respondió y las fechas se leyeron con reglas "
                   "locales. Revisá títulos y calendarios.")
    cols = ["titulo", "categoria", "fecha_inicio", "hora_inicio", "fecha_fin", "lugar", "relevancia", "descripcion"]
    editada = st.data_editor(
        [{c: f.get(c) for c in cols} for f in filas], key=f"ag_ia_ed_{s.get('ag_ia_ver', 0)}", num_rows="dynamic",
        use_container_width=True, hide_index=True,
        column_config={
            "titulo": st.column_config.TextColumn("Título", required=True, width="large"),
            "categoria": st.column_config.SelectboxColumn("Calendario", options=list(ae.CATEGORIAS), required=True),
            "fecha_inicio": st.column_config.DateColumn("Inicio", format="DD/MM/YYYY", required=True),
            "hora_inicio": st.column_config.TextColumn("Hora", help="HH:MM o vacío"),
            "fecha_fin": st.column_config.DateColumn("Fin", format="DD/MM/YYYY"),
            "lugar": st.column_config.TextColumn("Lugar"),
            "relevancia": st.column_config.SelectboxColumn("Relevancia", options=list(ae.RELEVANCIAS)),
            "descripcion": st.column_config.TextColumn("Descripción", width="large"),
        })
    if st.button(f"Guardar {len(editada)} eventos", icon=":material/save:", type="primary", key="ag_ia_guardar",
                 disabled=not len(editada)):
        nuevos = repetidos = 0
        errores = []
        for fila in editada:
            try:
                _, es_nuevo = ae.guardar({**fila, "fuente": "Carga IA"}, _autor(u))
                nuevos += es_nuevo
                repetidos += not es_nuevo
            except ae.ErrorAgenda as e:
                errores.append(f"«{fila.get('titulo') or 'sin título'}»: {e}")
            except Exception:
                logging.exception("Agenda: carga IA")
                errores.append(f"«{fila.get('titulo') or 'sin título'}»: no se pudo guardar")
        for k in ("ag_ia_tabla", "ag_ia_txt", "ag_ia_local"):
            s.pop(k, None)
        txt = f"Guardé {nuevos} eventos nuevos" + (f"; {repetidos} ya estaban" if repetidos else "") + "."
        s["ag_msg"] = ("warning" if errores else "success", txt + (" No entraron: " + "; ".join(errores) if errores else ""))
        s["ag_panel"] = None
        st.rerun()


def _hitos(u: dict | None) -> None:
    st.caption(f"Carga o completa el calendario base: los {len(ae.HITOS_BASE)} grandes eventos fijos del año (UIA, "
               f"Feria del Libro, IDEA, Expoagro, Argentina Week, AmCham…) y {len(ae.SEMILLA)} citas de diciembre y "
               "2027 en los cuatro calendarios (Fed, INDEC, BCRA, Tesoro, vencimientos, Congreso, elecciones, Davos, "
               "FMI, ONU, G20, Mercosur). No duplica ni pisa lo que ya está. Las fechas que no fija la ley son "
               "estimadas y quedan marcadas «Radar / Seguimiento» para confirmar.\n")
    if st.button("Cargar calendario base (hitos anuales y citas de 2027)",
                 icon=":material/event_repeat:", key="ag_hitos"):
        try:
            nuevos, existentes = ae.sembrar_eventos_agenda_completos(_autor(u))
        except Exception:
            logging.exception("Agenda: hitos base")
            st.error("No se pudieron cargar los hitos ahora.")
            return
        st.session_state["ag_msg"] = ("success", f"Calendario base: {nuevos} cargados, {existentes} ya estaban.")
        st.session_state["ag_panel"] = None
        st.rerun()


def _panel_alta(u: dict | None) -> None:
    with st.container(border=True, key="ag_panel_alta"):
        st.markdown("**Agregar a la agenda**")
        t1, t2, t3 = st.tabs([":material/edit_calendar: Alta individual", ":material/auto_awesome: Carga rápida con IA",
                              ":material/event_repeat: Hitos anuales base"])
        with t1:
            _alta_individual(u)
        with t2:
            _alta_ia(u)
        with t3:
            _hitos(u)


# ---------------------------------------------------------------- Google Calendar

def _base_url() -> str:
    """Dirección pública del servidor: PUBLIC_BASE_URL, o RENDER_EXTERNAL_URL (la inyecta Render con el dominio exacto
    del servicio); si no hay ninguna (compu local), el host con el que entró el usuario."""
    fija = (os.getenv("PUBLIC_BASE_URL", "") or os.getenv("RENDER_EXTERNAL_URL", "")).strip().rstrip("/")
    if fija:
        return fija
    try:
        h = st.context.headers
        host = h.get("x-forwarded-host") or h.get("host") or ""
        proto = h.get("x-forwarded-proto") or ("http" if host.startswith(("localhost", "127.")) else "https")
        return f"{proto}://{host}" if host else ""
    except Exception:
        return ""


def link_suscripcion(ics_url: str) -> str:
    """Suscripción en un clic: Google Calendar abre «¿Agregar este calendario?» con la dirección ya cargada. Pasa por
    el ingreso de Google (passive) para no perder el pedido si no hay sesión abierta."""
    webcal = "webcal://" + ics_url.split("://", 1)[-1]  # Google reconoce el feed como suscripción con webcal://
    destino = "https://calendar.google.com/calendar/render?cid=" + quote(webcal, safe="")
    return "https://accounts.google.com/ServiceLogin?" + urlencode(
        {"service": "cl", "passive": "1209600", "continue": destino, "followup": destino})


def _panel_gcal() -> None:
    with st.container(border=True, key="ag_panel_gcal"):
        st.markdown("**Conectar Google Calendar**")
        nombres = list(ae.SLUGS.values())
        elegido = st.selectbox("Qué calendario querés sumar", nombres, key="ag_gcal_cal")
        slug = next(k for k, v in ae.SLUGS.items() if v == elegido)
        base = _base_url()
        url = f"{base}/ambito/agenda/{slug}.ics?k={ae.token_ics(slug)}" if base else ""
        if url:
            st.link_button("Suscribir en Google Calendar (1 clic)", link_suscripcion(url), type="primary",
                           icon=":material/event_available:", use_container_width=True)
            st.caption("Se abre Google Calendar con el calendario listo: tocá «Agregar». Queda sincronizado solo "
                       "(Google lo vuelve a leer cada algunas horas). La dirección es privada del equipo: no la publiques.")
            if base.startswith("http://"):
                st.caption("Desde la compu local Google no puede leer la dirección: el botón funciona en la web publicada.")
        else:
            st.caption("No se pudo armar la dirección de suscripción desde acá: usá la descarga del .ics.")
        with st.expander("Otras opciones: dirección para copiar o archivo .ics (Apple Calendar, Outlook)"):
            if url:
                st.markdown("**Dirección de suscripción**")
                st.code(url, language=None)
                st.markdown(
                    '<ol class="amb-ag-pasos"><li>En Google Calendar, a la izquierda: <b>Otros calendarios</b> → '
                    '<b>+</b> → <b>Desde URL</b>.</li><li>Pegá la dirección y tocá <b>Agregar calendario</b>.</li>'
                    '<li>En Apple Calendar: <b>Archivo</b> → <b>Nueva suscripción</b>; en Outlook: <b>Agregar '
                    'calendario</b> → <b>Suscribirse desde la web</b>.</li></ol>', unsafe_allow_html=True)
            try:
                contenido = ae.ics(elegido)
            except Exception:
                logging.exception("Agenda: ics")
                contenido = ""
            st.download_button("Descargar .ics", contenido or "", file_name=f"ambito_agenda_{slug}.ics",
                               mime="text/calendar", icon=":material/download:", key="ag_gcal_dl",
                               disabled=not contenido)
            st.caption("El archivo es una copia de hoy: no se actualiza solo. Para que se actualice, usá la suscripción.")


# ---------------------------------------------------------------- filtros

def _filtros(eventos: list[dict]) -> tuple[str, str, str]:
    hoy = ae.hoy().isoformat()
    proximos = [e for e in eventos if (e.get("fecha_fin") or e["fecha_inicio"]) >= hoy]
    cuenta = {c: sum(e["categoria"] == c for e in proximos) for c in ae.CATEGORIAS}
    s = st.session_state
    cal = s.get("ag_cal", TODOS)

    def _elegir(c):
        s["ag_cal"] = c

    colores = "".join(f".st-key-ag_sec_{i}{{--c:{color}}}" for i, (_, color, _, _) in enumerate(SECCIONES))
    st.markdown(f"<style>{colores}</style>", unsafe_allow_html=True)
    with st.container(key="ag_secciones"):
        cols = st.columns(len(SECCIONES))
        for i, (c, _, icono, nombre) in enumerate(SECCIONES):
            n = len(proximos) if c == TODOS else cuenta[c]
            cols[i].button(f"{nombre}  \n**{n}**", icon=icono, key=f"ag_sec_{i}", on_click=_elegir, args=(c,),
                           type="primary" if c == cal else "secondary", use_container_width=True,
                           help=f"{n} próximo" + ("" if n == 1 else "s") + (f" · {ae.CATEGORIAS[c][2]}" if c != TODOS else ""))
    c1, c2 = st.columns([1.6, 1.4])
    buscar = c1.text_input("Buscar", key="ag_f_txt", placeholder="Buscar por palabra (BCRA, Senado, Fed…)",
                           label_visibility="collapsed")
    periodo = c2.segmented_control("Período", PERIODOS, key="ag_f_per", default="Todo el año",
                                   label_visibility="collapsed") or "Todo el año"
    return cal, buscar.strip(), periodo


def _filtrar(eventos: list[dict], cal: str, buscar: str, periodo: str | None) -> list[dict]:
    hoy = ae.hoy()
    hasta = {"Esta semana": hoy + dt.timedelta(days=6 - hoy.weekday()),
             "Próximos 30 días": hoy + dt.timedelta(days=30)}.get(periodo or "")
    if periodo == "Todo el año":
        hasta = dt.date(hoy.year, 12, 31) if hoy.month < 12 else dt.date(hoy.year + 1, 12, 31)
    q = ae._norm(buscar)
    out = []
    for e in eventos:
        if cal != TODOS and e["categoria"] != cal:
            continue
        if q and q not in ae._norm(" ".join((e["titulo"], e.get("lugar") or "", e.get("descripcion") or ""))):
            continue
        if periodo:
            if (e.get("fecha_fin") or e["fecha_inicio"]) < hoy.isoformat():
                continue
            if hasta and e["fecha_inicio"] > hasta.isoformat():
                continue
        out.append(e)
    return out


# ---------------------------------------------------------------- tarjetas

def _badge(cat: str) -> str:
    color = ae.CATEGORIAS[cat][0]
    return f'<span class="amb-ag-badge" style="--c:{color}"><i></i>{html.escape(CORTOS[cat])}</span>'


def _tarjeta(ev: dict, u: dict | None, prefijo: str) -> None:
    color = ae.CATEGORIAS[ev["categoria"]][0]
    ini = _f(ev["fecha_inicio"])
    cuenta = _cuenta(ev)
    rel = ev.get("relevancia") or "Media"
    clase_rel = {"Alta": "alta", "Media": "media"}.get(rel, "radar")
    manager = am.es_agenda_manager(u)
    with st.container(border=True, key=f"{prefijo}_{ev['id']}"):
        c_fecha, c_txt, c_acc = st.columns([0.9, 5.0, 2.3] if manager else [0.9, 5.2, 1.9],
                                           vertical_alignment="center")
        c_fecha.markdown(
            f'<div class="amb-ag-dia" style="--c:{color}"><b>{ini.day}</b><span>{MESES[ini.month - 1][:3]}</span>'
            f'<em class="{"hoy" if cuenta in ("Hoy", "En curso", "Mañana") else ""}">{html.escape(cuenta)}</em></div>',
            unsafe_allow_html=True)
        lugar = f' · <span class="amb-ag-lugar">{html.escape(ev["lugar"])}</span>' if ev.get("lugar") else ""
        desc = f'<p class="amb-ag-desc">{html.escape(ev["descripcion"])}</p>' if ev.get("descripcion") else ""
        c_txt.markdown(
            f'<div class="amb-ag-card" id="evento-{ev["id"]}">{_badge(ev["categoria"])}<span class="amb-ag-rel {clase_rel}">'
            f'{html.escape(rel)}</span>{"<span class=amb-ag-fijo>Anual</span>" if ev.get("es_anual_fijo") else ""}'
            f'<h4>{html.escape(ev["titulo"])}</h4><div class="amb-ag-meta">{html.escape(_fecha_texto(ev))}{lugar}</div>'
            f'{desc}</div>', unsafe_allow_html=True)
        with c_acc:
            st.link_button("Agregar a Google Calendar", ae.link_google(ev), icon=":material/calendar_add_on:",
                           use_container_width=True)
            if not _puede_editar(ev, u):
                return
            if manager:
                e1, e2 = st.columns(2)
                if e1.button("Editar", icon=":material/edit:", key=f"{prefijo}_ed_{ev['id']}", use_container_width=True):
                    _dialogo_editar(ev, u)
                with e2.popover("Mover fecha", icon=":material/event_repeat:", use_container_width=True):
                    _mover_fecha(ev, prefijo)
                o1, o2, o3 = st.columns(3)
                o1.button("Subir", icon=":material/arrow_upward:", key=f"{prefijo}_up_{ev['id']}",
                          on_click=_reordenar, args=(ev, -1), use_container_width=True,
                          help="Sube el evento entre los de ese día")
                o2.button("Bajar", icon=":material/arrow_downward:", key=f"{prefijo}_dn_{ev['id']}",
                          on_click=_reordenar, args=(ev, 1), use_container_width=True,
                          help="Baja el evento entre los de ese día")
                papelera = o3
            else:
                e1, papelera = st.columns(2)
                if e1.button("Editar", icon=":material/edit:", key=f"{prefijo}_ed_{ev['id']}", use_container_width=True):
                    _dialogo_editar(ev, u)
            with papelera.popover("", icon=":material/delete_outline:", help="Eliminar", use_container_width=True):
                st.caption(f"¿Eliminar «{ev['titulo']}» de la agenda? No se puede deshacer.")
                if st.button("Sí, eliminar", type="primary", key=f"{prefijo}_del_{ev['id']}"):
                    try:
                        ae.eliminar(ev["id"])
                        st.session_state["ag_msg"] = ("success", f"Eliminaste «{ev['titulo']}».")
                    except Exception:
                        logging.exception("Agenda: eliminar")
                        st.session_state["ag_msg"] = ("warning", "No se pudo eliminar ahora.")
                    st.rerun()


def _reordenar(ev: dict, paso: int) -> None:
    try:
        if not ae.mover_orden(ev["id"], paso):
            st.session_state["ag_msg"] = ("info", f"«{ev['titulo']}» ya es el {'primero' if paso < 0 else 'último'} "
                                                  "de ese día.")
        st.session_state["ag_foco"] = ev["id"]
    except Exception:
        logging.exception("Agenda: reordenar")
        st.session_state["ag_msg"] = ("warning", "No se pudo cambiar el orden ahora.")


def _mover_fecha(ev: dict, prefijo: str) -> None:
    ini = _f(ev["fecha_inicio"])
    st.caption(f"Ahora: {_fecha_texto(ev)}")
    c1, c2, c3 = st.columns(3)
    salto = None
    if c1.button("−1 día", key=f"{prefijo}_m1_{ev['id']}", use_container_width=True):
        salto = ini - dt.timedelta(days=1)
    if c2.button("+1 día", key=f"{prefijo}_p1_{ev['id']}", use_container_width=True):
        salto = ini + dt.timedelta(days=1)
    if c3.button("+7 días", key=f"{prefijo}_p7_{ev['id']}", use_container_width=True):
        salto = ini + dt.timedelta(days=7)
    nueva = st.date_input("Nueva fecha", value=ini, key=f"{prefijo}_nf_{ev['id']}", format="DD/MM/YYYY")
    if st.button("Mover a esa fecha", icon=":material/event_repeat:", type="primary", key=f"{prefijo}_mv_{ev['id']}",
                 use_container_width=True, disabled=nueva == ini):
        salto = nueva
    if salto:
        try:
            ae.mover_fecha(ev["id"], salto)
            st.session_state["ag_msg"] = ("success", f"Moviste «{ev['titulo']}» al {salto.day} de "
                                                     f"{MESES[salto.month - 1]} de {salto.year}.")
            st.session_state["ag_foco"] = ev["id"]
            st.session_state["ag_mes"] = (salto.year, salto.month)
        except ae.ErrorAgenda as e:
            st.session_state["ag_msg"] = ("warning", str(e))
        except Exception:
            logging.exception("Agenda: mover fecha")
            st.session_state["ag_msg"] = ("warning", "No se pudo mover la fecha ahora.")
        st.rerun()


@st.dialog("Editar evento", width="large")
def _dialogo_editar(ev: dict, u: dict | None) -> None:
    prefijo = f"ag_ed{ev['id']}"
    datos = _form_evento(prefijo, ev, prioridad=am.es_agenda_manager(u))
    if st.button("Guardar cambios", icon=":material/save:", type="primary", key=f"{prefijo}_ok"):
        try:
            ae.guardar({**datos, "fuente": ev.get("fuente") or "Manual"}, ev.get("creado_por", ""), ev["id"])
            st.session_state["ag_msg"] = ("success", "Guardaste los cambios.")
            st.session_state["ag_foco"] = ev["id"]
            st.rerun()
        except ae.ErrorAgenda as e:
            st.error(str(e))
        except Exception:
            logging.exception("Agenda: editar")
            st.error("No se pudo guardar ahora.")


def _linea_de_tiempo(eventos: list[dict], u: dict | None, foco: dict | None = None) -> None:
    visibles = eventos[:TOPE_LISTA]
    if foco and all(e["id"] != foco["id"] for e in visibles):  # lo pidieron desde el calendario: que aparezca
        visibles = sorted(visibles + [foco], key=ae._clave_orden)
    eventos_total = len(eventos)
    eventos = visibles
    if not eventos:
        st.markdown('<div class="amb-ag-vacio">No hay eventos con estos filtros. Probá con «Todo el año», otro '
                    'calendario o tocá «Actualizar radar ahora».</div>', unsafe_allow_html=True)
        return
    mes_actual = None
    for ev in eventos:
        ini = _f(ev["fecha_inicio"])
        if (ini.year, ini.month) != mes_actual:
            mes_actual = (ini.year, ini.month)
            st.markdown(f'<div class="amb-ag-mes">{MESES[ini.month - 1].capitalize()} {ini.year}</div>',
                        unsafe_allow_html=True)
        _tarjeta(ev, u, "ag_t")
    if eventos_total > TOPE_LISTA:
        st.caption(f"Se muestran los primeros {TOPE_LISTA} de {eventos_total}: usá los filtros para acotar.")


# ---------------------------------------------------------------- grilla mensual

# Fondos sólidos de las pastillas del calendario (más oscuros que el color de marca para que el blanco se lea bien)
FONDO_PASTILLA = {"Eventos Relevantes del Año": "#0284C7", "Política Internacional": "#7C3AED",
                  "Política Nacional": "#1D4ED8", "Economía y Finanzas": "#047857"}


def _pastilla(e: dict) -> str:
    hora = e.get("hora_inicio") or ""
    texto = f"{hora} · {e['titulo']}" if hora else e["titulo"]
    tip = " · ".join(t for t in (e["titulo"], _fecha_texto(e), e.get("lugar") or "", CORTOS[e["categoria"]]) if t)
    return (f'<a class="amb-ag-pill" href="#evento-{e["id"]}" data-ev="{e["id"]}" '
            f'style="--c:{FONDO_PASTILLA.get(e["categoria"], "#0284C7")}" title="{html.escape(tip)} — tocá para ver la '
            f'ficha">{html.escape(texto)}</a>')


def _grilla(eventos: list[dict], u: dict | None) -> None:
    s = st.session_state
    hoy = ae.hoy()
    anio, mes = s.get("ag_mes", (hoy.year, hoy.month))
    c1, c2, c3, c4 = st.columns([1, 2.4, 1, 1], vertical_alignment="center")
    if c1.button("Mes anterior", icon=":material/chevron_left:", key="ag_m_ant", use_container_width=True):
        anio, mes = (anio - 1, 12) if mes == 1 else (anio, mes - 1)
        s["ag_mes"], s["ag_dia"] = (anio, mes), None
    if c4.button("Mes siguiente", icon=":material/chevron_right:", key="ag_m_sig", use_container_width=True):
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
        s["ag_mes"], s["ag_dia"] = (anio, mes), None
    if c3.button("Mes actual", key="ag_m_hoy", use_container_width=True):
        anio, mes = hoy.year, hoy.month
        s["ag_mes"], s["ag_dia"] = (anio, mes), None
    c2.markdown(f'<div class="amb-ag-titmes">{MESES[mes - 1].capitalize()} {anio}</div>', unsafe_allow_html=True)

    primero, ultimo = dt.date(anio, mes, 1), dt.date(anio, mes, calendar.monthrange(anio, mes)[1])
    por_dia: dict[str, list[dict]] = {}
    for ev in eventos:
        ini, fin = _f(ev["fecha_inicio"]), _f(ev.get("fecha_fin") or ev["fecha_inicio"])
        d = max(ini, primero)
        while d <= min(fin, ultimo):
            por_dia.setdefault(d.isoformat(), []).append(ev)
            d += dt.timedelta(days=1)
    celdas = "".join(f"<th>{d}</th>" for d in DIAS)
    filas = []
    for semana in calendar.Calendar(firstweekday=0).monthdatescalendar(anio, mes):
        tds = []
        for d in semana:
            evs = por_dia.get(d.isoformat(), []) if d.month == mes else []
            clase = " ".join(c for c in ("fuera" if d.month != mes else "", "hoy" if d == hoy else "",
                                         "sel" if s.get("ag_dia") == d.isoformat() else "") if c)
            pills = "".join(_pastilla(e) for e in evs[:3])
            mas = (f'<a class="amb-ag-mas" href="#evento-{evs[3]["id"]}" data-ev="{evs[3]["id"]}">+{len(evs) - 3} '
                   f'más</a>' if len(evs) > 3 else "")
            tds.append(f'<td class="{clase}"><b>{d.day}</b>{pills}{mas}</td>')
        filas.append("<tr>" + "".join(tds) + "</tr>")
    leyenda = "".join(f'<span><i style="background:{c[0]}"></i>{html.escape(CORTOS[n])}</span>'
                      for n, c in ae.CATEGORIAS.items())
    st.markdown(f'<div class="amb-ag-grilla-w"><table class="amb-ag-grilla"><thead><tr>{celdas}</tr></thead>'
                f'<tbody>{"".join(filas)}</tbody></table></div><div class="amb-ag-leyenda">{leyenda}</div>',
                unsafe_allow_html=True)

    if not por_dia:
        st.caption("No hay eventos este mes con los filtros elegidos.")
    else:
        st.caption("Tocá un evento del calendario para ir a su ficha en el desglose de abajo.")


# ---------------------------------------------------------------- página

def mostrar(u: dict | None) -> None:
    s = st.session_state
    _cabecera(u)
    if s.get("ag_panel") == "alta":
        _panel_alta(u)
    elif s.get("ag_panel") == "gcal":
        _panel_gcal()
    # pedido de foco desde el calendario (evento oculto por filtros o por el tope de la lista)
    pedido = str(s.get("ag_foco_in") or "").split("|")[0]
    if pedido.isdigit():
        s["ag_foco"] = int(pedido)
    s["ag_foco_in"] = ""
    st.text_input("foco", key="ag_foco_in", label_visibility="collapsed")
    eventos = _eventos()
    cal, buscar, periodo = _filtros(eventos)
    st.markdown('<div class="amb-ag-seccion">Calendario del mes</div>', unsafe_allow_html=True)
    _grilla(_filtrar(eventos, cal, buscar, None), u)
    foco_id = s.pop("ag_foco", None)
    foco = next((e for e in eventos if e["id"] == foco_id), None)
    st.markdown('<div class="amb-ag-seccion amb-ag-sep">Próximos eventos</div>', unsafe_allow_html=True)
    _linea_de_tiempo(_filtrar(eventos, cal, buscar, periodo), u, foco)
    components.html(FOCO_JS.replace("__CODIGO__", json.dumps(AG_JS)).replace("__FOCO__", json.dumps(foco_id)),
                    height=0)
