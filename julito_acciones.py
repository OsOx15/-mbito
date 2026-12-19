"""
Julito ejecutor: las acciones reales que puede hacer desde el chat sobre Agenda, Planilla y Oráculo.

El modelo (cliente central services/ai_client.py, perfil «chat») decide la intención y completa los campos; acá se
valida todo, se revisan los permisos de la persona y se ejecuta con las mismas funciones que usan las pantallas
(services/agenda_editorial.py, planilla/datos.py, services/oraculo.py). Nada escribe directo en la base.

- Crear, consultar, analizar y cambiar estados o fechas: se hace en el momento y se devuelve qué se hizo.
- Borrar: nunca directo. Se devuelve un pedido de confirmación y recién se borra con «Confirmar eliminación».
- Si la IA no responde, interpretar_local() entiende los pedidos más comunes con reglas (respaldo local).
"""
from __future__ import annotations

import datetime as dt
import difflib
import logging
import re
import unicodedata

TIPOS = ["agenda_crear", "agenda_editar", "agenda_consultar", "agenda_radar", "agenda_eliminar",
         "pieza_crear", "pieza_actualizar", "pieza_consultar", "pieza_eliminar", "oraculo_evaluar", "marfeel_benchmark"]
ESTADOS = {1: "En edición", 2: "En revisión", 3: "Aprobado", 4: "Publicado"}
AREAS = {"audiovisual": "Audiovisual", "redes": "Redes", "redaccion": "Redacción"}
RUTA_DE = {"agenda": "agenda", "pieza": "planilla", "oraculo": "cerebro", "marfeel": "cerebro"}
NOMBRE_SECCION = {"agenda": "Agenda", "planilla": "Planillas", "cerebro": "Cerebro Editorial"}
DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
_T = {"type": "string"}


def propiedades() -> dict:
    """Campos que el modelo completa para estas acciones (se suman al esquema de Julito)."""
    from services import agenda_editorial as ae
    from services import oraculo

    return {
        "buscar": _T, "titulo": _T, "fecha": _T, "fecha_fin": _T, "hora": _T, "lugar": _T, "descripcion": _T,
        "categoria": {"type": "string", "enum": [""] + list(ae.CATEGORIAS)},
        "desde": _T, "hasta": _T, "formato": _T, "responsable": _T,
        "estado": {"type": "string", "enum": [""] + list(ESTADOS.values())},
        "modo_responsables": {"type": "string", "enum": ["", "reemplazar", "sumar", "quitar"]},
        "fecha_entrega": _T, "fecha_publicacion": _T,
        "area": {"type": "string", "enum": [""] + list(AREAS)},
        "canal": {"type": "string", "enum": [""] + list(oraculo.CANALES)},
        "url": _T, "texto_pieza": _T,
    }


INSTRUCCIONES = """
ACCIONES REALES (ejecutás de verdad sobre la base del equipo; respetá lo que diga CONTEXTO DE LA APP)
Fechas siempre en YYYY-MM-DD y horas en HH:MM, resolviendo «hoy», «mañana», «el jueves», «en enero» con la fecha
de hoy del contexto (si un día de la semana ya pasó, es el de la semana que viene). Si falta un dato imprescindible
(título, fecha) no actúes: preguntalo en "respuesta" con tipo "ninguna".
- agenda_crear: agendar un evento. "titulo" (claro, sin la fecha adentro), "fecha", "hora" si la dicen, "lugar",
  "descripcion" breve y "categoria" (uno de los cuatro calendarios; elegí el más lógico si no lo dicen).
- agenda_editar: mover o corregir un evento existente. "buscar" = cómo lo nombró la persona; completá solo lo que
  cambia ("fecha", "hora", "lugar", "titulo", "categoria").
- agenda_consultar: qué hay en la agenda. "desde" y "hasta" (por defecto hoy y 7 días después; «en enero» = todo el
  mes), "categoria" si la piden.
- agenda_radar: actualizar el radar de eventos ahora.
- agenda_eliminar: borrar un evento ("buscar"). Usala apenas lo pidan, sin preguntar vos «¿confirmás?»: el sistema
  muestra el evento con un botón «Confirmar eliminación» y no borra nada hasta que lo toquen.
- pieza_crear: una pieza nueva en la Planilla. "titulo", "formato" en MAYÚSCULAS (PLACA, CARRUSEL, REEL, WEB, CARPETA,
  YOUTUBE, DOCUMENTAL, HISTORIA…), "responsable" en MAYÚSCULAS como figura en el equipo, "fecha_entrega" (entrega de
  material) y "fecha_publicacion" si las dicen, "area" si la dicen.
- pieza_actualizar: cambiar "estado", "responsable", "fecha_entrega" o "fecha_publicacion" de una pieza ("buscar").
  Una pieza puede tener varios responsables: en "responsable" van todos separados por coma («ÁLVARO, BAUTI») y en
  "modo_responsables" «reemplazar» (asignale X e Y), «sumar» (sumá a X, sin sacar a nadie) o «quitar» (sacá a X).
- pieza_consultar: listar piezas por "responsable", "estado" o salida ("fecha_publicacion" = una fecha, o "desde" y
  "hasta"). «¿Qué sale hoy?» = fecha_publicacion de hoy.
- pieza_eliminar: borrar una pieza ("buscar"). Igual que agenda_eliminar: usala directo, el botón pide la
  confirmación.
- oraculo_evaluar: evaluar un título, copy, nota o link. "url" si pegaron un link; si no, "titulo" y "texto_pieza"
  con lo que pegaron; "canal" (Web / Home para títulos de home o notas; Instagram, Reels o X si lo dicen).
- marfeel_benchmark: cómo viene el sitio en Marfeel Compass, qué notas rinden, cuánto lee la audiencia o de dónde llega
  el tráfico (datos reales de los últimos 30 días). No inventes cifras: usá esta acción.
Para redactar (bajadas, títulos SEO, copys para Instagram o X, zócalos de YouTube) no hace falta acción: escribilo
en "respuesta" listo para copiar, con el oficio de la casa.
Si ejecutás una de estas acciones, "respuesta" va vacía: el sistema muestra lo que se hizo. Nunca inventes puntajes,
cifras ni resultados: los da la acción."""


# ---------------------------------------------------------------- utilidades

def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w]+", " ", t).split())  # sin puntuación: «Cap. 1 —» y «cap 1» coinciden


def _fecha(v) -> str:
    v = str(v or "").strip()[:10]
    try:
        return dt.date.fromisoformat(v).isoformat()
    except ValueError:
        return ""


def _hora(v) -> str:
    m = re.match(r"^\s*([01]?\d|2[0-3])(?::([0-5]\d))?", str(v or ""))
    return f"{int(m.group(1)):02d}:{m.group(2) or '00'}" if m else ""


def _fd(iso: str) -> str:
    try:
        d = dt.date.fromisoformat(iso)
    except ValueError:
        return "sin fecha"
    return f"{DIAS[d.weekday()]} {d.day:02d}/{d.month:02d}"


def _mejor(buscado: str, items: list, texto) -> tuple[object | None, list]:
    """El ítem que mejor coincide con lo que nombró la persona, o (None, candidatos) si es ambiguo."""
    q = _norm(buscado)
    if not q:
        return None, []
    palabras = [p for p in q.split() if len(p) > 2 or p.isdigit()] or q.split()  # los números distinguen capítulos
    puntajes = []
    for it in items:
        t = _norm(texto(it))
        dentro = sum(p in t for p in palabras) / len(palabras)
        parecido = difflib.SequenceMatcher(None, q, t).ratio()
        puntajes.append((dentro * 0.7 + parecido * 0.3 + (0.5 if q in t else 0), it))
    puntajes.sort(key=lambda x: -x[0])
    if not puntajes or puntajes[0][0] < 0.45:
        return None, []
    if len(puntajes) > 1 and puntajes[1][0] > puntajes[0][0] - 0.03 and q not in _norm(texto(puntajes[0][1])):
        return None, [p[1] for p in puntajes[:4] if p[0] >= puntajes[0][0] - 0.1]
    return puntajes[0][1], []


def _sin_permiso(seccion: str) -> dict:
    return {"hecho": f"No tenés habilitada la sección {NOMBRE_SECCION.get(seccion, seccion)}: pedile acceso a un "
                     "admin desde el Panel Admin.", "error": True}


def _autor(u: dict | None) -> str:
    u = u or {}
    return str(u.get("nombre") or u.get("email") or "")


# ---------------------------------------------------------------- contexto

def contexto(usuario: dict | None, paginas: dict) -> str:
    """Lo que el modelo necesita para actuar: la fecha de hoy, qué puede hacer esta persona y los nombres válidos."""
    from services import agenda_editorial as ae
    from services import auth_manager as am

    hoy = ae.hoy()
    partes = [f"Hoy es {['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo'][hoy.weekday()]} "
              f"{hoy.isoformat()} (hora de Buenos Aires: {ae.ahora():%H:%M})."]
    secciones = [NOMBRE_SECCION[r] for r in ("agenda", "planilla", "cerebro") if r in paginas]
    partes.append("Secciones donde esta persona puede ejecutar acciones: " + (", ".join(secciones) or "ninguna") + ".")
    if "agenda" in paginas:
        partes.append("Calendarios de la Agenda: " + "; ".join(ae.CATEGORIAS) + ". "
                      + ("Es Agenda Manager: puede editar y borrar cualquier evento." if am.es_agenda_manager(usuario)
                         else "Puede editar y borrar solo los eventos que cargó."))
    if "planilla" in paginas:
        try:
            from planilla import datos as pl

            _, d = pl.leer()
            d = d or {}
            eds = d.get("eds") or sorted({n for p in d.get("D", []) for n in pl.parsear_responsables(p.get("ed"))})
            fos = sorted({p.get("f") for p in d.get("D", []) if p.get("f")})
            partes.append(f"Equipo de la Planilla: {', '.join(eds) or 'sin cargar'}. Formatos en uso: {', '.join(fos)}. "
                          f"Estados: {', '.join(ESTADOS.values())}.")
        except Exception:
            logging.info("Julito: no se pudo leer la planilla para el contexto", exc_info=True)
    return "\n".join(partes)


# ---------------------------------------------------------------- Agenda

def _eventos() -> list[dict]:
    from services import agenda_editorial as ae

    hoy = ae.hoy()
    return ae.listar((hoy - dt.timedelta(days=60)).isoformat(), (hoy + dt.timedelta(days=500)).isoformat())


def _linea_evento(e: dict) -> str:
    hora = f" {e['hora_inicio']}" if e.get("hora_inicio") else ""
    lugar = f" — {e['lugar']}" if e.get("lugar") else ""
    return f"• {_fd(e['fecha_inicio'])}{hora} · **{e['titulo']}**{lugar}"


def _puede_editar_evento(ev: dict, u: dict | None) -> bool:
    from services import auth_manager as am

    if not u:
        return False
    if am.es_agenda_manager(u):
        return True
    quien = {str(u.get("nombre") or "").strip().lower(), str(u.get("email") or "").strip().lower()} - {""}
    return str(ev.get("creado_por") or "").strip().lower() in quien


def _buscar_evento(a: dict) -> tuple[dict | None, dict | None]:
    ev, dudas = _mejor(a.get("buscar") or a.get("titulo") or "", _eventos(), lambda e: e["titulo"])
    if ev:
        return ev, None
    if dudas:
        return None, {"hecho": "Encontré varios parecidos, decime cuál:\n" + "\n".join(_linea_evento(e) for e in dudas),
                      "error": True}
    return None, {"hecho": f"No encontré en la Agenda un evento que se llame «{a.get('buscar', '')}».", "error": True}


def _agenda_crear(a: dict, u: dict | None) -> dict:
    from services import agenda_editorial as ae

    fecha = _fecha(a.get("fecha"))
    if not (a.get("titulo") or "").strip() or not fecha:
        return {"hecho": "Para agendarlo necesito el título y la fecha.", "error": True}
    categoria = a.get("categoria") if a.get("categoria") in ae.CATEGORIAS else ae._categoria_local(
        f"{a.get('titulo', '')} {a.get('descripcion', '')}")
    datos = {"titulo": a["titulo"], "categoria": categoria, "fecha_inicio": fecha, "hora_inicio": _hora(a.get("hora")),
             "fecha_fin": _fecha(a.get("fecha_fin")), "lugar": a.get("lugar", ""),
             "descripcion": a.get("descripcion", ""), "relevancia": "Alta", "fuente": "Manual"}
    id_, nuevo = ae.guardar(datos, _autor(u))
    ev = ae._uno(id_)
    texto = (f"Listo, lo agendé en {categoria}:" if nuevo else "Ya estaba agendado ese día (no lo dupliqué):")
    return {"hecho": f"{texto}\n{_linea_evento(ev)}", "ir": "agenda", "foco": id_,
            "link": ("Agregar a Google Calendar", ae.link_google(ev))}


def _agenda_editar(a: dict, u: dict | None) -> dict:
    from services import agenda_editorial as ae

    ev, error = _buscar_evento(a)
    if error:
        return error
    if not _puede_editar_evento(ev, u):
        return {"hecho": f"«{ev['titulo']}» lo cargó otra persona: solo quien lo cargó o un Agenda Manager puede "
                         "cambiarlo.", "error": True}
    cambios = []
    fecha = _fecha(a.get("fecha"))
    if fecha and fecha != ev["fecha_inicio"]:
        ev = ae.mover_fecha(ev["id"], fecha)  # corre también la fecha de fin
        cambios.append(f"la pasé al {_fd(fecha)}")
    resto = {}
    if _hora(a.get("hora")) and _hora(a.get("hora")) != ev.get("hora_inicio"):
        resto["hora_inicio"] = _hora(a["hora"])
        cambios.append(f"hora {resto['hora_inicio']}")
    for campo, nombre in (("lugar", "sede"), ("titulo", "título"), ("descripcion", "descripción")):
        if (a.get(campo) or "").strip() and a[campo].strip() != ev.get(campo) and not (campo == "titulo" and
                                                                                   _norm(a[campo]) in _norm(ev["titulo"])):
            resto[campo] = a[campo].strip()
            cambios.append(f"{nombre}: {resto[campo]}")
    if a.get("categoria") in ae.CATEGORIAS and a["categoria"] != ev["categoria"]:
        resto["categoria"] = a["categoria"]
        cambios.append(f"calendario: {a['categoria']}")
    if resto:
        ae.guardar({**ev, **resto, "fuente": ev.get("fuente") or "Manual"}, ev.get("creado_por", ""), ev["id"])
        ev = ae._uno(ev["id"])
    if not cambios:
        return {"hecho": f"No vi qué cambiar en «{ev['titulo']}»: decime la nueva fecha, hora o sede.", "error": True}
    return {"hecho": f"Listo, en «{ev['titulo']}»: {', '.join(cambios)}.\n{_linea_evento(ev)}", "ir": "agenda",
            "foco": ev["id"], "link": ("Agregar a Google Calendar", ae.link_google(ev))}


def _agenda_consultar(a: dict, u: dict | None) -> dict:
    from services import agenda_editorial as ae

    hoy = ae.hoy()
    desde = _fecha(a.get("desde")) or hoy.isoformat()
    hasta = _fecha(a.get("hasta")) or (dt.date.fromisoformat(desde) + dt.timedelta(days=7)).isoformat()
    evs = ae.listar(desde, hasta)
    if a.get("categoria") in ae.CATEGORIAS:
        evs = [e for e in evs if e["categoria"] == a["categoria"]]
    rango = f"entre el {_fd(desde)} y el {_fd(hasta)}"
    if not evs:
        return {"hecho": f"No hay eventos {rango}.", "ir": "agenda"}
    altas = [e for e in evs if e.get("relevancia") == "Alta"]
    lineas = "\n".join(_linea_evento(e) for e in evs[:12])
    extra = f"\n…y {len(evs) - 12} más en la Agenda." if len(evs) > 12 else ""
    return {"hecho": f"{len(evs)} eventos {rango} ({len(altas)} de relevancia alta):\n{lineas}{extra}", "ir": "agenda"}


def _agenda_radar(a: dict, u: dict | None) -> dict:
    from services import agenda_editorial as ae

    r = ae.actualizar_agenda_automatica(forzar=True, fuente_texto=ae._fuentes_radar())
    if r.get("estado") == "Error":
        return {"hecho": "El radar no pudo leer las fuentes ahora. Probá de nuevo en unos minutos.", "error": True}
    n = r.get("eventos_nuevos") or r.get("nuevos") or 0
    return {"hecho": f"Actualicé el radar de la Agenda: {n} eventos nuevos.", "ir": "agenda"}


def _agenda_eliminar(a: dict, u: dict | None) -> dict:
    ev, error = _buscar_evento(a)
    if error:
        return error
    if not _puede_editar_evento(ev, u):
        return {"hecho": f"«{ev['titulo']}» lo cargó otra persona: solo quien lo cargó o un Agenda Manager puede "
                         "borrarlo.", "error": True}
    return {"hecho": f"¿Borro este evento de la Agenda? No se puede deshacer.\n{_linea_evento(ev)}",
            "confirmar": {"tipo": "agenda", "id": ev["id"], "nombre": ev["titulo"]}}


# ---------------------------------------------------------------- Planilla

def _planilla() -> tuple[list[dict], list[str]]:
    from planilla import datos as pl

    _, d = pl.leer(True)
    d = d or {}
    piezas = [p for p in d.get("D", []) if isinstance(p, dict)]
    eds = list(d.get("eds") or sorted({n for p in piezas for n in pl.parsear_responsables(p.get("ed"))}))
    return piezas, eds


def _linea_pieza(p: dict) -> str:
    fechas = []
    if p.get("m"):
        fechas.append(f"entrega {_fd(p['m'])}")
    if p.get("p"):
        fechas.append(f"pub. {_fd(p['p'])}")
    return (f"• [{p.get('f', '')}] **{p.get('t', '')}** — {p.get('ed') or 'sin asignar'} · "
            f"{ESTADOS.get(p.get('st'), 'En edición')}" + (f" · {', '.join(fechas)}" if fechas else ""))


def _uno_responsable(nombre: str, eds: list[str]) -> tuple[str, bool]:
    n = _norm(nombre)
    for e in eds:
        if _norm(e) == n or _norm(e).startswith(n) or n.startswith(_norm(e)):
            return e, True
    return nombre.strip().upper(), False


def _responsables(texto: str, eds: list[str]) -> tuple[list[str], str]:
    """«Álvaro y Bauti» → (["ÁLVARO", "BAUTI"], aviso). Cada nombre se escribe como figura en el equipo; los que no
    están se usan igual y se avisa."""
    partes = [x for x in re.split(r",|;|/|&|\s+y\s+|\s+e\s+", str(texto or ""), flags=re.I) if x.strip()]
    lista, nuevos = [], []
    for x in partes:
        nombre, existe = _uno_responsable(x, eds)
        if nombre not in lista:
            lista.append(nombre)
        if not existe:
            nuevos.append(nombre)
    aviso = (f" ({', '.join(nuevos)} no {'figura' if len(nuevos) == 1 else 'figuran'} en el equipo de la Planilla: "
             "revisalo)") if nuevos else ""
    return lista, aviso


def _responsable(nombre: str, eds: list[str]) -> tuple[str, str]:
    """Para filtros: el primer nombre tal como figura en el equipo."""
    lista, aviso = _responsables(nombre, eds)
    return (lista[0] if lista else ""), aviso


def _buscar_pieza(a: dict, piezas: list[dict]) -> tuple[dict | None, dict | None]:
    activas = [p for p in piezas if not p.get("ar")] or piezas
    p, dudas = _mejor(a.get("buscar") or a.get("titulo") or "", activas, lambda x: f"{x.get('t', '')} {x.get('se', '')}")
    if p:
        return p, None
    if dudas:
        return None, {"hecho": "Encontré varias parecidas, decime cuál:\n" + "\n".join(_linea_pieza(x) for x in dudas),
                      "error": True}
    return None, {"hecho": f"No encontré en la Planilla una pieza que se llame «{a.get('buscar', '')}».", "error": True}


def _pieza_crear(a: dict, u: dict | None) -> dict:
    from planilla import datos as pl

    titulo = " ".join((a.get("titulo") or "").split())
    if not titulo:
        return {"hecho": "Para crear la pieza necesito el título.", "error": True}
    piezas, eds = _planilla()
    formato = (a.get("formato") or "PLACA").strip().upper()[:20]
    area = a.get("area") if a.get("area") in AREAS else ""
    id_ = pl.agregar_pieza(formato, titulo, area=area)
    campos, aviso = {}, ""
    if a.get("responsable"):
        lista, aviso = _responsables(a["responsable"], eds)
        campos["ed"] = pl.formatear_responsables(lista)
    for clave, campo in (("fecha_entrega", "m"), ("fecha_publicacion", "p")):
        if _fecha(a.get(clave)):
            campos[campo] = _fecha(a[clave])
    p = pl.actualizar_pieza(id_, **campos) if campos else {"id": id_, "t": titulo, "f": formato, "st": 1}
    donde = f" en {AREAS[area]}" if area else ""
    return {"hecho": f"Listo, creé la pieza {id_}{donde}{aviso}:\n{_linea_pieza(p)}", "ir": "planilla"}


def _pieza_actualizar(a: dict, u: dict | None) -> dict:
    from planilla import datos as pl

    piezas, eds = _planilla()
    p, error = _buscar_pieza(a, piezas)
    if error:
        return error
    campos, cambios, aviso = {}, [], ""
    estado = next((n for n, nombre in ESTADOS.items() if nombre == a.get("estado")), None)
    if estado and estado != p.get("st"):
        campos["st"] = estado
        cambios.append(f"pasó a {ESTADOS[estado]}")
        from services import agenda_editorial as ae

        hoy = ae.hoy().isoformat()
        if estado == 4 and (not p.get("p") or p["p"] > hoy):  # igual que la planilla: publicada = sale hoy
            campos["p"] = hoy
    if a.get("responsable"):
        pedidos, aviso = _responsables(a["responsable"], eds)
        actuales = pl.parsear_responsables(p.get("ed"))
        modo = a.get("modo_responsables") or "reemplazar"
        if modo == "sumar":
            nuevos = actuales + [x for x in pedidos if x not in actuales]
        elif modo == "quitar":
            nuevos = [x for x in actuales if x not in pedidos]
            aviso = ""
        else:
            nuevos = pedidos
        ed = pl.formatear_responsables(nuevos)
        if ed != pl.formatear_responsables(actuales):
            campos["ed"] = ed
            cambios.append(f"responsables: {ed or 'sin asignar'}")
    for clave, campo, nombre in (("fecha_entrega", "m", "entrega de material"), ("fecha_publicacion", "p", "publicación")):
        f = _fecha(a.get(clave))
        if f and f != p.get(campo):
            campos[campo] = f
            cambios.append(f"{nombre} {_fd(f)}")
    if not campos:
        return {"hecho": f"«{p.get('t')}» ya está así ({ESTADOS.get(p.get('st'))}, {p.get('ed') or 'sin asignar'}).",
                "ir": "planilla"}
    p = pl.actualizar_pieza(p["id"], **campos)
    return {"hecho": f"Listo: «{p.get('t')}» {', '.join(cambios)}{aviso}.\n{_linea_pieza(p)}", "ir": "planilla"}


def _pieza_consultar(a: dict, u: dict | None) -> dict:
    piezas, eds = _planilla()
    lista = [p for p in piezas if not p.get("ar")]
    filtros = []
    if a.get("responsable"):
        from planilla import datos as pl

        ed, _ = _responsable(a["responsable"], eds)
        lista = [p for p in lista if _norm(ed) in [_norm(x) for x in pl.parsear_responsables(p.get("ed"))]]
        filtros.append(ed)
    estado = next((n for n, nombre in ESTADOS.items() if nombre == a.get("estado")), None)
    if estado:
        lista = [p for p in lista if p.get("st") == estado]
        filtros.append(ESTADOS[estado])
    elif a.get("responsable"):
        lista = [p for p in lista if p.get("st", 1) < 4]  # «pendientes»: lo que no salió
        filtros.append("pendientes")
    fp = _fecha(a.get("fecha_publicacion"))
    desde, hasta = _fecha(a.get("desde")), _fecha(a.get("hasta"))
    if fp:
        lista = [p for p in lista if p.get("p") == fp]
        filtros.append(f"salen el {_fd(fp)}")
    elif desde or hasta:
        lista = [p for p in lista if p.get("p") and (not desde or p["p"] >= desde) and (not hasta or p["p"] <= hasta)]
        filtros.append(f"salen entre el {_fd(desde) if desde else 'principio'} y el {_fd(hasta) if hasta else 'final'}")
    lista.sort(key=lambda p: (p.get("p") or p.get("m") or "9999", p.get("t", "")))
    titulo = " · ".join(filtros) or "en curso"
    if not lista:
        return {"hecho": f"No hay piezas ({titulo}).", "ir": "planilla"}
    extra = f"\n…y {len(lista) - 12} más en la Planilla." if len(lista) > 12 else ""
    return {"hecho": f"{len(lista)} piezas ({titulo}):\n" + "\n".join(_linea_pieza(p) for p in lista[:12]) + extra,
            "ir": "planilla"}


def _pieza_eliminar(a: dict, u: dict | None) -> dict:
    piezas, _ = _planilla()
    p, error = _buscar_pieza(a, piezas)
    if error:
        return error
    return {"hecho": f"¿Borro esta pieza de la Planilla? No pasa por Archivo y no se puede deshacer.\n{_linea_pieza(p)}",
            "confirmar": {"tipo": "pieza", "id": p["id"], "nombre": p.get("t", "")}}


# ---------------------------------------------------------------- Oráculo

def _oraculo(a: dict, u: dict | None) -> dict:
    from services import oraculo

    canal = a.get("canal") if a.get("canal") in oraculo.CANALES else "Web / Home"
    titulo, bajada, texto, imagenes, tipo = (a.get("titulo") or "").strip(), "", (a.get("texto_pieza") or "").strip(), [], "nota"
    url = (a.get("url") or "").strip()
    medido, metricas = "", None
    if url:
        from services import extractor_url

        try:  # métricas reales sin gastar cuota: caché del Radar o del ranking; en vivo solo con cupo libre
            from services import marfeel_client

            metricas = marfeel_client.metricas_url(url)
            medido = " ".join(x for x in (marfeel_client.texto_metricas(metricas),
                                          marfeel_client.comparar(metricas) if metricas else "") if x)
        except Exception:
            logging.info("Julito: sin métricas de Marfeel para el link", exc_info=True)

        try:
            nota = extractor_url.extraer(url)
        except Exception as e:
            return {"hecho": f"No pude leer ese link ({e}). Pegame el título y el texto acá y lo evalúo igual.",
                    "error": True}
        titulo, bajada, texto = nota.get("titulo", ""), nota.get("bajada", ""), nota.get("cuerpo", "")
        tipo = f"publicación de {nota['red']}" if nota.get("red") else "nota web"
        try:
            crudo = extractor_url.imagen(nota.get("imagen_url", ""))
            if crudo:
                imagenes.append(oraculo.preparar_imagen(crudo))
        except Exception:
            logging.info("Julito: imagen del link ilegible", exc_info=True)
    if not (titulo or texto):
        return {"hecho": "Pegame el título, el copy o el link que querés que evalúe.", "error": True}
    try:
        r = oraculo.analizar(imagenes, canal, titulo, bajada, texto, "", medido)
    except Exception as e:
        logging.warning("Julito: Oráculo sin IA, respaldo local (%s)", e)
        from services import ai_client, respaldo_local

        r = respaldo_local.oraculo([respaldo_local.medir_imagen(i) for i in imagenes], canal, titulo, bajada, texto,
                                   [f["titulo"] for f in oraculo.patrones()[0]])
        ai_client.anotar_respaldo(3, "reglas locales")
    total = r.get("global") or oraculo.puntaje_global(r["puntajes"], canal)
    try:
        oraculo.guardar(_autor(u), canal, tipo, r.get("tema", ""), (titulo or "Pieza desde Julito")[:200],
                        r.get("veredicto") or oraculo.semaforo(total), r["puntajes"], r.get("rasgos", ""), total)
    except Exception:
        logging.info("Julito: no se guardó en el historial del Oráculo", exc_info=True)
    # motor de 4 filtros (Editorial, Marfeel, Agenda, Metricool): mismo puntaje que el Oráculo y queda en el historial
    m = None
    try:
        from herramientas.filtros_calidad import motor

        m = motor.evaluar({"titulo": titulo, "bajada": bajada, "texto": texto, "canal": canal, "tipo": tipo,
                           "n_imagenes": len(imagenes), "url": url, "medido": metricas or {},
                           "ia": None if r.get("respaldo") else r},
                          "existente" if url else "nueva", origen="julito", autor=_autor(u))
    except Exception:
        logging.info("Julito: no corrió el motor de filtros", exc_info=True)
    if m and m.get("global") is not None:
        from herramientas.filtros_calidad.base import NOMBRES

        lineas = [f"**{m['global']}/100 · {m['etiqueta']}** ({canal} · {'pieza existente' if url else 'pieza nueva'})"]
        if medido:
            lineas.append(f"Rendimiento real en Marfeel: {medido}")
        lineas.append(" · ".join(f"{NOMBRES[k]} {f['score']}" for k, f in m["filtros"].items()
                                 if f.get("activo") and f.get("score") is not None))
        for i, sg in enumerate(m.get("sugerencias") or [], 1):
            lineas.append(f"{i}. {sg['accion']} (+{sg['impacto']} pts · {', '.join(sg['filtros'])})")
    else:
        lineas = [f"**{total}/100 · {oraculo.semaforo(total)}** ({canal})"]
        if medido:
            lineas.append(f"Rendimiento real en Marfeel: {medido}")
        lineas += [f"• {oraculo.CRITERIOS[k]}: {r['puntajes'].get(k, '—')}" for k in oraculo.CRITERIOS]
        for f in (r.get("fortalezas") or [])[:2]:
            lineas.append(f"+ {f.get('punto', '')}")
        for d in (r.get("debilidades") or [])[:2]:
            lineas.append(f"− {d.get('punto', '')} → {d.get('ajuste', '')}")
    if (r.get("propuestas") or [{}])[0].get("titular"):
        lineas.append(f"Propuesta: «{r['propuestas'][0]['titular']}»")
    return {"hecho": "\n".join(lineas), "ir": "cerebro"}


# ---------------------------------------------------------------- despachador

def _marfeel_benchmark(a: dict, usuario: dict | None) -> dict:
    from services import marfeel_client as mc

    if not mc.hay_credenciales():
        return {"hecho": "Marfeel todavía no está conectado (faltan las credenciales de la API en Render).", "error": True,
                "ir": "cerebro"}
    b = mc.benchmark()
    texto = mc.texto_benchmark(b, mejores=8)
    if not texto:
        arranco = mc.actualizar_en_segundo_plano(forzar=True, autor="julito")
        return {"hecho": "Todavía no tengo la foto de Marfeel: " + ("la estoy pidiendo ahora (tarda unos 2 minutos, "
                "Marfeel deja 1 consulta por minuto). Preguntame de nuevo en un rato." if arranco or mc.actualizando()
                else "probá de nuevo en un rato."), "ir": "cerebro"}
    mc.actualizar_en_segundo_plano()  # si tiene más de 12 h, se renueva para la próxima
    return {"hecho": texto, "ir": "cerebro"}


ACCIONES = {"agenda_crear": _agenda_crear, "agenda_editar": _agenda_editar, "agenda_consultar": _agenda_consultar,
            "agenda_radar": _agenda_radar, "agenda_eliminar": _agenda_eliminar, "pieza_crear": _pieza_crear,
            "pieza_actualizar": _pieza_actualizar, "pieza_consultar": _pieza_consultar,
            "pieza_eliminar": _pieza_eliminar, "oraculo_evaluar": _oraculo, "marfeel_benchmark": _marfeel_benchmark}


def julito_ejecutar_accion(a: dict, usuario: dict | None, paginas: dict) -> dict:
    """Ejecuta la acción si la persona tiene la sección habilitada. Devuelve {hecho, ir, link, confirmar, foco, error}."""
    tipo = a.get("tipo", "")
    if tipo not in ACCIONES:
        return {"hecho": "", "error": True}
    ruta = RUTA_DE[tipo.split("_")[0]]
    if ruta not in paginas:
        return _sin_permiso(ruta)
    try:
        return ACCIONES[tipo](a, usuario)
    except Exception as e:
        logging.exception("Julito: falló la acción %s", tipo)
        mensaje = str(e) if e.__class__.__name__ in ("ErrorAgenda", "ValueError", "RuntimeError") else ""
        return {"hecho": mensaje or "No pude hacerlo ahora: probá de nuevo en un minuto.", "error": True}


def confirmar_eliminacion(c: dict, usuario: dict | None, paginas: dict) -> str:
    """Borra lo que la persona confirmó con el botón (revisando de nuevo los permisos)."""
    if c.get("tipo") == "agenda":
        from services import agenda_editorial as ae

        if "agenda" not in paginas:
            return _sin_permiso("agenda")["hecho"]
        ev = ae._uno(c["id"])
        if not _puede_editar_evento(ev, usuario):
            return "No tenés permiso para borrar ese evento."
        ae.eliminar(c["id"])
        return f"Borré «{ev['titulo']}» de la Agenda."
    if c.get("tipo") == "pieza":
        from planilla import datos as pl

        if "planilla" not in paginas:
            return _sin_permiso("planilla")["hecho"]
        p = pl.eliminar_pieza(c["id"])
        return f"Borré «{p.get('t', '')}» ({c['id']}) de la Planilla."
    return ""


# ---------------------------------------------------------------- respaldo local (sin IA)

_URL = re.compile(r"https?://\S+")


def interpretar_local(pedido: str) -> dict | None:
    """Si ningún motor responde, entiende con reglas los pedidos más comunes. Devuelve la acción o None."""
    from services import agenda_editorial as ae

    t = _norm(pedido)
    hoy = ae.hoy()
    if (u := _URL.search(pedido)) and re.search(r"evalu|analiz|rinde|puntaj", t):
        return {"tipo": "oraculo_evaluar", "url": u.group(0)}
    if re.search(r"marfeel|compass|benchmark|c[oó]mo viene el sitio|qu[eé] notas (rinden|funcionan)|tr[aá]fico", pedido, re.I):
        return {"tipo": "marfeel_benchmark"}
    if re.search(r"\b(evalua|evaluame|analiza|analizame)\b", t) and ":" in pedido:
        return {"tipo": "oraculo_evaluar", "titulo": pedido.split(":", 1)[1].strip()}
    if "radar" in t and re.search(r"actualiz|corre|disparar|dispara", t):
        return {"tipo": "agenda_radar"}
    if re.search(r"\bagend", t):
        evs = ae.extraer_local(pedido.replace("mañana", (hoy + dt.timedelta(days=1)).strftime("%d/%m/%Y"))
                               .replace("hoy", hoy.strftime("%d/%m/%Y")))
        if evs:
            e = evs[0]
            titulo = re.sub(r"(?i)^\s*agend[a-zé]*\s*(me|nos)?\s*", "", e["titulo"]).strip(" ,.")
            titulo = re.sub(r"(?i)^(la|el|los|las|un|una)\s+", "", titulo)
            titulo = titulo[:1].upper() + titulo[1:]
            return {"tipo": "agenda_crear", "titulo": titulo or e["titulo"], "fecha": e["fecha_inicio"],
                    "hora": e["hora_inicio"], "categoria": e["categoria"]}
    if re.search(r"que (eventos|hay)|agenda", t) and re.search(r"semana|proxim|hoy|mes", t):
        hasta = hoy + dt.timedelta(days=30 if "mes" in t else 7)
        return {"tipo": "agenda_consultar", "desde": hoy.isoformat(), "hasta": hasta.isoformat()}
    if re.search(r"que sale hoy|sale hoy|salen hoy", t):
        return {"tipo": "pieza_consultar", "fecha_publicacion": hoy.isoformat()}
    if m := re.search(r"pendientes? (?:de|tiene|que tiene)?\s*([a-z]+)|que (?:piezas )?tiene pendientes? ([a-z]+)", t):
        nombre = m.group(1) or m.group(2)
        if nombre not in ("el", "la", "que", "hoy"):
            return {"tipo": "pieza_consultar", "responsable": nombre}
    return None
