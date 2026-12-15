"""Agenda de la redacción: cuatro calendarios (Relevantes del año, Política Internacional, Política Nacional,
Economía y Finanzas), con radar automático a las 00:00, 07:00 y 12:00 ART y exportación a Google Calendar.

- Con DATABASE_URL (Render): tablas nuevas `agenda_eventos` y `agenda_sync_log` en Neon (CREATE TABLE IF NOT EXISTS,
  no toca ninguna tabla existente). Un evento no se repite: índice único sobre (lower(trim(titulo)), fecha_inicio).
- Sin DATABASE_URL (pruebas locales): resultados/agenda_eventos_local.json y resultados/agenda_sync_local.json.

El radar lee el RSS de ámbito.com y pasa los titulares por services/ai_client (cascada Gemini → Groq → OpenRouter);
si no responde ningún motor, un lector local de fechas en castellano rescata lo que puede (estado «Respaldo»).
Cada turno se reclama con INSERT … ON CONFLICT (ciclo_key) DO NOTHING: nunca corre dos veces, aunque lo pidan a la
vez el hilo programado, la recuperación al abrir la app y el cron externo.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlencode

log = logging.getLogger("ambito.agenda")

try:
    from zoneinfo import ZoneInfo

    ART = ZoneInfo("America/Argentina/Buenos_Aires")
except Exception:  # sin base de zonas horarias: Argentina no tiene horario de verano desde 2009
    ART = dt.timezone(dt.timedelta(hours=-3))

CARPETA = Path(__file__).resolve().parent.parent / "resultados"
ARCHIVO_LOCAL = CARPETA / "agenda_eventos_local.json"
LOG_LOCAL = CARPETA / "agenda_sync_local.json"
HORAS_CICLO = (0, 7, 12)  # tres turnos diarios, hora de Buenos Aires

CATEGORIAS = {  # nombre -> (color, ícono, qué entra)
    "Eventos Relevantes del Año": ("#0284C7", ":material/star:",
                                   "UIA, Feria del Libro, Coloquio de IDEA, Expoagro, Argentina Week, AmCham Summit y "
                                   "otros grandes eventos fijos del año"),
    "Política Internacional": ("#7C3AED", ":material/public:",
                               "cumbres, elecciones clave en otros países, G20, FMI, ONU y visitas de Estado"),
    "Política Nacional": ("#2563EB", ":material/account_balance:",
                          "actos partidarios, sesiones clave del Congreso, cierres de listas y eventos políticos"),
    "Economía y Finanzas": ("#059669", ":material/monitoring:",
                            "reuniones del BCRA, licitaciones del Tesoro, IPC e INDEC, tasas de la Fed, "
                            "vencimientos y balances"),
}
RELEVANCIAS = ("Alta", "Media", "Radar / Seguimiento")
FUENTES = ("Radar Automático", "Manual", "Carga IA", "Calendario Base")
CAMPOS = ("id", "titulo", "categoria", "fecha_inicio", "hora_inicio", "fecha_fin", "lugar", "descripcion",
          "relevancia", "es_anual_fijo", "fuente", "creado_por", "created_at", "orden_prioridad")
ORDEN_DEFECTO = 100

TABLAS = [
    """CREATE TABLE IF NOT EXISTS agenda_eventos (
        id            SERIAL PRIMARY KEY,
        titulo        TEXT NOT NULL,
        categoria     TEXT NOT NULL,
        fecha_inicio  DATE NOT NULL,
        hora_inicio   TIME NULL,
        fecha_fin     DATE NULL,
        lugar         TEXT,
        descripcion   TEXT,
        relevancia    TEXT DEFAULT 'Alta',
        es_anual_fijo BOOLEAN DEFAULT FALSE,
        fuente        TEXT,
        creado_por    TEXT,
        created_at    TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS agenda_eventos_unico ON agenda_eventos ((lower(btrim(titulo))), fecha_inicio)",
    "CREATE INDEX IF NOT EXISTS agenda_eventos_fecha ON agenda_eventos (fecha_inicio)",
    "ALTER TABLE agenda_eventos ADD COLUMN IF NOT EXISTS orden_prioridad INT DEFAULT 100",
    """CREATE TABLE IF NOT EXISTS agenda_sync_log (
        id              SERIAL PRIMARY KEY,
        ciclo_key       TEXT UNIQUE NOT NULL,
        ejecutado_en    TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        eventos_nuevos  INT DEFAULT 0,
        proveedor_usado TEXT,
        estado          TEXT
    )""",
]

# Hitos fijos del año. Las fechas son ESTIMADAS según ediciones anteriores: se cargan como «Radar / Seguimiento» y
# con el aviso de confirmar, porque cada organizador las anuncia unos meses antes.
HITOS_BASE = [
    ("Expoagro", "03-10", "03-13", "San Nicolás / Ramallo, Buenos Aires",
     "La muestra agroindustrial a cielo abierto más grande del país."),
    ("Argentina Week", "03-16", "03-19", "Nueva York, Estados Unidos",
     "Semana de encuentros entre empresarios, inversores y funcionarios argentinos en Nueva York."),
    ("Feria Internacional del Libro de Buenos Aires", "04-23", "05-11", "La Rural, Buenos Aires",
     "La feria del libro más convocante de habla hispana."),
    ("Día de la Industria (UIA)", "09-02", "", "Buenos Aires",
     "Acto de la Unión Industrial Argentina por el Día de la Industria."),
    ("AmCham Summit", "09-15", "", "Buenos Aires",
     "Encuentro anual de la Cámara de Comercio de Estados Unidos en Argentina."),
    ("Coloquio de IDEA", "10-14", "10-16", "Mar del Plata",
     "El encuentro anual de empresarios de IDEA, con funcionarios y referentes políticos."),
    ("Conferencia Industrial de la UIA", "12-01", "12-02", "Buenos Aires",
     "La conferencia anual de la Unión Industrial Argentina."),
]
AVISO_ESTIMADA = "Fecha estimada según ediciones anteriores: confirmar con el organizador."
AVISO_CONFIRMAR = "Fecha estimada: confirmar cuando se publique el cronograma oficial."

R, I, N, E = "Eventos Relevantes del Año", "Política Internacional", "Política Nacional", "Economía y Finanzas"
# Semilla de diciembre 2026 y todo 2027. «fija»: fecha que fija la ley o el instrumento (se carga con relevancia Alta);
# el resto son estimaciones por ediciones o calendarios anteriores, marcadas para confirmar.
SEMILLA = [
    # (título, categoría, inicio, fin, lugar, descripción, fija)
    ("Exposición Rural de Palermo", R, "2027-07-22", "2027-08-01", "La Rural, Buenos Aires",
     "La muestra anual de la Sociedad Rural: discurso del presidente de la SRA y señales al campo.", False),
    ("Foro Llao Llao", R, "2027-04-16", "", "Bariloche, Río Negro",
     "Encuentro reservado de grandes empresarios con funcionarios.", False),
    ("Licitación del Tesoro Nacional (diciembre)", E, "2026-12-22", "", "Secretaría de Finanzas",
     "Última licitación en pesos del año: rollover de vencimientos y tasas.", False),
    ("Reunión de Directorio del BCRA", E, "2026-12-17", "", "BCRA, Buenos Aires",
     "Definiciones de política monetaria y encajes antes de fin de año.", False),
    ("IPC de diciembre (INDEC)", E, "2027-01-14", "", "INDEC",
     "Inflación de diciembre y cierre de la inflación anual 2026.", False),
    ("IPC de enero (INDEC)", E, "2027-02-11", "", "INDEC", "Primer dato de inflación de 2027.", False),
    ("Decisión de tasas de la Reserva Federal (enero)", E, "2027-01-27", "", "Washington, Estados Unidos",
     "Primera reunión del año del FOMC: tasas, dólar global y emergentes.", False),
    ("Decisión de tasas de la Reserva Federal (marzo)", E, "2027-03-17", "", "Washington, Estados Unidos",
     "Reunión del FOMC con nuevas proyecciones económicas.", False),
    ("Decisión de tasas de la Reserva Federal (junio)", E, "2027-06-16", "", "Washington, Estados Unidos",
     "Reunión del FOMC con nuevas proyecciones económicas.", False),
    ("Pago de Bonares y Globales (enero)", E, "2027-01-09", "", "",
     "Pago de cupones y amortización de los bonos soberanos en dólares. Si cae fin de semana, se paga el hábil siguiente.",
     True),
    ("Pago de Bonares y Globales (julio)", E, "2027-07-09", "", "",
     "Pago de cupones y amortización de los bonos soberanos en dólares. Si cae feriado, se paga el hábil siguiente.",
     True),
    ("Temporada de balances del cuarto trimestre", E, "2027-02-15", "2027-03-10", "BYMA / Wall Street",
     "Resultados anuales de bancos y empresas que cotizan.", False),
    ("Temporada de balances del primer trimestre", E, "2027-05-05", "2027-05-25", "BYMA / Wall Street",
     "Resultados del primer trimestre de 2027.", False),
    ("Sesiones extraordinarias del Congreso", N, "2026-12-16", "", "Congreso de la Nación",
     "Temario del Ejecutivo para el período extraordinario.", False),
    ("Acto de cierre de año de La Libertad Avanza", N, "2026-12-19", "", "",
     "Acto partidario de fin de año. Fecha y lugar a confirmar.", False),
    ("Apertura de Sesiones Ordinarias del Congreso", N, "2027-03-01", "", "Congreso de la Nación",
     "Discurso presidencial ante la Asamblea Legislativa (artículo 63 de la Constitución).", True),
    ("Cumbre de gobernadores", N, "2027-02-18", "", "", "Reunión de gobernadores con el Gobierno nacional.", False),
    ("Cierre de listas para las elecciones nacionales", N, "2027-09-04", "", "Justicia Nacional Electoral",
     "Presentación de candidaturas para las generales de octubre.", False),
    ("Elecciones generales presidenciales", N, "2027-10-24", "", "Todo el país",
     "Presidente, vice y renovación parcial del Congreso (cuarto domingo de octubre, Código Electoral).", True),
    ("Segunda vuelta presidencial", N, "2027-11-21", "", "Todo el país",
     "Balotaje, si ninguna fórmula gana en primera vuelta.", True),
    ("Asunción presidencial", N, "2027-12-10", "", "Congreso de la Nación", "Traspaso del mando presidencial.", True),
    ("Cumbre del G20 en Miami", I, "2026-12-14", "2026-12-15", "Doral, Miami, Estados Unidos",
     "Cumbre de líderes del G20 bajo presidencia de Estados Unidos.", False),
    ("Cumbre de presidentes del Mercosur", I, "2026-12-18", "", "Uruguay (presidencia pro tempore)",
     "Cierre de la presidencia pro tempore y agenda comercial del bloque.", False),
    ("Foro Económico Mundial de Davos", I, "2027-01-18", "2027-01-22", "Davos, Suiza",
     "Reunión anual de líderes políticos y empresarios globales.", False),
    ("Reuniones de Primavera del FMI y el Banco Mundial", I, "2027-04-12", "2027-04-18", "Washington, Estados Unidos",
     "Perspectivas económicas globales y agenda con Argentina.", False),
    ("Elección presidencial en Francia (primera vuelta)", I, "2027-04-11", "", "Francia",
     "Primera vuelta presidencial francesa.", False),
    ("Debate general de la Asamblea General de la ONU", I, "2027-09-21", "2027-09-28", "Nueva York, Estados Unidos",
     "Semana de alto nivel con discursos de jefes de Estado.", False),
    ("Reuniones Anuales del FMI y el Banco Mundial", I, "2027-10-11", "2027-10-17", "Washington, Estados Unidos",
     "Asamblea anual de los organismos multilaterales.", False),
]

ESQUEMA_IA = {
    "type": "object",
    "properties": {
        "eventos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "categoria": {"type": "string", "enum": list(CATEGORIAS)},
                    "fecha_inicio": {"type": "string", "description": "AAAA-MM-DD"},
                    "hora_inicio": {"type": "string", "description": "HH:MM o vacío si es todo el día"},
                    "fecha_fin": {"type": "string", "description": "AAAA-MM-DD o vacío"},
                    "lugar": {"type": "string"},
                    "descripcion": {"type": "string", "description": "Una oración de bajada editorial."},
                    "relevancia": {"type": "string", "enum": list(RELEVANCIAS)},
                },
                "required": ["titulo", "categoria", "fecha_inicio", "hora_inicio", "fecha_fin", "lugar",
                             "descripcion", "relevancia"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["eventos"],
    "additionalProperties": False,
}

_candado = threading.Lock()
_tablas_ok = False


class ErrorAgenda(ValueError):
    """Dato inválido: el mensaje se muestra tal cual."""


# ---------------------------------------------------------------- tiempo

def ahora() -> dt.datetime:
    return dt.datetime.now(ART)


def hoy() -> dt.date:
    return ahora().date()


def ciclo_vigente(momento: dt.datetime | None = None) -> tuple[str, dt.datetime]:
    """El último turno programado (00:00, 07:00 o 12:00 ART) que ya debería haber corrido: (ciclo_key, hora)."""
    m = (momento or ahora()).astimezone(ART)
    hora = max(h for h in HORAS_CICLO if h <= m.hour)
    turno = m.replace(hour=hora, minute=0, second=0, microsecond=0)
    return f"{turno:%Y-%m-%d}_{hora:02d}:00", turno


def proximo_ciclo(momento: dt.datetime | None = None) -> dt.datetime:
    """El turno siguiente: 07:00 o 12:00 del mismo día, o 00:00 del día siguiente."""
    _, turno = ciclo_vigente(momento)
    siguientes = [h for h in HORAS_CICLO if h > turno.hour]
    if siguientes:
        return turno.replace(hour=siguientes[0])
    return (turno + dt.timedelta(days=1)).replace(hour=HORAS_CICLO[0])


# ---------------------------------------------------------------- almacenamiento

def _base():
    import momentos_entrevista as me

    return me if me.usa_base_de_datos() else None


def _con_tablas(trabajo):
    me = _base()

    def _hacer(con):
        global _tablas_ok
        with con.cursor() as cur:
            if not _tablas_ok:
                for sql in TABLAS:
                    cur.execute(sql)
                _tablas_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _leer_json(ruta: Path, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else defecto
    except (OSError, ValueError):
        return defecto


def _escribir_json(ruta: Path, datos) -> None:
    ruta.parent.mkdir(exist_ok=True)
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(ruta)


def _clave_dedup(titulo: str, fecha: str) -> tuple[str, str]:
    return " ".join((titulo or "").split()).lower(), fecha


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").lower())
    return re.sub(r"[^a-z0-9 ]+", " ", "".join(c for c in t if not unicodedata.combining(c)))


def _palabras(t: str) -> set[str]:
    return {p for p in _norm(t).split() if len(p) > 3}


# ---------------------------------------------------------------- validación

def _fecha(valor, obligatoria: bool = True) -> str:
    if isinstance(valor, dt.datetime):
        valor = valor.date()
    if isinstance(valor, dt.date):
        return valor.isoformat()
    v = str(valor or "").strip()[:10]
    if not v:
        if obligatoria:
            raise ErrorAgenda("Elegí la fecha del evento.")
        return ""
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        raise ErrorAgenda(f"La fecha «{v}» no es válida (AAAA-MM-DD).") from None


def _hora(valor) -> str:
    if isinstance(valor, dt.time):
        return valor.strftime("%H:%M")
    v = str(valor or "").strip()[:5]
    if not v:
        return ""
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ErrorAgenda(f"La hora «{v}» tiene que ser HH:MM.")
    return v


def limpiar(d: dict) -> dict:
    """Valida un evento que llega de un formulario, de la IA o del radar."""
    ev = {
        "titulo": " ".join(str(d.get("titulo") or "").split())[:160],
        "categoria": str(d.get("categoria") or "").strip(),
        "fecha_inicio": _fecha(d.get("fecha_inicio")),
        "hora_inicio": _hora(d.get("hora_inicio")),
        "fecha_fin": _fecha(d.get("fecha_fin"), obligatoria=False),
        "lugar": " ".join(str(d.get("lugar") or "").split())[:200],
        "descripcion": str(d.get("descripcion") or "").strip()[:1200],
        "relevancia": str(d.get("relevancia") or "Alta").strip(),
        "es_anual_fijo": bool(d.get("es_anual_fijo")),
        "fuente": str(d.get("fuente") or "Manual").strip(),
    }
    if not ev["titulo"]:
        raise ErrorAgenda("Poné un título.")
    if ev["categoria"] not in CATEGORIAS:
        raise ErrorAgenda("Elegí uno de los cuatro calendarios.")
    if ev["relevancia"] not in RELEVANCIAS:
        ev["relevancia"] = "Media"
    if ev["fuente"] not in FUENTES:
        ev["fuente"] = "Manual"
    if ev["fecha_fin"] and ev["fecha_fin"] <= ev["fecha_inicio"]:
        ev["fecha_fin"] = ""
    return ev


# ---------------------------------------------------------------- lectura

def listar(desde: str | None = None, hasta: str | None = None) -> list[dict]:
    """Eventos ordenados por fecha. Un evento de varios días entra si cualquiera de sus días cae en el rango."""
    if _base() is None:
        with _candado:
            items = _leer_json(ARCHIVO_LOCAL, [])
    else:
        def _leer(cur):
            cur.execute("SELECT id, titulo, categoria, to_char(fecha_inicio,'YYYY-MM-DD'), "
                        "coalesce(to_char(hora_inicio,'HH24:MI'),''), coalesce(to_char(fecha_fin,'YYYY-MM-DD'),''), "
                        "coalesce(lugar,''), coalesce(descripcion,''), coalesce(relevancia,'Alta'), "
                        "coalesce(es_anual_fijo,false), coalesce(fuente,''), coalesce(creado_por,''), "
                        "to_char(created_at,'YYYY-MM-DD HH24:MI'), coalesce(orden_prioridad, 100) "
                        "FROM agenda_eventos ORDER BY fecha_inicio, orden_prioridad, hora_inicio NULLS LAST, id")
            return [dict(zip(CAMPOS, f)) for f in cur.fetchall()]
        items = _con_tablas(_leer)
    out = []
    for x in items:
        fin = x.get("fecha_fin") or x["fecha_inicio"]
        if desde and fin < desde:
            continue
        if hasta and x["fecha_inicio"] > hasta:
            continue
        x.setdefault("orden_prioridad", ORDEN_DEFECTO)
        out.append(x)
    out.sort(key=_clave_orden)
    return out


def _clave_orden(x: dict) -> tuple:
    """Fecha, prioridad que fija el equipo y hora (los de todo el día van después de los que tienen hora)."""
    return (x["fecha_inicio"], int(x.get("orden_prioridad") or ORDEN_DEFECTO),
            x.get("hora_inicio") or "99:99", x.get("id") or 0)


def similares(titulo: str, fecha: str, excluir: int | None = None) -> list[dict]:
    """Eventos parecidos el mismo día (mismo título o la mitad de las palabras en común)."""
    pal = _palabras(titulo)
    out = []
    for x in listar(fecha, fecha):
        if excluir and x["id"] == excluir or x["fecha_inicio"] != fecha:
            continue
        otras = _palabras(x["titulo"])
        if _norm(x["titulo"]).strip() == _norm(titulo).strip() or (
                pal and otras and len(pal & otras) >= max(1, min(len(pal), len(otras)) // 2)):
            out.append(x)
    return out


# ---------------------------------------------------------------- escritura

def guardar(datos: dict, autor: str, id_evento: int | None = None) -> tuple[int, bool]:
    """Alta (o edición si llega id_evento). Devuelve (id, es_nuevo). Si ya existe el mismo título el mismo día,
    no duplica: actualiza sede, hora y descripción vacías y devuelve (id_existente, False)."""
    ev = limpiar(datos)
    autor = (autor or "")[:120]
    orden = datos.get("orden_prioridad")
    orden = max(1, min(999, int(orden))) if str(orden or "").strip().lstrip("-").isdigit() else None
    if _base() is None:
        with _candado:
            items = _leer_json(ARCHIVO_LOCAL, [])
            if id_evento:
                for x in items:
                    if x["id"] == id_evento:
                        x.update(ev)
                        if orden is not None:
                            x["orden_prioridad"] = orden
                        _escribir_json(ARCHIVO_LOCAL, items)
                        return id_evento, False
                raise ErrorAgenda("Ese evento ya no existe.")
            clave = _clave_dedup(ev["titulo"], ev["fecha_inicio"])
            for x in items:
                if _clave_dedup(x["titulo"], x["fecha_inicio"]) == clave:
                    for k in ("lugar", "hora_inicio", "descripcion", "fecha_fin"):
                        x[k] = x.get(k) or ev[k]
                    _escribir_json(ARCHIVO_LOCAL, items)
                    return x["id"], False
            nuevo = max((x["id"] for x in items), default=0) + 1
            items.append({**ev, "id": nuevo, "creado_por": autor, "created_at": f"{ahora():%Y-%m-%d %H:%M}",
                          "orden_prioridad": orden or ORDEN_DEFECTO})
            _escribir_json(ARCHIVO_LOCAL, items)
            return nuevo, True

    valores = (ev["titulo"], ev["categoria"], ev["fecha_inicio"], ev["hora_inicio"] or None, ev["fecha_fin"] or None,
               ev["lugar"], ev["descripcion"], ev["relevancia"], ev["es_anual_fijo"], ev["fuente"])

    def _escribir(cur):
        if id_evento:
            cur.execute("UPDATE agenda_eventos SET titulo=%s, categoria=%s, fecha_inicio=%s, hora_inicio=%s, "
                        "fecha_fin=%s, lugar=%s, descripcion=%s, relevancia=%s, es_anual_fijo=%s, fuente=%s "
                        "WHERE id=%s RETURNING id", valores + (id_evento,))
            if not cur.fetchone():
                raise ErrorAgenda("Ese evento ya no existe.")
            if orden is not None:
                cur.execute("UPDATE agenda_eventos SET orden_prioridad=%s WHERE id=%s", (orden, id_evento))
            return id_evento, False
        cur.execute("INSERT INTO agenda_eventos (titulo, categoria, fecha_inicio, hora_inicio, fecha_fin, lugar, "
                    "descripcion, relevancia, es_anual_fijo, fuente, creado_por) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                    "ON CONFLICT ((lower(btrim(titulo))), fecha_inicio) DO NOTHING RETURNING id", valores + (autor,))
        fila = cur.fetchone()
        if fila:
            return fila[0], True
        cur.execute("UPDATE agenda_eventos SET lugar = coalesce(nullif(lugar,''), %s), "
                    "hora_inicio = coalesce(hora_inicio, %s), descripcion = coalesce(nullif(descripcion,''), %s), "
                    "fecha_fin = coalesce(fecha_fin, %s) WHERE lower(btrim(titulo)) = lower(btrim(%s)) "
                    "AND fecha_inicio = %s RETURNING id",
                    (ev["lugar"], ev["hora_inicio"] or None, ev["descripcion"], ev["fecha_fin"] or None,
                     ev["titulo"], ev["fecha_inicio"]))
        return cur.fetchone()[0], False

    try:
        return _con_tablas(_escribir)
    except ErrorAgenda:
        raise
    except Exception as error:
        if "agenda_eventos_unico" in str(error):  # edición que choca con otro evento igual
            raise ErrorAgenda("Ya hay un evento con ese título ese día.") from None
        raise


def eliminar(id_evento: int) -> None:
    if _base() is None:
        with _candado:
            items = _leer_json(ARCHIVO_LOCAL, [])
            _escribir_json(ARCHIVO_LOCAL, [x for x in items if x["id"] != id_evento])
        return
    _con_tablas(lambda cur: cur.execute("DELETE FROM agenda_eventos WHERE id = %s", (id_evento,)))


def _uno(id_evento: int) -> dict:
    for x in listar():
        if x["id"] == id_evento:
            return x
    raise ErrorAgenda("Ese evento ya no existe.")


def mover_fecha(id_evento: int, nueva: dt.date | str) -> dict:
    """Cambia la fecha de un evento (postergaciones). Si dura varios días, corre también la fecha de fin."""
    ev = _uno(id_evento)
    nueva = dt.date.fromisoformat(_fecha(nueva))
    salto = nueva - dt.date.fromisoformat(ev["fecha_inicio"])
    datos = {**ev, "fecha_inicio": nueva.isoformat()}
    if ev.get("fecha_fin"):
        datos["fecha_fin"] = (dt.date.fromisoformat(ev["fecha_fin"]) + salto).isoformat()
    guardar(datos, ev.get("creado_por", ""), id_evento)
    return datos


def mover_orden(id_evento: int, paso: int) -> bool:
    """Sube (paso=-1) o baja (paso=+1) un evento entre los del mismo día. Renumera el día de 10 en 10 para que el
    orden quede firme aunque varios tuvieran la misma prioridad. Devuelve False si ya estaba en el borde."""
    ev = _uno(id_evento)
    dia = [x for x in listar(ev["fecha_inicio"], ev["fecha_inicio"]) if x["fecha_inicio"] == ev["fecha_inicio"]]
    ids = [x["id"] for x in dia]
    i = ids.index(id_evento)
    j = i + (1 if paso > 0 else -1)
    if not 0 <= j < len(ids):
        return False
    ids[i], ids[j] = ids[j], ids[i]
    nuevos = {id_: (n + 1) * 10 for n, id_ in enumerate(ids)}
    if _base() is None:
        with _candado:
            items = _leer_json(ARCHIVO_LOCAL, [])
            for x in items:
                if x["id"] in nuevos:
                    x["orden_prioridad"] = nuevos[x["id"]]
            _escribir_json(ARCHIVO_LOCAL, items)
        return True

    def _escribir(cur):
        for id_, orden in nuevos.items():
            cur.execute("UPDATE agenda_eventos SET orden_prioridad=%s WHERE id=%s", (orden, id_))

    _con_tablas(_escribir)
    return True


def mover_si_cambio(ev: dict) -> str:
    """Radar: si ya hay un evento muy parecido (mismo calendario, ±45 días) cargado por el propio radar con otra
    fecha o sede, lo actualiza. Los eventos que cargó el equipo o el calendario base nunca se mueven solos.
    Devuelve «cambio», «igual» (ya estaba, sin cambios) o «» (no hay uno parecido)."""
    ev = limpiar(ev)
    f = dt.date.fromisoformat(ev["fecha_inicio"])
    pal = _palabras(ev["titulo"])
    if len(pal) < 2:
        return ""
    rango = listar((f - dt.timedelta(days=45)).isoformat(), (f + dt.timedelta(days=45)).isoformat())
    for x in rango:
        otras = _palabras(x["titulo"])
        if x["categoria"] != ev["categoria"] or len(pal & otras) < max(2, int(0.7 * min(len(pal), len(otras)))):
            continue
        cambia_fecha = x["fecha_inicio"] != ev["fecha_inicio"]
        cambia_sede = bool(ev["lugar"]) and ev["lugar"] != x.get("lugar")
        if not (cambia_fecha or cambia_sede):
            return "igual"
        if x.get("fuente") != "Radar Automático":
            return "igual"  # lo cargó una persona o el calendario base: se respeta tal cual
        nuevo = {**x, "fecha_inicio": ev["fecha_inicio"], "lugar": ev["lugar"] or x.get("lugar", ""),
                 "descripcion": x.get("descripcion") or ev["descripcion"]}
        try:
            guardar(nuevo, x.get("creado_por", ""), x["id"])
            return "cambio"
        except ErrorAgenda:
            return "igual"
    return ""


def cargar_hitos_base(autor: str, anio: int | None = None) -> tuple[int, int]:
    """Idempotente: carga los hitos fijos del año (y del siguiente si el del año ya pasó). (nuevos, existentes)."""
    hoy_ = hoy()
    nuevos = existentes = 0
    for titulo, ini, fin, lugar, desc in HITOS_BASE:
        a = anio or hoy_.year
        if not anio and dt.date.fromisoformat(f"{a}-{ini}") < hoy_:
            a += 1
        datos = {"titulo": titulo, "categoria": "Eventos Relevantes del Año", "fecha_inicio": f"{a}-{ini}",
                 "fecha_fin": f"{a}-{fin}" if fin else "", "lugar": lugar, "descripcion": f"{desc} {AVISO_ESTIMADA}",
                 "relevancia": "Radar / Seguimiento", "es_anual_fijo": True, "fuente": "Calendario Base"}
        if [x for x in listar(f"{a}-01-01", f"{a}-12-31") if _norm(x["titulo"]) == _norm(titulo)]:
            existentes += 1
            continue
        _, es_nuevo = guardar(datos, autor)
        nuevos += es_nuevo
        existentes += not es_nuevo
    return nuevos, existentes


# ---------------------------------------------------------------- extracción de eventos (IA con respaldo local)

SISTEMA_IA = """Sos el editor de agenda de Ámbito Financiero (Argentina). Del texto que te pasan, extraé SOLO eventos \
FUTUROS con fecha concreta (posterior a {hoy}) que sirvan a la redacción: cumbres, elecciones, sesiones del Congreso, \
actos políticos, reuniones del BCRA o la Fed, licitaciones del Tesoro, publicación de datos del INDEC, vencimientos, \
balances, ferias, congresos y grandes eventos empresariales.
Reglas:
- No inventes: si el texto no da el día exacto, no lo incluyas. Si da solo el día y el mes, el año es el próximo en que \
cae esa fecha a partir de hoy.
- Categoría (una de cuatro): «Eventos Relevantes del Año» (UIA, Feria del Libro, IDEA, Expoagro, Argentina Week, AmCham, \
grandes eventos fijos), «Política Internacional», «Política Nacional», «Economía y Finanzas».
- Título corto y periodístico, sin fecha adentro. Descripción: una oración con por qué importa.
- Relevancia: Alta si mueve la agenda del día, Media si es de seguimiento, «Radar / Seguimiento» si es tentativo.
- Lugar: la sede o ciudad si el texto la dice; si no, vacío. Hora: HH:MM solo si el texto la dice.
- Si no hay eventos, devolvé la lista vacía."""

MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
         "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12}
_FECHA_TXT = re.compile(r"\b(\d{1,2})\s+de\s+(" + "|".join(MESES) + r")(?:\s+(?:de|del)\s+(\d{4}))?", re.I)
_FECHA_NUM = re.compile(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b")
_PISTAS = (
    ("Economía y Finanzas", ("bcra", "banco central", "tesoro", "licitaci", "indec", "inflaci", "ipc", "fed ",
                             "reserva federal", "tasa", "vencimiento", "balance", "bono", "dólar", "deuda", "fmi")),
    ("Política Internacional", ("cumbre", "g20", "onu", "elecciones en", "presidente de", "trump", "brasil",
                                "chile", "uruguay", "estados unidos", "europa", "china", "visita oficial")),
    ("Política Nacional", ("congreso", "senado", "diputados", "sesión", "libertad avanza", "milei", "peronismo",
                           "cierre de listas", "elecciones", "gobernador", "ministro")),
    ("Eventos Relevantes del Año", ("uia", "feria del libro", "idea", "expoagro", "argentina week", "amcham")),
)


def _categoria_local(texto: str) -> str:
    t = " " + _norm(texto) + " "
    for cat, pistas in _PISTAS:
        if any(_norm(p) in t for p in pistas):
            return cat
    return "Política Nacional"


def _fechas_en(texto: str) -> list[str]:
    """Fechas futuras escritas en el texto («15 de marzo», «15/3», «15/03/2027»)."""
    hoy_ = hoy()
    out = []
    for m in _FECHA_TXT.finditer(texto):
        d, mes, anio = int(m.group(1)), MESES[m.group(2).lower()], m.group(3)
        out.append((d, mes, int(anio) if anio else None))
    for m in _FECHA_NUM.finditer(texto):
        d, mes, anio = int(m.group(1)), int(m.group(2)), m.group(3)
        if anio:
            anio = int(anio) + (2000 if len(anio) == 2 else 0)
        out.append((d, mes, anio))
    fechas = []
    for d, mes, anio in out:
        try:
            f = dt.date(anio or hoy_.year, mes, d)
            if not anio and f < hoy_:
                f = dt.date(hoy_.year + 1, mes, d)
        except ValueError:
            continue
        if hoy_ <= f <= hoy_ + dt.timedelta(days=550):
            fechas.append(f.isoformat())
    return list(dict.fromkeys(fechas))


def extraer_local(texto: str) -> list[dict]:
    """Respaldo sin IA: cada línea u oración con una fecha futura explícita se vuelve un evento a revisar."""
    eventos = []
    for frase in re.split(r"(?<=[.!?])\s+|\n+", texto or ""):
        frase = " ".join(frase.split())
        fechas = _fechas_en(frase)
        if not fechas or len(frase) < 8:
            continue
        previa = r"(?:\s*\b(?:el|del|para el|desde el|a partir del|hasta el)\b)?\s*"
        titulo = re.sub(previa + _FECHA_TXT.pattern, " ", frase, flags=re.I)
        titulo = re.sub(previa + _FECHA_NUM.pattern, " ", titulo, flags=re.I)
        titulo = re.sub(r"\s*\b(?:a las\s*)?([01]?\d|2[0-3])[:.][0-5]\d\s*(?:h|hs)?\b|\s*a las \d{1,2}\s*hs?\b", " ", titulo)
        titulo = re.sub(r"^[\s\-–•:,]+|[\s\-–•:,.]+$", "", " ".join(titulo.split()))
        hora = re.search(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\s*(?:h|hs)?\b", frase)
        hora_txt = f"{int(hora.group(1)):02d}:{hora.group(2)}" if hora else ""
        if not hora and (h2 := re.search(r"\ba las (\d{1,2})\s*(?:h|hs)\b", frase)) and int(h2.group(1)) < 24:
            hora_txt = f"{int(h2.group(1)):02d}:00"
        eventos.append({"titulo": (titulo or frase)[:120], "categoria": _categoria_local(frase),
                        "fecha_inicio": fechas[0], "hora_inicio": hora_txt,
                        "fecha_fin": "", "lugar": "", "descripcion": frase[:300], "relevancia": "Radar / Seguimiento"})
    return eventos


def _corregir_anio(ev: dict, texto: str) -> dict:
    """Si la IA puso un año que el texto no menciona, la fecha pasa a la próxima vez que cae ese día y mes."""
    f = dt.date.fromisoformat(ev["fecha_inicio"])
    if str(f.year) in texto:
        return ev
    hoy_ = hoy()
    try:
        prox = f.replace(year=hoy_.year)
        if prox < hoy_:
            prox = prox.replace(year=hoy_.year + 1)
    except ValueError:  # 29 de febrero
        return ev
    if prox != f:
        corrimiento = prox - f
        ev = {**ev, "fecha_inicio": prox.isoformat()}
        if ev.get("fecha_fin"):
            ev["fecha_fin"] = (dt.date.fromisoformat(ev["fecha_fin"]) + corrimiento).isoformat()
    return ev


def extraer_eventos(texto: str, on_espera=None) -> tuple[list[dict], str, bool]:
    """Texto libre → eventos. Devuelve (eventos, motor, respaldo_local). Pasa por la cascada central de IA."""
    from services import ai_client

    texto = (texto or "").strip()[:24000]
    if not texto:
        return [], "", False
    try:
        datos, motor = ai_client.pedir_json(SISTEMA_IA.format(hoy=hoy().isoformat()), texto, ESQUEMA_IA,
                                            perfil="redaccion", max_tokens=6000, thinking=0, on_espera=on_espera)
        eventos = []
        for e in datos.get("eventos") or []:
            try:
                ev = limpiar({**e, "fuente": "Carga IA"})
            except ErrorAgenda:
                continue
            ev = _corregir_anio(ev, texto)
            if ev["fecha_inicio"] >= hoy().isoformat():
                eventos.append(ev)
        return eventos, motor, False
    except ai_client.MotorNoDisponible:
        ai_client.anotar_respaldo(3, "lector local de fechas")
        return extraer_local(texto), "lector local", True


# ---------------------------------------------------------------- radar programado (00:00, 07:00 y 12:00 ART)

def _reclamar(ciclo_key: str) -> bool:
    """Candado idempotente: True solo para el primero que reclama ese turno."""
    if _base() is None:
        with _candado:
            reg = _leer_json(LOG_LOCAL, [])
            if any(r["ciclo_key"] == ciclo_key for r in reg):
                return False
            reg.append({"ciclo_key": ciclo_key, "ejecutado_en": ahora().isoformat(), "eventos_nuevos": 0,
                        "proveedor_usado": "", "estado": "En curso"})
            _escribir_json(LOG_LOCAL, reg[-200:])
            return True

    def _hacer(cur):
        cur.execute("INSERT INTO agenda_sync_log (ciclo_key, estado) VALUES (%s, 'En curso') "
                    "ON CONFLICT (ciclo_key) DO NOTHING RETURNING id", (ciclo_key,))
        return cur.fetchone() is not None
    return _con_tablas(_hacer)


def _cerrar(ciclo_key: str, nuevos: int, proveedor: str, estado: str) -> None:
    if _base() is None:
        with _candado:
            reg = _leer_json(LOG_LOCAL, [])
            for r in reg:
                if r["ciclo_key"] == ciclo_key:
                    r.update(ejecutado_en=ahora().isoformat(), eventos_nuevos=nuevos, proveedor_usado=proveedor,
                             estado=estado)
            _escribir_json(LOG_LOCAL, reg)
        return
    _con_tablas(lambda cur: cur.execute(
        "UPDATE agenda_sync_log SET ejecutado_en = NOW(), eventos_nuevos = %s, proveedor_usado = %s, estado = %s "
        "WHERE ciclo_key = %s", (nuevos, proveedor[:80], estado, ciclo_key)))


def historial(n: int = 10) -> list[dict]:
    """Últimos turnos del radar, el más reciente primero."""
    if _base() is None:
        reg = _leer_json(LOG_LOCAL, [])
        return sorted(reg, key=lambda r: r.get("ejecutado_en", ""), reverse=True)[:n]

    def _leer(cur):
        cur.execute("SELECT ciclo_key, ejecutado_en, eventos_nuevos, coalesce(proveedor_usado,''), coalesce(estado,'') "
                    "FROM agenda_sync_log ORDER BY ejecutado_en DESC LIMIT %s", (n,))
        return [{"ciclo_key": a, "ejecutado_en": b.isoformat() if b else "", "eventos_nuevos": c,
                 "proveedor_usado": d, "estado": e} for a, b, c, d, e in cur.fetchall()]
    return _con_tablas(_leer)


RSS_RADAR = ("home", "economia", "politica", "finanzas", "mundo", "negocios")
_SENALES = re.compile(r"\b(\d{1,2} de (?:" + "|".join(MESES) + r")|\d{1,2}/\d{1,2}|pr[oó]xim[oa]s?|mañana|"
                      r"esta semana|la semana que viene|cumbre|sesi[oó]n|sesionar|licitaci[oó]n|vencimiento|"
                      r"elecci[oó]n|elecciones|reuni[oó]n|congreso|feria|coloquio|foro|conferencia|publicar[aá]|"
                      r"anunciar[aá]|viajar[aá]|visita|tratar[aá]|debatir[aá]|votar[aá]|decidir[aá]|fed|copom|"
                      r"directorio|indec|ipc|balance)\b", re.I)


def _fuentes_radar(maximo: int = 80) -> str:
    """Titulares y bajadas recientes de las secciones de ámbito.com (RSS) que traen señales de agenda (fechas,
    sesiones, licitaciones, cumbres…). Se acota para no pasar el tope por pedido de los motores de respaldo."""
    try:
        from services import ambito_fetcher as af
    except Exception:  # noqa: BLE001
        return ""
    vistos, candidatas = set(), []
    for seccion in RSS_RADAR:
        try:
            estado, cuerpo = af._pedir(f"https://www.ambito.com/rss/pages/{seccion}.xml")
            if estado >= 400:
                continue
            notas = af._parsear_rss(cuerpo, 150)
        except Exception as error:  # noqa: BLE001
            log.warning("agenda: no se pudo leer el RSS de %s (%s)", seccion, error)
            continue
        for n in notas:
            if n["url"] in vistos:
                continue
            vistos.add(n["url"])
            texto = f"{n['titulo']}. {n.get('bajada', '')[:220]}"
            if _SENALES.search(texto):
                candidatas.append((n.get("fecha") or "", f"- [{n.get('seccion') or seccion}] {texto}"))
    candidatas.sort(reverse=True)  # las más nuevas primero
    return "\n".join(t for _, t in candidatas[:maximo])


def actualizar_agenda_automatica(forzar: bool = False, fuente_texto: str | None = None, clave: str = "") -> dict:
    """Corre un turno del radar. Sin `forzar`, solo si el turno vigente (00:00, 07:00 o 12:00 ART) no corrió todavía.
    Devuelve {"corrio", "ciclo_key", "nuevos", "actualizados", "proveedor", "estado"}."""
    ciclo_key, _ = ciclo_vigente()
    if forzar:
        ciclo_key = f"{ahora():%Y-%m-%d_%H:%M:%S}_manual"
    elif clave:
        ciclo_key = clave
    try:
        if not _reclamar(ciclo_key):
            return {"corrio": False, "ciclo_key": ciclo_key, "estado": "ya hecho"}
    except Exception as error:  # noqa: BLE001 - sin base no hay candado: no se corre para no duplicar
        log.warning("agenda: no se pudo reclamar el turno %s (%s)", ciclo_key, error)
        return {"corrio": False, "ciclo_key": ciclo_key, "estado": "Error"}
    nuevos = actualizados = 0
    proveedor, estado = "", "OK"
    try:
        texto = fuente_texto if fuente_texto is not None else _fuentes_radar()
        if texto.strip():
            eventos, proveedor, local = extraer_eventos(texto)
            estado = "Respaldo" if local or proveedor not in ("", _motor_principal()) else "OK"
            for ev in eventos:
                ev["fuente"] = "Radar Automático"
                try:
                    if movido := mover_si_cambio(ev):
                        actualizados += movido == "cambio"
                        continue
                    _, es_nuevo = guardar(ev, "Radar automático")
                    nuevos += es_nuevo
                except ErrorAgenda:
                    continue
        else:
            proveedor, estado = "sin fuentes", "Respaldo"
    except Exception as error:  # noqa: BLE001 - el turno queda registrado como error, la app sigue
        log.exception("agenda: falló el turno %s", ciclo_key)
        estado, proveedor = "Error", f"{type(error).__name__}"
    try:
        _cerrar(ciclo_key, nuevos, proveedor or "-", estado)
    except Exception:  # noqa: BLE001
        log.exception("agenda: no se pudo cerrar el registro del turno")
    log.info("agenda: turno %s · %s nuevos · %s actualizados · %s (%s)", ciclo_key, nuevos, actualizados,
             proveedor, estado)
    return {"corrio": True, "ciclo_key": ciclo_key, "nuevos": nuevos, "actualizados": actualizados,
            "proveedor": proveedor, "estado": estado}


def _motor_principal() -> str:
    from services import ai_client

    return ai_client._escalones("redaccion")[0][1]


def sembrar_eventos_agenda_completos(autor: str = "Calendario base") -> tuple[int, int]:
    """Idempotente: carga los hitos anuales y la semilla de diciembre 2026 + 2027 sin duplicar (mismo título en el
    mismo año). No pisa nada que ya exista. Saltea lo que ya pasó. Devuelve (nuevos, existentes)."""
    nuevos, existentes = cargar_hitos_base(autor)
    hoy_ = hoy()
    ya = {(_norm(x["titulo"]), x["fecha_inicio"][:4]) for x in listar(f"{hoy_.year}-01-01", f"{hoy_.year + 2}-12-31")}
    for titulo, cat, ini, fin, lugar, desc, fija in SEMILLA:
        if (fin or ini) < hoy_.isoformat():
            continue
        if (_norm(titulo), ini[:4]) in ya:
            existentes += 1
            continue
        datos = {"titulo": titulo, "categoria": cat, "fecha_inicio": ini, "fecha_fin": fin, "lugar": lugar,
                 "descripcion": desc if fija else f"{desc} {AVISO_CONFIRMAR}",
                 "relevancia": "Alta" if fija else "Radar / Seguimiento", "es_anual_fijo": False,
                 "fuente": "Calendario Base"}
        try:
            _, es_nuevo = guardar(datos, autor)
        except ErrorAgenda:
            continue
        nuevos += es_nuevo
        existentes += not es_nuevo
    return nuevos, existentes


def arranque_inicial() -> dict | None:
    """Cero pantalla vacía: si la agenda no tiene eventos próximos o el radar nunca corrió, carga los hitos anuales y
    hace un primer barrido real desde hoy. Idempotente por día (ciclo «AAAA-MM-DD_inicial»)."""
    try:
        nuevos, _ = sembrar_eventos_agenda_completos()
        if nuevos:
            log.info("agenda: semilla, %s eventos base cargados", nuevos)
    except Exception:  # noqa: BLE001
        log.exception("agenda: no se pudo cargar la semilla")
    try:
        vacia = len(listar(hoy().isoformat())) < 3
        nunca = not historial(1)
    except Exception:  # noqa: BLE001
        log.exception("agenda: no se pudo revisar el estado inicial")
        return None
    if not (vacia or nunca):
        return None
    return actualizar_agenda_automatica(clave=f"{hoy():%Y-%m-%d}_inicial")


_hilo_iniciado = False
_hilo_candado = threading.Lock()


def iniciar_programador() -> bool:
    """Un solo hilo por proceso: al arrancar recupera el turno pendiente y después se despierta a las 00:00, 07:00 y 12:00 ART.
    Devuelve True si lo inició ahora."""
    global _hilo_iniciado
    with _hilo_candado:
        if _hilo_iniciado:
            return False
        _hilo_iniciado = True

    def _vuelta():
        time.sleep(20)  # deja terminar el arranque del servidor
        try:
            arranque_inicial()
        except Exception:  # noqa: BLE001
            log.exception("agenda: falló el arranque inicial")
        while True:
            try:
                actualizar_agenda_automatica()
            except Exception:  # noqa: BLE001
                log.exception("agenda: error en el programador")
            espera = (proximo_ciclo() - ahora()).total_seconds() + 5
            time.sleep(max(60.0, min(espera, 6 * 3600)))  # se revisa al menos cada 6 h por si el reloj saltó

    threading.Thread(target=_vuelta, daemon=True, name="agenda-radar").start()
    return True


def recuperar_pendiente_en_segundo_plano() -> None:
    """Al abrir la app: si el turno vigente no corrió (contenedor dormido), lo corre sin demorar la página."""
    threading.Thread(target=lambda: _seguro(actualizar_agenda_automatica), daemon=True,
                     name="agenda-recuperar").start()


def _seguro(f):
    try:
        f()
    except Exception:  # noqa: BLE001
        log.exception("agenda: la recuperación del turno falló")


# ---------------------------------------------------------------- Google Calendar e iCalendar

def _secreto() -> str:
    return os.getenv("AGENDA_ICS_SECRET", "") or os.getenv("SESSION_SECRET", "") or os.getenv("APP_PASSWORD", "") \
        or "ambito-agenda-local"


def token_ics(calendario: str) -> str:
    return hmac.new(_secreto().encode(), f"agenda-ics:{calendario}".encode(), hashlib.sha256).hexdigest()[:24]


def token_cron_valido(token: str) -> bool:
    esperado = os.getenv("AGENDA_CRON_TOKEN", "").strip()
    return bool(esperado) and hmac.compare_digest(esperado, (token or "").strip())


SLUGS = {"todos": "Todos los calendarios", "relevantes": "Eventos Relevantes del Año",
         "internacional": "Política Internacional", "nacional": "Política Nacional", "economia": "Economía y Finanzas"}


def _fin(fecha: str, hora: str) -> dt.datetime:
    """Fin de un evento con hora: una hora después del inicio, en el último día (cruza la medianoche si hace falta)."""
    return dt.datetime.fromisoformat(f"{fecha}T{hora}") + dt.timedelta(hours=1)


def link_google(ev: dict) -> str:
    """Botón «Agregar a Google Calendar»: plantilla precargada con zona horaria de Buenos Aires."""
    f = ev["fecha_inicio"].replace("-", "")
    if ev.get("hora_inicio"):
        h = ev["hora_inicio"].replace(":", "")
        fin = _fin(ev.get("fecha_fin") or ev["fecha_inicio"], ev["hora_inicio"])
        fechas = f"{f}T{h}00/{fin:%Y%m%dT%H%M%S}"
    else:
        fin = dt.date.fromisoformat(ev.get("fecha_fin") or ev["fecha_inicio"]) + dt.timedelta(days=1)
        fechas = f"{f}/{fin:%Y%m%d}"
    detalle = ev.get("descripcion") or ""
    detalle = f"{detalle}\n\nCalendario: {ev['categoria']} · Relevancia: {ev.get('relevancia', '')}\nAgenda de Ámbito"
    q = {"action": "TEMPLATE", "text": ev["titulo"], "dates": fechas, "details": detalle.strip(),
         "location": ev.get("lugar") or "", "ctz": "America/Argentina/Buenos_Aires"}
    plantilla = "https://calendar.google.com/calendar/render?" + urlencode(q)
    # Pasa por el ingreso de Google: con sesión abierta redirige directo (passive); sin sesión pide entrar y después
    # abre el evento precargado. El enlace directo a /render, sin sesión, cae en la página comercial y pierde los datos.
    return "https://accounts.google.com/ServiceLogin?" + urlencode(
        {"service": "cl", "passive": "1209600", "continue": plantilla, "followup": plantilla})


def ics(calendario: str = "Todos los calendarios") -> str:
    """iCalendar estándar (Google Calendar, Apple Calendar, Outlook) con los eventos desde hace 30 días."""
    def e(t: str) -> str:
        t = (t or "").replace("\r\n", "\n").replace("\r", "\n")
        return t.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    def doblar(linea: str) -> list[str]:  # RFC 5545: líneas de hasta 75 bytes
        partes, actual = [], ""
        for c in linea:
            if len((actual + c).encode("utf-8")) > 73:
                partes.append(actual)
                actual = " " + c
            else:
                actual += c
        return partes + [actual]

    sello = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    nombre = "Ámbito · Agenda" if calendario == "Todos los calendarios" else f"Ámbito · {calendario}"
    lineas = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Ambito//Agenda//ES", "CALSCALE:GREGORIAN",
              "METHOD:PUBLISH", f"X-WR-CALNAME:{e(nombre)}", "X-WR-TIMEZONE:America/Argentina/Buenos_Aires",
              "REFRESH-INTERVAL;VALUE=DURATION:PT12H", "X-PUBLISHED-TTL:PT12H",
              "BEGIN:VTIMEZONE", "TZID:America/Argentina/Buenos_Aires", "BEGIN:STANDARD", "DTSTART:19700101T000000",
              "TZOFFSETFROM:-0300", "TZOFFSETTO:-0300", "TZNAME:-03", "END:STANDARD", "END:VTIMEZONE"]
    desde = (hoy() - dt.timedelta(days=30)).isoformat()
    for x in listar(desde):
        if calendario != "Todos los calendarios" and x["categoria"] != calendario:
            continue
        f = x["fecha_inicio"].replace("-", "")
        ev = ["BEGIN:VEVENT", f"UID:ambito-agenda-{x['id']}@ambito.com", f"DTSTAMP:{sello}"]
        if x.get("hora_inicio"):
            fin = _fin(x.get("fecha_fin") or x["fecha_inicio"], x["hora_inicio"])
            ev += [f"DTSTART;TZID=America/Argentina/Buenos_Aires:{f}T{x['hora_inicio'].replace(':', '')}00",
                   f"DTEND;TZID=America/Argentina/Buenos_Aires:{fin:%Y%m%dT%H%M%S}"]
        else:
            fin = dt.date.fromisoformat(x.get("fecha_fin") or x["fecha_inicio"]) + dt.timedelta(days=1)
            ev += [f"DTSTART;VALUE=DATE:{f}", f"DTEND;VALUE=DATE:{fin:%Y%m%d}"]
        ev += [f"SUMMARY:{e(x['titulo'])}", f"CATEGORIES:{e(x['categoria'])}"]
        if x.get("lugar"):
            ev.append(f"LOCATION:{e(x['lugar'])}")
        desc = "\n".join(t for t in (x.get("descripcion") or "", f"Relevancia: {x.get('relevancia', '')}") if t)
        ev += [f"DESCRIPTION:{e(desc)}", "END:VEVENT"]
        lineas += ev
    lineas.append("END:VCALENDAR")
    salida = []
    for linea in lineas:
        salida += doblar(linea)
    return "\r\n".join(salida) + "\r\n"
