"""Recorte rápido: parámetros editoriales del corte, reglas fijas por sección y aprendizaje audiovisual.

- Parámetros de cada corte (duración objetivo, indicaciones, enfoque y limpieza): `parametros()`.
- Reglas fijas por sección, editables desde la pantalla: plantillas_config «recorte_reglas» en Neon (sin Neon,
  resultados/recorte_reglas.json). Las activas entran siempre en el pedido a la IA (`instrucciones()`).
- Registro liviano de cada corte (`registrar_propuesta()` al proponer, `registrar_export()` al bajar el XML/SRT o
  exportar): tabla `recorte_cortes` (CREATE TABLE IF NOT EXISTS; sin Neon, SQLite en resultados/). Guarda solo
  parámetros, reglas, indicaciones y los tiempos de los bloques propuestos y finales; nunca audio ni video.
- `vista_admin()`: «Aprendizaje Audiovisual / Recorte rápido» en Panel Admin → Aprendizaje.

Funciona también en el editor local (.zip): sin services/ ni base, todo queda en archivos locales.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import re
import sqlite3
import threading
import unicodedata
import uuid
from collections import Counter
from pathlib import Path

import streamlit as st

from herramientas.editor_secciones import editor as ed

log = logging.getLogger(__name__)
RESULTADOS = Path(__file__).resolve().parents[1] / "resultados"
ARCHIVO_REGLAS = RESULTADOS / "recorte_reglas.json"
ARCHIVO_SQLITE = RESULTADOS / "recorte_cortes.sqlite3"
CLAVE_REGLAS = "recorte_reglas"
MAX_REGLAS = 30
_candado = threading.Lock()

# Punto de partida para cualquier sección (se editan desde la pantalla)
REGLAS_BASE = [
    "Arrancar con la frase más potente: el gancho tiene que estar en los primeros 3 segundos.",
    "Ideas completas: no cortar a mitad de frase ni de palabra.",
    "Sacar saludos, presentaciones y agradecimientos protocolares.",
    "Sin muletillas, repeticiones ni arranques en falso.",
    "Priorizar datos, cifras y definiciones concretas.",
    "No sacar de contexto una opinión: si responde a una pregunta clave, que se entienda a qué responde.",
    "Respetar el orden lógico del argumento aunque se salte en el tiempo.",
    "Cerrar con una frase con peso: una conclusión o una mirada a futuro.",
]

ENFOQUES = {
    "informativo": ("Resumen informativo",
                    "Priorizá el hilo informativo completo: datos, definiciones y contexto, en un orden lógico."),
    "viral": ("Destacados / Viral",
              "Priorizá frases contundentes, opiniones fuertes y momentos citables; bloques cortos y ritmo alto."),
    "limpia": ("Entrevista limpia (sin rellenos)",
               "Mantené el orden original y casi todo el contenido: solo sacá rellenos, repeticiones, muletillas y "
               "arranques en falso."),
}
OPCIONES = {
    "silencios": ("Recortar silencios largos", True,
                  "Evitá tramos con silencios o pausas largas: que cada bloque empiece y termine en voz."),
    "gancho": ("Priorizar gancho en los primeros 3 segundos", True,
               "El primer bloque tiene que arrancar con una frase fuerte que enganche en los primeros 3 segundos."),
    "preguntas": ("Mantener preguntas del entrevistador", False,
                  "Mantené las preguntas del entrevistador cuando hagan falta para entender la respuesta."),
}
SIN_PREGUNTAS = "Sacá las preguntas del entrevistador: que las respuestas se entiendan solas."
DURACIONES = {"auto": "Auto", "60": "1 min (Reel / Vertical)", "180": "3 min", "300": "5 min", "600": "10 min",
              "otra": "Personalizado"}


def _mmss(t: float) -> str:
    t = max(0, int(round(t)))
    return f"{t // 60}:{t % 60:02d}"


def _autor() -> str:
    u = st.session_state.get("usuario") or {}
    return str(u.get("email") or u.get("nombre") or "")


# ---------------------------------------------------------------- reglas por sección

def _pc():
    try:
        from services import plantillas_config

        return plantillas_config
    except Exception:  # editor local (.zip): sin services/
        return None


def _leer_todas() -> dict:
    pc = _pc()
    if pc is not None:
        try:
            return ((pc.leer(CLAVE_REGLAS) or {}).get("config") or {}).get("secciones") or {}
        except Exception:
            log.warning("recorte: no se pudieron leer las reglas", exc_info=True)
            return {}
    with _candado:
        try:
            return json.loads(ARCHIVO_REGLAS.read_text(encoding="utf-8")).get("secciones") or {}
        except (OSError, ValueError):
            return {}


def reglas(seccion: str) -> list[dict]:
    """[{"texto", "activa"}] de la sección; si nunca se guardaron, las reglas base (todas activas)."""
    guardadas = _leer_todas().get(seccion)
    if guardadas is None:
        return [{"texto": t, "activa": True} for t in REGLAS_BASE]
    return [{"texto": str(r.get("texto", "")).strip(), "activa": bool(r.get("activa", True))}
            for r in guardadas if str(r.get("texto", "")).strip()]


def reglas_activas(seccion: str) -> list[str]:
    return [r["texto"] for r in reglas(seccion) if r["activa"]]


def guardar_reglas(seccion: str, lista: list[dict]) -> None:
    limpias = [{"texto": str(r.get("texto") or "").strip()[:300], "activa": bool(r.get("activa", True))}
               for r in lista if str(r.get("texto") or "").strip()][:MAX_REGLAS]
    todas = _leer_todas()
    todas[seccion] = limpias
    pc = _pc()
    if pc is not None:
        pc.guardar(CLAVE_REGLAS, {"secciones": todas}, _autor())
        return
    with _candado:
        RESULTADOS.mkdir(exist_ok=True)
        tmp = ARCHIVO_REGLAS.with_suffix(".tmp")
        tmp.write_text(json.dumps({"secciones": todas}, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(ARCHIVO_REGLAS)


def sumar_regla(seccion: str, texto: str) -> None:
    lista = reglas(seccion)
    if texto.strip().lower() not in {r["texto"].lower() for r in lista}:
        guardar_reglas(seccion, lista + [{"texto": texto.strip(), "activa": True}])


# ---------------------------------------------------------------- parámetros del corte

def parametros(prefijo: str, seccion: str, nombre_seccion: str, objetivo_auto: float,
               duracion_material: float | None = None) -> dict:
    """Bloque compacto de parámetros + reglas activas de la sección. Devuelve lo elegido para el corte."""
    tope = (duracion_material or 0) * 0.95
    with st.container(border=True, key=f"{prefijo}_params"):
        st.html('<p class="amb-rr-sub"><b>Parámetros editoriales del corte</b> · la propuesta y el corte automático '
                'los respetan</p>')
        c1, c2, c3 = st.columns([1.25, 0.8, 1.35], vertical_alignment="bottom", gap="small")
        dur = c1.selectbox("Duración objetivo", list(DURACIONES), key=f"{prefijo}_dur",
                           format_func=lambda k: f"Auto ({_mmss(objetivo_auto)})" if k == "auto" else DURACIONES[k])
        if dur == "otra":
            minutos = c2.number_input("Minutos", min_value=0.25, max_value=120.0, value=2.0, step=0.25,
                                      key=f"{prefijo}_dur_min", format="%.2f")
            objetivo = float(minutos) * 60
        else:
            objetivo = objetivo_auto if dur == "auto" else float(dur)
            c2.html(f'<p class="amb-rr-sub">≈ <b>{_mmss(objetivo)}</b></p>')
        enfoque = c3.selectbox("Enfoque / ritmo", list(ENFOQUES), format_func=lambda k: ENFOQUES[k][0],
                               key=f"{prefijo}_enfoque")
        recortado = bool(tope and objetivo > tope)
        if recortado:
            objetivo = tope
        indicaciones = st.text_area(
            "Indicaciones a tener en cuenta", key=f"{prefijo}_indicaciones", height=68,
            placeholder="Ej.: priorizar definiciones de economía, sacar los saludos iniciales, dejar el cierre completo…")
        o = st.columns(3, gap="small")
        opciones = {k: o[i].checkbox(t, value=defecto, key=f"{prefijo}_op_{k}")
                    for i, (k, (t, defecto, _)) in enumerate(OPCIONES.items())}
        if recortado:
            st.caption(f"El material dura {_mmss(duracion_material or 0)}: el objetivo queda en {_mmss(objetivo)}.")
        lista = reglas(seccion)
        activas = [r["texto"] for r in lista if r["activa"]]
        with st.expander(f"Reglas activas de {nombre_seccion} · {len(activas)}", icon=":material/rule:"):
            _editor_reglas(prefijo, seccion, lista)
    return {"objetivo_s": round(objetivo, 1), "duracion": "auto" if dur == "auto" else _mmss(objetivo),
            "indicaciones": (indicaciones or "").strip(), "enfoque": enfoque, "opciones": opciones,
            "reglas": activas, "seccion": seccion}


def _editor_reglas(prefijo: str, seccion: str, lista: list[dict]) -> None:
    st.caption("Se suman siempre al pedido de la IA cuando propone los bloques de esta sección, junto con las "
               "indicaciones de cada video. Agregá filas abajo; para borrar una, seleccioná la fila y tocá el tacho.")
    v = st.session_state.get(f"{prefijo}_reglas_v", 0)
    editadas = st.data_editor(
        [{"activa": r["activa"], "texto": r["texto"]} for r in lista], num_rows="dynamic", hide_index=True,
        width="stretch", key=f"{prefijo}_reglas_ed::{seccion}::{v}",
        column_config={"activa": st.column_config.CheckboxColumn("Activa", width=70, default=True),
                       "texto": st.column_config.TextColumn("Regla", width="large", max_chars=300)})
    b1, b2 = st.columns([1, 1], gap="small")
    if b1.button("Guardar reglas", icon=":material/save:", key=f"{prefijo}_reglas_guardar", type="primary",
                 width="stretch"):
        try:
            guardar_reglas(seccion, editadas)
            st.session_state[f"{prefijo}_reglas_v"] = v + 1
            st.toast("Reglas guardadas.")
            st.rerun()
        except Exception:
            log.exception("recorte: guardar reglas")
            st.error("No se pudieron guardar las reglas ahora. Probá de nuevo en un momento.")
    if b2.button("Volver a las reglas base", icon=":material/restart_alt:", key=f"{prefijo}_reglas_base",
                 width="stretch", help="Reemplaza la lista de esta sección por las 8 reglas de partida."):
        guardar_reglas(seccion, [{"texto": t, "activa": True} for t in REGLAS_BASE])
        st.session_state[f"{prefijo}_reglas_v"] = v + 1
        st.rerun()


def instrucciones(p: dict, nombre_seccion: str) -> str:
    """Texto que se suma al pedido de la IA: reglas activas de la sección + enfoque + limpieza + indicaciones."""
    partes = []
    if p.get("reglas"):
        partes.append(f"REGLAS FIJAS DE LA SECCIÓN {nombre_seccion.upper()} (obligatorias):\n"
                      + "\n".join(f"- {r}" for r in p["reglas"]))
    partes.append(f"ENFOQUE: {ENFOQUES[p['enfoque']][0]}. {ENFOQUES[p['enfoque']][1]}")
    op = p.get("opciones") or {}
    limpieza = [OPCIONES[k][2] for k in ("silencios", "gancho", "preguntas") if op.get(k)]
    if not op.get("preguntas"):
        limpieza.append(SIN_PREGUNTAS)
    partes.append("LIMPIEZA:\n" + "\n".join(f"- {x}" for x in limpieza))
    partes.append(f"INDICACIONES DE ESTE VIDEO: {p.get('indicaciones') or 'sin indicaciones'}")
    return "\n\n".join(partes)


# ---------------------------------------------------------------- registro de cortes

TABLA_PG = """
CREATE TABLE IF NOT EXISTS recorte_cortes (
    id           TEXT PRIMARY KEY,
    creado       TIMESTAMPTZ NOT NULL DEFAULT now(),
    exportado    TIMESTAMPTZ,
    origen       TEXT NOT NULL DEFAULT '',
    seccion      TEXT NOT NULL DEFAULT '',
    formato      TEXT NOT NULL DEFAULT '',
    material     TEXT NOT NULL DEFAULT '',
    objetivo_s   REAL,
    propuesto_s  REAL,
    final_s      REAL,
    enfoque      TEXT NOT NULL DEFAULT '',
    opciones     JSONB,
    reglas       JSONB,
    indicaciones TEXT NOT NULL DEFAULT '',
    motor        TEXT NOT NULL DEFAULT '',
    propuestos   JSONB,
    finales      JSONB,
    cambios      JSONB,
    autor        TEXT NOT NULL DEFAULT ''
)
"""
TABLA_SQLITE = (TABLA_PG.replace("TIMESTAMPTZ NOT NULL DEFAULT now()", "TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP")
                .replace("TIMESTAMPTZ", "TEXT").replace("JSONB", "TEXT"))
JSONS = ("opciones", "reglas", "propuestos", "finales", "cambios")
COLS = ("id", "creado", "exportado", "origen", "seccion", "formato", "material", "objetivo_s", "propuesto_s",
        "final_s", "enfoque", "opciones", "reglas", "indicaciones", "motor", "propuestos", "finales", "cambios",
        "autor")
_tabla_ok = False


def _neon():
    try:
        import momentos_entrevista as me

        return me if me.usa_base_de_datos() else None
    except Exception:  # editor local (.zip)
        return None


def _pg(trabajo):
    me = _neon()

    def _hacer(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA_PG)
                _tabla_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _sqlite():
    RESULTADOS.mkdir(exist_ok=True)
    con = sqlite3.connect(ARCHIVO_SQLITE, timeout=10)
    con.execute(TABLA_SQLITE)
    return con


def _tiempos(bloques: list[dict]) -> list[dict]:
    """Solo lo liviano: rol, in y out en segundos (y el texto recortado si lo hay)."""
    out = []
    for b in bloques or []:
        try:
            a = ed.segundos(b.get("in_s", b.get("in")))
            z = ed.segundos(b.get("out_s", b.get("out")))
        except (ValueError, TypeError):
            continue
        if z > a:
            out.append({"rol": str(b.get("rol") or "")[:20], "in": round(a, 2), "out": round(z, 2),
                        **({"texto": str(b["texto"])[:120]} if b.get("texto") else {})})
    return out


def comparar(propuestos: list[dict], finales: list[dict]) -> dict:
    """Qué cambió el editor: bloques con In/Out movidos (más de 0,3 s), borrados y agregados."""
    prop, fin = _tiempos(propuestos), _tiempos(finales)
    usados, ajustes, agregados = set(), [], 0
    for f in fin:
        mejor, solape = None, 0.0
        for i, p in enumerate(prop):
            if i in usados:
                continue
            inter = min(f["out"], p["out"]) - max(f["in"], p["in"])
            union = max(f["out"], p["out"]) - min(f["in"], p["in"])
            if union > 0 and inter / union > solape:
                mejor, solape = i, inter / union
        if mejor is None or solape < 0.3:
            agregados += 1
            continue
        usados.add(mejor)
        p = prop[mejor]
        d_in, d_out = round(f["in"] - p["in"], 2), round(f["out"] - p["out"], 2)
        if abs(d_in) > 0.3 or abs(d_out) > 0.3:
            ajustes.append({"d_in": d_in, "d_out": d_out})
    return {"propuestos": len(prop), "finales": len(fin), "editados": len(ajustes), "borrados": len(prop) - len(usados),
            "agregados": agregados, "ajustes": ajustes[:40],
            "sin_cambios": bool(prop) and not ajustes and not agregados and len(prop) == len(usados)}


def _dur(bloques: list[dict]) -> float:
    return round(sum(b["out"] - b["in"] for b in _tiempos(bloques)), 1)


def _guardar(fila: dict) -> None:
    fila = {k: fila.get(k) for k in COLS if k in fila}
    cols = list(fila)
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols if c != "id")
    if _neon() is not None:
        from psycopg2.extras import Json

        vals = [Json(fila[c]) if c in JSONS and fila[c] is not None else fila[c] for c in cols]
        _pg(lambda cur: cur.execute(
            f"INSERT INTO recorte_cortes ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
            f"ON CONFLICT (id) DO UPDATE SET {sets}", vals))
        return
    vals = [json.dumps(fila[c], ensure_ascii=False) if c in JSONS and fila[c] is not None else fila[c] for c in cols]
    with _candado, _sqlite() as con:
        con.execute(f"INSERT INTO recorte_cortes ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))}) "
                    f"ON CONFLICT (id) DO UPDATE SET {sets}", vals)


def registrar_propuesta(p: dict, propuestos: list[dict], *, origen: str, formato: str, material: str,
                        motor: str) -> str | None:
    """Fila nueva al proponer (IA o corte rápido). Devuelve el id para enlazar el export. Nunca rompe la pantalla."""
    cid = uuid.uuid4().hex[:16]
    try:
        _guardar({"id": cid, "origen": origen, "seccion": p.get("seccion", ""), "formato": formato,
                  "material": material[:120], "objetivo_s": p.get("objetivo_s"), "propuesto_s": _dur(propuestos),
                  "enfoque": p.get("enfoque", ""), "opciones": p.get("opciones") or {}, "reglas": p.get("reglas") or [],
                  "indicaciones": (p.get("indicaciones") or "")[:1000], "motor": motor[:60],
                  "propuestos": _tiempos(propuestos), "autor": _autor()[:120]})
        return cid
    except Exception:
        log.warning("recorte: no se pudo registrar la propuesta", exc_info=True)
        return None


def registrar_export(cid: str | None, p: dict | None, propuestos: list[dict] | None, finales: list[dict], *,
                     origen: str, formato: str, material: str) -> None:
    """Al bajar el XML/SRT o exportar: bloques finales, duración y qué cambió el editor respecto de la propuesta."""
    p = p or {}
    try:
        fila = {"id": cid or uuid.uuid4().hex[:16], "origen": origen, "formato": formato, "material": material[:120],
                "final_s": _dur(finales), "finales": _tiempos(finales),
                "cambios": comparar(propuestos or [], finales) if propuestos else None,
                "exportado": dt.datetime.now(dt.timezone.utc).isoformat()}
        if not cid:  # export sin propuesta registrada (bloques a mano o importados)
            fila.update({"seccion": p.get("seccion", ""), "objetivo_s": p.get("objetivo_s"),
                         "enfoque": p.get("enfoque", ""), "opciones": p.get("opciones") or {},
                         "reglas": p.get("reglas") or [], "indicaciones": (p.get("indicaciones") or "")[:1000],
                         "motor": "a mano", "autor": _autor()[:120]})
        _guardar(fila)
    except Exception:
        log.warning("recorte: no se pudo registrar el export", exc_info=True)


def cortes(n: int = 500) -> list[dict]:
    if _neon() is not None:
        def _sel(cur):
            cols = ", ".join("to_char(creado AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD HH24:MI')"
                             if c == "creado" else c for c in COLS)
            cur.execute(f"SELECT {cols} FROM recorte_cortes ORDER BY creado DESC LIMIT %s", (n,))
            return cur.fetchall()
        filas = _pg(_sel)
    else:
        if not ARCHIVO_SQLITE.exists():
            return []
        with _candado, _sqlite() as con:
            filas = con.execute(f"SELECT {', '.join(COLS)} FROM recorte_cortes ORDER BY creado DESC LIMIT ?",
                                (n,)).fetchall()
    out = []
    for f in filas:
        d = dict(zip(COLS, f))
        for c in JSONS:
            if isinstance(d[c], str):
                try:
                    d[c] = json.loads(d[c])
                except ValueError:
                    d[c] = None
        d["creado"] = str(d["creado"] or "")[:16]
        out.append(d)
    return out


# ---------------------------------------------------------------- aprendizaje (Panel Admin)

def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", t.lower())
    return re.sub(r"\s+", " ", "".join(c for c in t if not unicodedata.combining(c))).strip(" .;:-")


def _frases_indicacion(t: str) -> list[str]:
    return [x.strip() for x in re.split(r"[\n;.]+|,\s+(?=[a-záéíóú]+r\b)", t or "") if len(x.strip()) > 6]


def resumen(filas: list[dict]) -> dict:
    exp = [f for f in filas if f.get("exportado")]
    con_cambios = [f for f in exp if (f.get("cambios") or {}) and not (f["cambios"] or {}).get("sin_cambios")]
    desv = [abs(f["final_s"] - f["objetivo_s"]) / f["objetivo_s"] * 100 for f in exp
            if f.get("final_s") and f.get("objetivo_s")]
    ind: Counter = Counter()
    ejemplo: dict = {}
    for f in filas:
        for x in _frases_indicacion(f.get("indicaciones") or ""):
            k = _norm(x)
            ind[(f.get("seccion") or "", k)] += 1
            ejemplo.setdefault((f.get("seccion") or "", k), x)
    reg: Counter = Counter((f.get("seccion") or "", r) for f in filas for r in (f.get("reglas") or []))
    por_sec: dict = {}
    for f in exp:
        c = f.get("cambios") or {}
        if not c:
            continue
        d = por_sec.setdefault(f.get("seccion") or "", {"cortes": 0, "prop": 0, "borr": 0, "agr": 0, "edit": 0,
                                                       "d_in": [], "d_out": []})
        d["cortes"] += 1
        d["prop"] += c.get("propuestos", 0)
        d["borr"] += c.get("borrados", 0)
        d["agr"] += c.get("agregados", 0)
        d["edit"] += c.get("editados", 0)
        for a in c.get("ajustes") or []:
            d["d_in"].append(a["d_in"])
            d["d_out"].append(a["d_out"])
    return {"total": len(filas), "exportados": len(exp),
            "con_cambios": round(len(con_cambios) / len(exp) * 100) if exp else None,
            "desvio": round(sum(desv) / len(desv)) if desv else None,
            "indicaciones": [(s, ejemplo[(s, k)], n) for (s, k), n in ind.most_common(12)],
            "reglas": [(s, r, n) for (s, r), n in reg.most_common(10)], "por_seccion": por_sec}


def _pistas(sec: str, d: dict, nombre: str) -> list[str]:
    """Ajustes manuales convertidos en frases accionables."""
    out = []
    if d["prop"] and d["borr"] / d["prop"] >= 0.2:
        out.append(f"En {nombre} se borran {d['borr']} de {d['prop']} bloques propuestos: conviene una regla más "
                   "exigente o bajar la duración objetivo.")
    if d["agr"] >= max(2, d["cortes"]):
        out.append(f"En {nombre} el equipo agrega bloques a mano ({d['agr']} en {d['cortes']} cortes): la propuesta se "
                   "queda corta; revisá si alguna regla saca contenido que después se vuelve a poner.")
    for lado, clave, verbo in (("el In", "d_in", ("se adelanta", "se atrasa")), ("el Out", "d_out", ("se adelanta", "se estira"))):
        vals = d[clave]
        if len(vals) >= 3:
            m = sum(vals) / len(vals)
            if abs(m) >= 0.4:
                out.append(f"En {nombre}, {lado} {verbo[0] if m < 0 else verbo[1]} en promedio "
                           f"{abs(m):.1f} s".replace(".", ",") + " al editar: posible regla de aire al "
                           + ("empezar." if clave == "d_in" else "terminar."))
    return out


def vista_admin() -> None:
    """«Aprendizaje Audiovisual / Recorte rápido» en Panel Admin → Aprendizaje."""
    st.markdown("##### Aprendizaje Audiovisual · Recorte rápido")
    try:
        filas = cortes()
    except Exception:
        log.exception("recorte: leer cortes")
        st.warning("No se pudo leer el historial de cortes ahora. Probá de nuevo en un momento.")
        return
    if not filas:
        st.caption("Todavía no hay cortes registrados. Cada propuesta de bloques y cada XML o SRT que se baja en "
                   "Audiovisual → Recorte rápido queda acá, con sus reglas, indicaciones y los ajustes del editor.")
        return
    presets = ed.cargar_presets()
    nombre = lambda s: presets.get(s, {}).get("nombre", s or "—")  # noqa: E731
    secciones = sorted({f["seccion"] for f in filas if f.get("seccion")})
    sel = st.segmented_control("Sección", ["todas", *secciones], default="todas", key="adm_rr_sec",
                               format_func=lambda s: "Todas" if s == "todas" else nombre(s)) or "todas"
    vis = filas if sel == "todas" else [f for f in filas if f.get("seccion") == sel]
    r = resumen(vis)
    tarjetas = [("Cortes registrados", str(r["total"]), f"{r['exportados']} exportados (XML, SRT o render)", ""),
                ("Con ajustes manuales", "—" if r["con_cambios"] is None else f"{r['con_cambios']} %",
                 "de los exportados, el editor movió, borró o sumó bloques", ""),
                ("Desvío de duración", "—" if r["desvio"] is None else f"{r['desvio']} %",
                 "promedio entre el objetivo y el corte final", ""),
                ("Secciones", str(len({f.get('seccion') for f in vis if f.get('seccion')})), "con cortes registrados", "")]
    st.html('<div class="amb-kpis">' + "".join(
        f'<div class="amb-kpi {k}"><span>{html.escape(t)}</span><b>{html.escape(v)}</b><small>{html.escape(s)}</small></div>'
        for t, v, s, k in tarjetas) + "</div>")

    pistas = [x for s, d in r["por_seccion"].items() for x in _pistas(s, d, nombre(s))]
    if pistas:
        st.markdown("**Ajustes que el equipo repite**")
        for x in pistas:
            st.markdown(f"- {x}")

    c1, c2 = st.columns(2, gap="medium")
    with c1:
        st.markdown("**Indicaciones que más se repiten**")
        if not r["indicaciones"]:
            st.caption("Sin indicaciones escritas todavía.")
        for i, (s, texto, n) in enumerate(r["indicaciones"]):
            a, b = st.columns([3, 1.1], vertical_alignment="center", gap="small")
            a.markdown(f"«{texto}» · {nombre(s)} · **{n}** {'vez' if n == 1 else 'veces'}")
            ya = _norm(texto) in {_norm(x["texto"]) for x in reglas(s)} if s else True
            if b.button("Ya es regla" if ya else "Sumar como regla", key=f"adm_rr_regla_{i}", disabled=ya or not s,
                        icon=":material/add_task:", width="stretch",
                        help=f"La agrega a las reglas fijas de {nombre(s)} (activa)."):
                sumar_regla(s, texto[:1].upper() + texto[1:])
                st.toast(f"Regla sumada a {nombre(s)}.")
                st.rerun()
    with c2:
        st.markdown("**Reglas más usadas**")
        if not r["reglas"]:
            st.caption("Sin reglas registradas todavía.")
        for s, texto, n in r["reglas"]:
            st.markdown(f"- {texto} · {nombre(s)} · **{n}**")

    st.markdown("**Historial de cortes**")
    cab = "".join(f"<th>{h}</th>" for h in ("Fecha", "Sección", "Formato", "Objetivo", "Final", "Enfoque", "Reglas",
                                             "Indicaciones", "Cambios del editor", "Origen"))
    cuerpo = ""
    for f in vis[:80]:
        c = f.get("cambios") or {}
        if not f.get("exportado"):
            cambios = "sin exportar"
        elif not c:
            cambios = "sin propuesta previa"
        elif c.get("sin_cambios"):
            cambios = "aprobada tal cual"
        else:
            cambios = f"{c.get('editados', 0)} movidos · {c.get('borrados', 0)} borrados · {c.get('agregados', 0)} sumados"
        enf = ENFOQUES.get(f.get("enfoque") or "", ("—",))[0]
        cuerpo += ("<tr>" + "".join(f"<td>{html.escape(str(x))}</td>" for x in (
            f["creado"][8:10] + "/" + f["creado"][5:7] + " " + f["creado"][11:16] if f.get("creado") else "—",
            nombre(f.get("seccion")), {"h": "16:9", "v": "9:16"}.get(f.get("formato") or "", f.get("formato") or "—"),
            _mmss(f["objetivo_s"]) if f.get("objetivo_s") else "—",
            _mmss(f["final_s"]) if f.get("final_s") else (_mmss(f["propuesto_s"]) + " (prop.)" if f.get("propuesto_s") else "—"),
            enf, len(f.get("reglas") or []), (f.get("indicaciones") or "—")[:90], cambios,
            f"{f.get('origen') or '—'} · {f.get('motor') or ''}".strip(" ·"))) + "</tr>")
    st.html(f'<div class="amb-tabla-w"><table class="amb-tabla"><thead><tr>{cab}</tr></thead><tbody>{cuerpo}'
            "</tbody></table></div>")
    st.caption("Se guarda solo lo liviano: parámetros, reglas, indicaciones y los tiempos de los bloques propuestos y "
               "finales (nada de audio ni video).")
