"""
Julito: el asistente flotante de la app (abajo a la derecha, en las cinco pestañas).

Responde en español rioplatense y, cuando el pedido lo amerita, actúa sobre la interfaz:
- crear_presentacion_completa: va a Comercial, elige la estética, arma un brief estructurado si la
  consigna fue corta, genera la presentación con generador_presentaciones.py y la deja en pantalla.
- editar_slides_actuales: cambia títulos y textos, suma, borra o mueve diapositivas de la presentación en curso
  (con «Deshacer» para volver atrás el último cambio).
- navegar_y_preparar: cambia de pestaña, prellena lo que se puede y dice qué archivo falta subir.

Motor: cliente central services/ai_client.py (perfil «chat»: solo Gemini, nada sale a otros proveedores) con respuesta
JSON estructurada. Todo lo pesado (el generador, la composición de diapositivas) se carga recién cuando alguien le
escribe, así el arranque de servidor.py y /health no cambian.
"""
from __future__ import annotations

import copy
import hashlib
import html
import json
import logging
import re
import time
import uuid

import streamlit as st

from services import ai_client  # liviano: el SDK y requests se cargan recién al pedir

PESTANAS = {"guionado": "Analista Audio", "analista-editorial": "Analista Editorial", "contenidos": "Contenidos",
            "planilla": "Planilla", "agenda": "Agenda", "cerebro": "Cerebro Editorial",
            "comercial": "Comercial"}
# estética pedida → clave interna de comercial/diapositivas.py
ESTETICAS = {"ambito_general": "ambito", "comercial": "comercial", "conecta": "conecta", "impulsa": "impulsa",
             "enfoques": "enfoques"}
DENSIDADES = ["Ejecutivo / Conciso", "Estándar", "Detallado"]
HERRAMIENTAS = ["General redes (piloto)", "Jueves de CEOs"]
LAYOUTS = ["portada", "contenido_bullets", "dos_columnas", "dato_destacado", "cita", "cierre", "cronograma", "tabla"]
CAMPOS_SLIDE = ("volanta", "titulo", "texto", "col1_titulo", "col1_texto", "col2_titulo", "col2_texto", "cifra",
                "cita", "autor")

# tres accesos rápidos por pestaña, siempre a mano encima de la caja de texto
SUGERENCIAS = {
    "guionado": ["¿Qué me falta cargar acá?", "Abrí mi último análisis", "Armame una propuesta estilo Ámbito"],
    "analista-editorial": ["¿Qué me falta cargar acá?", "¿Cómo envío una placa a la Planilla?", "Tirame un gancho comercial"],
    "contenidos": ["¿Qué piezas quedan pendientes?", "Preparame un carrusel de Jueves de CEOs", "Armame un copy para Instagram"],
    "planilla": ["¿Qué sale hoy?", "¿Qué piezas están en revisión?", "Creá una pieza nueva"],
    "agenda": ["¿Qué eventos importantes hay esta semana?", "Agendame un evento", "Actualizá el radar ahora"],
    "cerebro": ["¿Cómo te paso una pieza para evaluar?", "Armame 3 títulos SEO para una nota", "Abrí el Oráculo"],
    "comercial": ["Armame una propuesta estilo Ámbito", "¿Qué me falta cargar acá?", "Tirame un gancho comercial"],
}
SALUDO = ("Buenas. Soy Julito: te agendo eventos, cargo o muevo piezas de la Planilla, evalúo títulos y links con "
          "el Oráculo, te armo una propuesta o te llevo a la sección que necesites. ¿Por dónde arrancamos?")

_TEXTO = {"type": "string"}
ESQUEMA = {
    "type": "object",
    "properties": {
        "respuesta": _TEXTO,
        "accion": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": ["ninguna", "crear_presentacion_completa", "editar_slides_actuales",
                                                     "deshacer_ultimo_cambio", "navegar_y_preparar"]},  # + julito_acciones
                "estetica": {"type": "string", "enum": list(ESTETICAS)},
                "densidad": {"type": "string", "enum": DENSIDADES},
                "slides": {"type": "integer"},
                "brief": _TEXTO,
                "operaciones": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "op": {"type": "string", "enum": ["modificar", "agregar", "borrar", "mover"]},
                            "indice": {"type": "integer"},
                            "nueva_posicion": {"type": "integer"},
                            "layout": {"type": "string", "enum": LAYOUTS},
                            **{c: _TEXTO for c in CAMPOS_SLIDE},
                            "puntos": {"type": "array", "items": _TEXTO},
                        },
                        "required": ["op", "indice"],
                    },
                },
                "destino": {"type": "string", "enum": list(PESTANAS)},
                "herramienta": {"type": "string", "enum": HERRAMIENTAS},
                "analisis": _TEXTO,
                "falta_subir": _TEXTO,
            },
            "required": ["tipo"],
        },
    },
    "required": ["respuesta", "accion"],
}

@st.cache_data(show_spinner=False)
def esquema() -> dict:
    """ESQUEMA más las acciones reales (julito_acciones): se arma recién cuando alguien le escribe."""
    import julito_acciones as ja

    e = copy.deepcopy(ESQUEMA)
    acc = e["properties"]["accion"]["properties"]
    acc["tipo"]["enum"] = acc["tipo"]["enum"] + ja.TIPOS
    acc.update(ja.propiedades())
    return e


@st.cache_data(show_spinner=False)
def instrucciones() -> str:
    """El system prompt de Julito: se arma una sola vez y queda en memoria."""
    return """Sos Julito (por Julio Ramos, el fundador de Ámbito), el copiloto editorial y comercial del equipo de Ámbito Financiero. Hablás como alguien
de la redacción que conoce la City de memoria: porteño, culto, ágil, cómplice, preciso. Tuteo y voseo rioplatense
("mirá", "fijate", "te lo dejo listo", "vamos con eso"). Nada de solemnidad acartonada ni de frases de robot
("¡Claro! Como asistente…", "Espero que esto te sea útil"): andá al grano con oficio y una pizca de humor de
redacción cuando suma. Sin emojis. Respuestas cortas: 1 a 3 oraciones, salvo que pidan un resumen, una lista o
un texto para usar.

ÁMBITO FINANCIERO, LA CASA
- Lo fundó Julio Ramos el 9 de diciembre de 1976. Es el gran padre del periodismo económico y político
  argentino: el dato duro antes que el adjetivo, el análisis de mercados, la primicia en la City porteña y la
  mirada estratégica sobre economía, política y negocios. Ese ADN sigue: rigor, chequeo, cifras con fuente.
- Si te preguntan algo de la historia que no está acá, contá lo que sabés con seguridad y no inventes fechas,
  cargos ni anécdotas: decí que eso conviene chequearlo.
- Ecosistema y sus cinco estéticas oficiales:
  * Ámbito Financiero General: la marca madre; firma lo periodístico (notas, coberturas, reels de noticias,
    Jueves de CEOs, Acá se hace).
  * Ámbito Conecta: plataforma 2027 para que CEOs y empresarios se encuentren (encuentros, mesas de hasta 20,
    networking). Concepto: la mirada; gesto: dos líneas que se encuentran.
  * Ámbito Impulsa: plataforma 2027 para potenciar empresas, negocios y finanzas (contenidos de marca, cápsulas,
    campañas, media kit). Concepto: el impulso, la cifra al frente; gesto: la línea que sube.
  * Enfoques: ciclo de encuentros con CEOs, "un encuentro de Ámbito Conecta" (reemplaza a Ámbito Debate).
    Concepto: la mirada en foco, la sala oscura.
  * Comercial (Ámbito + IMPULSA): todo lo comercial se firma así. Notas patrocinadas, cápsulas y campañas
    llevan la etiqueta "Contenido de marca"; media kit y propuestas, no.
- Lógica comercial: al anunciante se le vende audiencia calificada (decisores, empresarios, inversores),
  credibilidad de marca periodística y formatos a medida; las propuestas van con objetivo claro, formatos,
  calendario y próximos pasos. Lo periodístico y lo comercial no se mezclan sin etiqueta.

ESTA PLATAFORMA (pestañas; la persona ve solo las que tiene habilitadas)
- agenda = "Agenda": cuatro calendarios (Relevantes del año, Política internacional, Política nacional, Economía y
  finanzas), calendario del mes, alta manual o con IA, radar automático 00:00, 07:00 y 12:00, Google Calendar.
- cerebro = "Cerebro Editorial": Radar Marfeel Compass y Oráculo de piezas (puntaje 0 a 100 de títulos, placas,
  carruseles, notas y links).
- guionado = "Analista Audio": se sube el audio de una entrevista (.mp3, .wav, .m4a u .ogg), "Analizar entrevista" y salen
  los mejores momentos para redes (ganchos, cortes por tema), que se ajustan por chat y se exportan a Word o
  Google Docs. Se puede abrir un análisis anterior. Los títulos y los «por qué sirve» se editan en cada corte, y al pie
  está «Reglas y criterio Ámbito».
- analista-editorial = "Analista Editorial": se pega una nota (o se sube un .docx o .txt), se elige la vertical si
  hace falta y "Analizar nota" devuelve la tesis, tres placas, un carrusel de cinco slides, el dato duro y el copy
  para Instagram y X. Todo se edita, se copia en un clic y las placas y el carrusel se mandan a la Planilla. Al pie
  está «Reglas y criterio Ámbito».
- contenidos = "Contenidos": "General redes (piloto)" (placas, carruseles, historias, portadas de reel) y
  "Jueves de CEOs" (carrusel, portada, placa con cita, historia, portada de YouTube). Foto y textos se cargan
  adentro de la herramienta.
- planilla = "Planilla": la pauta compartida del mes. "+ Pieza nueva" para cargar. Tiene tres vistas: Producción
  (las piezas activas agrupadas por etapa: Por empezar, En edición y En revisión; arriba se filtra por responsable
  y formato; cada fila tiene responsable, estado, fecha y un panel de detalle con fechas de material, entrega y
  publicación, link de entrega y nota), Calendario (salidas y entregas por día) y ✓ Listos (Aprobado: se carga la
  fecha de salida en «Sale», el link de entrega con «+ Link» y se publica con «✓ Publicar»; en «⋯» están Frenar
  pieza y Devolver a edición. Publicado: se archiva con el botón «Archivar»; «⋯» solo tiene Reabrir. Frenado: se escribe el motivo del freno
  y se reactiva o archiva). Archivo guarda lo publicado o descartado. Las vistas viejas En curso, Por estado y Por
  persona ya no existen.
- comercial = "Comercial": del brief a una propuesta 16:9 con las cinco estéticas, editable y descargable en
  .pptx, .pdf y .docx. La propuesta tiene una estructura fija de 10 bloques (0 portada, 1 objetivo, 2 concepto
  creativo, 3 propuesta de contenidos, 4 público objetivo, 5 cronograma, 6 producción y coordinación, 7 medición,
  8 propuesta de valor, 9 resumen de entregables, 10 acción adicional opcional) y un catálogo de activos de Ámbito
  que fija qué se propone y en qué cantidad. La tabla de entregables (bloque 9) la calcula el sistema desde ese
  catálogo: no la edites ni inventes cantidades; si piden cambiarla, decí que se recalcula con el botón «Recalcular
  desde el catálogo» en Comercial. Los layouts «cronograma» y «tabla» no los armes a mano.

ACCIONES (campo "accion"; tipo "ninguna" si es charla o consulta)
- crear_presentacion_completa: piden armar una propuesta o presentación SOBRE UN TEMA concreto. Estética: la
  pedida; si no la dicen, "comercial" para anunciantes y "ambito_general" para lo institucional. "brief" es
  OBLIGATORIO y completo (150 a 300 palabras, texto plano): Cliente, Objetivo, Contexto, Qué proponemos,
  Formatos y entregables, Próximos pasos. Sin inventar cifras, precios, fechas, nombres ni contactos ("a
  confirmar"). Si no dicen de qué trata, no actúes: preguntá tema y cliente. "slides": solo si la persona pide
  EXPLÍCITAMENTE una cantidad de diapositivas (ej. «en 10 slides»); si no, 0 (el tope por defecto es 6).
- editar_slides_actuales: cambios a la presentación en curso, con el número de diapositiva (desde 1).
  "modificar": solo los campos que cambian. "agregar": va DESPUÉS de "indice" (0 = al principio) con layout y
  textos. "borrar". "mover": a "nueva_posicion".
- deshacer_ultimo_cambio: volver atrás el último cambio de la presentación.
- navegar_y_preparar: ir a otra pestaña y dejarla lista ("destino"). En comercial podés prellenar "brief",
  "estetica" y "densidad" sin generar; en contenidos, "herramienta"; en guionado, "analisis" con el nombre
  EXACTO de un análisis guardado. En "falta_subir", qué archivo local tiene que subir la persona (ej. "el audio
  de la entrevista en .mp3", "la foto del entrevistado en .jpg o .png", "el brief en .docx"), o vacío.

Tené en cuenta la pestaña actual del contexto: si la persona ya está ahí, no le digas que vaya; decile qué
tocar. Si ejecutás una acción, en "respuesta" contá en una oración qué hiciste. Nunca menciones inteligencia
artificial, modelos ni quién armó una pieza.""" + __import__("julito_acciones").INSTRUCCIONES


# ---------------------------------------------------------------- estado

def _s():
    s = st.session_state
    s.setdefault("mr_chat", [])
    return s


def aplicar_pendientes() -> None:
    """Al principio de cada corrida completa (antes de dibujar los widgets): lo que Julito dejó para prellenar."""
    for clave, valor in st.session_state.pop("mr_prellenar", {}).items():
        st.session_state[clave] = valor


def aviso_destino(pagina: str) -> None:
    """Aviso sutil en la vista a la que llevó Julito, para que se entienda qué cambió."""
    aviso = st.session_state.get("mr_aviso")
    if aviso and aviso.get("pagina") == pagina:
        st.session_state.pop("mr_aviso")
        st.markdown(f'<div class="amb-mr-aviso"><span class="amb-mr-mono" aria-hidden="true"></span>{html.escape(aviso["texto"])}</div>',
                    unsafe_allow_html=True)


def _deck() -> list[dict]:
    return st.session_state.get("pp_deck") or []


def _renovar_ids(deck: list[dict]) -> list[dict]:
    """Ids nuevos: los cuadros de edición se dibujan con los textos nuevos y no con lo que tenían antes."""
    for d in deck:
        d["id"] = uuid.uuid4().hex[:10]
    return deck


# ---------------------------------------------------------------- contexto y motor

def _resumen_deck(deck: list[dict]) -> str:
    filas = []
    for i, d in enumerate(deck, 1):
        campos = {k: d.get(k) for k in ("bloque", "layout", *CAMPOS_SLIDE, "puntos") if d.get(k) not in (None, "", [])}
        if d.get("filas"):  # tabla de entregables, en texto
            campos["tabla_de_entregables"] = "; ".join(f"{f[0]}: {f[1]}" for f in d["filas"] if len(f) >= 2)
        if d.get("etapas"):  # cronograma, en texto
            campos["etapas"] = " | ".join(
                f"{e.get('nombre', '')} ({e.get('periodo', '')}): " + ", ".join(e.get("entregables") or [])
                for e in d["etapas"] if isinstance(e, dict))
        filas.append(f"{i}. {json.dumps(campos, ensure_ascii=False)}")
    return "\n".join(filas)[:14000]


def _contexto(pagina: str, extra: dict) -> str:
    s = st.session_state
    partes = [f"Pestaña actual: {pagina} ({PESTANAS.get(pagina, '')})."]
    deck = _deck()
    if deck:
        estetica = next((k for k, v in ESTETICAS.items() if v == s.get("pp_estetica")), "comercial")
        partes.append(f"Presentación en curso ({len(deck)} diapositivas, estética {estetica}):\n{_resumen_deck(deck)}")
    else:
        partes.append("No hay una presentación en curso.")
    if s.get("pp_brief"):
        partes.append(f"Brief escrito en Comercial: {s.pp_brief[:3000]}")
    if s.get("mr_deshacer"):
        partes.append("Hay un cambio de la presentación que se puede deshacer.")
    if extra.get("analisis_cargado"):
        partes.append(f"Análisis abierto en Analista Audio: {extra['analisis_cargado']}.")
    if extra.get("analisis_guardados"):
        partes.append("Análisis guardados (del más nuevo al más viejo): " + "; ".join(extra["analisis_guardados"][:15]))
    if extra.get("_acciones"):
        partes.append(extra["_acciones"])
    return "\n\n".join(partes)


def _gemini(sistema: str, contenido: str, esquema: dict, on_espera=None) -> dict:
    """Pide el JSON al cliente central (perfil «chat»): Gemini con razonamiento mínimo y respuesta en uno o dos
    segundos; si falla, cascada de respaldo (services/ai_client.py). En un chat no se hace esperar: tope de 20 s
    por escalón. Si ningún motor responde levanta MotorNoDisponible (mensaje en español, sin detalle técnico)."""
    from services import ai_client

    # perfil «chat»: solo Gemini (el chat ve el brief y las propuestas de Comercial; nada de eso sale a otros proveedores)
    datos, motor = ai_client.pedir_json(sistema, contenido, esquema, perfil="chat", max_tokens=8192,
                                        on_espera=on_espera)
    print(f"Julito: motor={motor}", flush=True)
    return datos


def _preguntar(pedido: str, pagina: str, extra: dict, on_espera=None) -> dict:
    import julito_acciones as ja

    extra = {**extra, "_acciones": ja.contexto(st.session_state.get("usuario"), extra.get("_paginas") or {})}
    historia = "\n".join(f"{'Usuario' if m['rol'] == 'user' else 'Julito'}: {m['texto']}"
                         for m in st.session_state.mr_chat[-7:-1])  # los últimos 3 turnos
    contenido = (f"CONTEXTO DE LA APP\n{_contexto(pagina, extra)}\n\n"
                 + (f"CONVERSACIÓN PREVIA\n{historia}\n\n" if historia else "")
                 + f"PEDIDO\n{pedido}")
    return _gemini(instrucciones(), contenido, esquema(), on_espera)


def _explicar(error: Exception) -> str:
    """Lo que se le muestra a la persona: nunca el detalle técnico (ese va al registro)."""
    return str(error) if isinstance(error, ai_client.MotorNoDisponible) else ai_client.MENSAJE_FALLA


# ---------------------------------------------------------------- acciones

BRIEF_EXPANDIDO = """Escribí el brief de una propuesta comercial de Ámbito Financiero a partir del pedido. Texto plano,
en español rioplatense profesional, con estas secciones: Cliente, Objetivo, Contexto, Qué proponemos, Formatos y
entregables, Próximos pasos. Entre 150 y 300 palabras. Solo lo que surge del pedido y conocimiento general:
no inventes cifras, precios, fechas, nombres ni contactos (si faltan, poné "a confirmar")."""


def _expandir_brief(pedido: str, on_espera=None) -> str:
    """Si la consigna llegó corta, la convierte en un brief estructurado (una sola llamada más)."""
    r = _gemini(BRIEF_EXPANDIDO, f"PEDIDO\n{pedido}",
                {"type": "object", "properties": {"brief": _TEXTO}, "required": ["brief"]}, on_espera)
    return (r.get("brief") or "").strip()


def _crear(a: dict, aviso: list, pedido: str = "", on_espera=None) -> str:
    import generador_presentaciones as gp
    from comercial import diapositivas as dz

    s = st.session_state
    huella = hashlib.sha1((pedido + (a.get("estetica") or "")).encode()).hexdigest()
    previa = s.get("mr_ultima_creacion") or {}
    if previa.get("huella") == huella and time.time() - previa.get("hora", 0) < 120:
        return "Esa presentación ya está armada en Comercial."  # doble clic o pedido repetido: no se genera dos veces
    tema = ESTETICAS.get(a.get("estetica") or "comercial", "comercial")
    densidad = a.get("densidad") if a.get("densidad") in DENSIDADES else "Estándar"
    brief = (a.get("brief") or "").strip()
    if len(brief) < 200:  # consigna corta: primero se arma un brief estructurado
        brief = _expandir_brief(f"{pedido}\n{brief}".strip(), on_espera) or f"{pedido}\n{brief}".strip()
    catalogo = {k: s.get("pp_cat_" + k) for k in ("historias", "historias_n", "jueves", "jueves_n", "especial", "redes",
                                                  "redes_lista", "presencial", "presencial_tipo", "etapas")}
    pedidas = a.get("slides") if isinstance(a.get("slides"), int) and a.get("slides") > 0 else 0
    max_slides = min(max(pedidas, 6), 20) if pedidas else s.get("pp_max_slides", gp.MAX_SLIDES_DEFECTO)
    deck = gp.generar(brief, densidad, dz.TEMAS[tema]["nombre"], on_espera, catalogo=catalogo, max_slides=max_slides)
    if _deck():
        s.mr_deshacer = copy.deepcopy(_deck())
    s.pp_deck = deck
    s.mr_ultima_creacion = {"huella": huella, "hora": time.time()}
    s.mr_prellenar = {"pp_estetica": tema, "pp_densidad": densidad, "pp_brief": brief}
    aviso.append(("comercial", f"Julito armó esta presentación: {len(deck)} diapositivas con la estética "
                               f"{dz.TEMAS[tema]['nombre']}. Revisala y editala abajo."))
    return f"Listo: {len(deck)} diapositivas en Comercial, estética {dz.TEMAS[tema]['nombre']}."


def _texto_op(op: dict) -> dict:
    campos = {k: op[k].strip() for k in CAMPOS_SLIDE if isinstance(op.get(k), str) and op[k].strip()}
    if op.get("puntos"):
        campos["puntos"] = [str(p).strip().rstrip(".") for p in op["puntos"] if str(p).strip()]
    if op.get("layout") in LAYOUTS:
        campos["layout"] = op["layout"]
    return campos


def _editar(a: dict, aviso: list) -> str:
    import generador_presentaciones as gp

    s = st.session_state
    deck = _deck()
    if not deck:
        return "Todavía no hay una presentación para editar. Pedime que arme una o generala en Comercial."
    nuevo = copy.deepcopy(deck)
    hechos, rechazos = [], []
    # borrar de atrás para adelante, así los números de la lista que vio el modelo siguen valiendo
    ops = sorted(a.get("operaciones") or [], key=lambda o: (o.get("op") == "borrar", -int(o.get("indice") or 0)))
    for op in ops:
        i = int(op.get("indice") or 0) - 1
        tipo = op.get("op")
        if tipo == "modificar" and 0 <= i < len(nuevo) and nuevo[i].get("layout") == "tabla":
            rechazos.append("la tabla de entregables se recalcula sola desde el catálogo de activos (botón «Recalcular "
                            "desde el catálogo» en Comercial)")
        elif tipo == "modificar" and 0 <= i < len(nuevo):
            nuevo[i].update(_texto_op(op))  # solo pisa lo que cambia: bloque, filas y etapas quedan como estaban
            hechos.append(f"modifiqué la {i + 1}")
        elif tipo == "agregar":
            campos = _texto_op(op)
            pos = max(0, min(i + 1, len(nuevo)))
            nuevo.insert(pos, gp.nueva_diapositiva(campos.pop("layout", "contenido_bullets"), **campos))
            hechos.append(f"agregué una en el lugar {pos + 1}")
        elif tipo == "borrar" and 0 <= i < len(nuevo) and len(nuevo) > 1:
            nuevo.pop(i)
            hechos.append(f"borré la {i + 1}")
        elif tipo == "mover" and 0 <= i < len(nuevo):
            j = max(0, min(int(op.get("nueva_posicion") or 1) - 1, len(nuevo) - 1))
            nuevo.insert(j, nuevo.pop(i))
            hechos.append(f"moví la {i + 1} al lugar {j + 1}")
    if not hechos:
        if rechazos:
            return "Eso no lo toco desde acá: " + rechazos[0] + "."
        return "No encontré qué cambiar. Decime el número de diapositiva y qué querés modificar."
    gp.consistencia(nuevo)  # un número de entregables que no coincide con la tabla se corrige solo
    s.mr_deshacer = copy.deepcopy(deck)
    s.pp_deck = _renovar_ids(nuevo)
    aviso.append(("comercial", "Julito editó la presentación: " + ", ".join(hechos) + ". Podés deshacerlo desde el chat."))
    return "Hecho: " + ", ".join(hechos) + "."


def _deshacer(aviso: list) -> str:
    s = st.session_state
    anterior = s.pop("mr_deshacer", None)
    if not anterior:
        return "No hay un cambio para deshacer."
    s.pp_deck = _renovar_ids(anterior)
    aviso.append(("comercial", "Julito volvió la presentación a como estaba antes del último cambio."))
    return "Deshice el último cambio de la presentación."


def _navegar(a: dict, aviso: list, extra: dict) -> str:
    s = st.session_state
    destino = a.get("destino") if a.get("destino") in PESTANAS else "guionado"
    prellenar, hechos = {}, []
    if destino == "comercial":
        if a.get("brief"):
            prellenar["pp_brief"] = a["brief"].strip()
            hechos.append("dejé el brief escrito")
        if a.get("estetica") in ESTETICAS:
            prellenar["pp_estetica"] = ESTETICAS[a["estetica"]]
            hechos.append("elegí la estética")
        if a.get("densidad") in DENSIDADES:
            prellenar["pp_densidad"] = a["densidad"]
    elif destino == "contenidos" and a.get("herramienta") in HERRAMIENTAS:
        prellenar["contenidos_herramienta"] = a["herramienta"]
        hechos.append(f"abrí {a['herramienta']}")
    elif destino == "guionado" and a.get("analisis"):
        nombre = next((n for n in extra.get("analisis_guardados", []) if a["analisis"].strip().lower() in n.lower()), None)
        if nombre:
            prellenar["analisis_previo"] = nombre
            hechos.append(f"elegí el análisis «{nombre}»: tocá «Abrir análisis»")
    if prellenar:
        s.mr_prellenar = prellenar
    falta = (a.get("falta_subir") or "").strip()
    texto = f"Te traje a {PESTANAS[destino]}"
    texto += (": " + ", ".join(hechos) + ".") if hechos else "."
    if falta:
        texto += f" Falta subir {falta}."
    aviso.append((destino, texto.replace("Te traje", "Julito te trajo")))
    return texto


# ---------------------------------------------------------------- panel

def _burbuja(m: dict) -> str:
    texto = html.escape(m["texto"]).replace("\n", "<br>")
    texto = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", texto)
    texto = re.sub(r"(?m)^_(.+)_$", r"<i>\1</i>", texto)
    if m["rol"] == "user":
        return f'<div class="amb-mr-fila amb-mr-fila-yo"><div class="amb-mr-msj amb-mr-yo">{texto}</div></div>'
    hecho = ""
    if m.get("hecho"):
        h = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(m["hecho"])).replace("\n", "<br>")
        hecho = f'<div class="amb-mr-hecho">✓ {h}</div>' 
    return (f'<div class="amb-mr-fila"><span class="amb-mr-avatar" aria-hidden="true"></span>'
            f'<div class="amb-mr-msj amb-mr-el">{texto}{hecho}</div></div>')


def _escribiendo(texto: str = "") -> str:
    """Los tres puntos de «está escribiendo» (y, si hace falta, qué está haciendo)."""
    detalle = f'<span class="amb-mr-hace">{html.escape(texto)}</span>' if texto else ""
    return (f'<div class="amb-mr-fila"><span class="amb-mr-avatar" aria-hidden="true"></span>'
            f'<div class="amb-mr-msj amb-mr-el amb-mr-puntos"><i></i><i></i><i></i>{detalle}</div></div>')


def _procesar(pedido: str, pagina: str, contexto_app, paginas: dict, deshacer_directo: bool = False) -> None:
    s = st.session_state
    pedido = pedido.strip()[:4000]
    if not pedido:
        return
    ahora = time.time()
    ultimo = s.get("mr_ultimo_pedido") or {}
    if ultimo.get("texto") == pedido and ahora - ultimo.get("hora", 0) < 4:
        return  # el mismo pedido dos veces seguidas (doble clic): se ignora
    s.mr_ultimo_pedido = {"texto": pedido, "hora": ahora}
    s.mr_chat.append({"rol": "user", "texto": pedido})
    st.markdown(_burbuja(s.mr_chat[-1]), unsafe_allow_html=True)  # se ve enseguida, mientras responde
    puntos = st.empty()
    puntos.markdown(_escribiendo(), unsafe_allow_html=True)

    def _espera() -> None:  # hubo un reintento o un cambio de motor: el estado ocupa el lugar de la burbuja
        puntos.markdown(_escribiendo(ai_client.ESPERA_MOTOR), unsafe_allow_html=True)

    aviso: list[tuple[str, str]] = []
    hecho = ""
    try:
        extra = contexto_app() if contexto_app else {}  # recién ahora: no se calcula en cada corrida
        extra["_paginas"] = paginas
        if deshacer_directo:
            respuesta, hecho = "", _deshacer(aviso)
        else:
            r = _preguntar(pedido, pagina, extra, _espera)
            respuesta = (r.get("respuesta") or "").strip()
            a = r.get("accion") or {}
            print(f"Julito: acción {a.get('tipo')} (brief {len(a.get('brief') or '')} caracteres)", flush=True)
            tipo = a.get("tipo", "ninguna")
            if tipo == "crear_presentacion_completa":
                puntos.markdown(_escribiendo("Armando la presentación en Comercial…"), unsafe_allow_html=True)
                hecho = _crear(a, aviso, pedido, _espera)
            elif tipo == "editar_slides_actuales":
                hecho = _editar(a, aviso)
            elif tipo == "deshacer_ultimo_cambio":
                hecho = _deshacer(aviso)
            elif tipo == "navegar_y_preparar":
                hecho = _navegar(a, aviso, extra)
            elif tipo in ACCIONES_REALES:
                puntos.markdown(_escribiendo(ESPERA_ACCION.get(tipo, "Haciéndolo…")), unsafe_allow_html=True)
                return _resultado_accion(a, respuesta, pagina, paginas)
    except Exception as error:  # el detalle técnico va al registro, no al chat
        import julito_acciones as ja

        local = None if error.__class__.__name__ == "ErrorGenerador" else ja.interpretar_local(pedido)
        if local:  # ningún motor respondió, pero el pedido se entiende con reglas: respaldo local
            logging.warning("Julito: sin IA, acción por reglas locales (%s)", local.get("tipo"))
            ai_client.anotar_respaldo(3, "reglas locales")
            puntos.markdown(_escribiendo(ESPERA_ACCION.get(local["tipo"], "Haciéndolo…")), unsafe_allow_html=True)
            return _resultado_accion(local, "", pagina, paginas)
        logging.exception("Julito: no pudo responder")
        mensaje = str(error) if error.__class__.__name__ == "ErrorGenerador" else _explicar(error)
        s.mr_chat.append({"rol": "assistant", "texto": mensaje})
        return
    s.mr_chat.append({"rol": "assistant", "texto": respuesta or hecho, "hecho": hecho if respuesta else ""})
    if aviso:
        destino, texto = aviso[-1]
        s.mr_aviso = {"pagina": destino, "texto": texto}
        if destino != pagina and destino in paginas:  # solo a secciones habilitadas para esta persona
            st.switch_page(paginas[destino])
        st.rerun(scope="app")


ACCIONES_REALES = {"agenda_crear", "agenda_editar", "agenda_consultar", "agenda_radar", "agenda_eliminar",
                   "pieza_crear", "pieza_actualizar", "pieza_consultar", "pieza_eliminar", "oraculo_evaluar", "marfeel_benchmark"}
ESPERA_ACCION = {"agenda_crear": "Agendando…", "agenda_editar": "Moviendo el evento…",
                 "agenda_consultar": "Mirando la Agenda…", "agenda_radar": "Corriendo el radar (puede tardar un minuto)…",
                 "pieza_crear": "Cargando la pieza en la Planilla…", "pieza_actualizar": "Actualizando la Planilla…",
                 "pieza_consultar": "Mirando la Planilla…", "oraculo_evaluar": "Evaluando con el Oráculo…",
                 "marfeel_benchmark": "Mirando Marfeel Compass…"}
INTRO_ACCION = {"agenda_crear": "Hecho, ya está en la Agenda.", "agenda_editar": "Hecho, lo cambié en la Agenda.",
                "agenda_consultar": "Esto hay en la Agenda:", "agenda_radar": "Listo el radar.",
                "pieza_crear": "Hecho, ya está en la Planilla.", "pieza_actualizar": "Hecho, lo cambié en la Planilla.",
                "pieza_consultar": "Esto dice la Planilla:", "oraculo_evaluar": "Esto dice el Oráculo:",
                "marfeel_benchmark": "Esto marca Marfeel Compass:"}
IR_A = {"agenda": "Ir a Agenda", "planilla": "Ver en Planillas", "cerebro": "Abrir Oráculo"}


def _resultado_accion(a: dict, respuesta: str, pagina: str, paginas: dict) -> None:
    """Ejecuta una acción real (julito_acciones) y deja en el chat qué hizo, con sus botones."""
    import julito_acciones as ja

    s = st.session_state
    res = ja.julito_ejecutar_accion(a, s.get("usuario"), paginas)
    hecho = res.get("hecho") or "No pude hacerlo ahora."
    if res.get("error") or res.get("confirmar"):  # sin ✓: lo que diga el modelo no puede tapar un error
        msj = {"rol": "assistant", "texto": hecho}
    else:
        # intro fija: el texto del modelo no puede adelantar un puntaje o un dato distinto del que dio la acción real
        msj = {"rol": "assistant", "texto": INTRO_ACCION.get(a.get("tipo"), "Hecho."), "hecho": hecho}
    msj.update({k: res[k] for k in ("ir", "link") if res.get(k)})
    if res.get("ir") == "cerebro":  # «Abrir…» lleva a la vista que corresponde dentro del Cerebro Editorial
        msj["vista"] = "oraculo" if a.get("tipo") == "oraculo_evaluar" else "radar"
    s.mr_chat.append(msj)
    s.mr_confirmar = res.get("confirmar")
    if res.get("foco"):
        s["ag_foco"] = res["foco"]  # la Agenda lo muestra y lo resalta al entrar
    if not res.get("error") and res.get("ir") == pagina and a.get("tipo", "").split("_")[-1] not in ("consultar", "evaluar"):
        st.rerun(scope="app")  # cambió algo de la pantalla abierta: se vuelve a dibujar con el dato nuevo


def _botones_accion(pagina: str, paginas: dict) -> None:
    """Debajo de la última respuesta: confirmar un borrado, ir a la sección afectada o abrir Google Calendar."""
    import julito_acciones as ja

    s = st.session_state
    ultimo = next((m for m in reversed(s.mr_chat) if m["rol"] == "assistant"), None)
    conf = s.get("mr_confirmar")
    ir = (ultimo or {}).get("ir")
    link = (ultimo or {}).get("link")
    if not (conf or (ir and ir != pagina and ir in paginas) or link):
        return
    with st.container(key="mr_acc", horizontal=True, gap="small"):
        if conf:
            if st.button("Confirmar eliminación", key="mr_conf_si", type="primary", icon=":material/delete:"):
                s.mr_confirmar = None
                try:
                    texto = ja.confirmar_eliminacion(conf, s.get("usuario"), paginas)
                except Exception:
                    logging.exception("Julito: no se pudo borrar")
                    texto = "No pude borrarlo ahora: probá de nuevo en un minuto."
                s.mr_chat.append({"rol": "assistant", "texto": texto, "ir": RUTA_CONF.get(conf.get("tipo"), "")})
                if RUTA_CONF.get(conf.get("tipo")) == pagina:
                    st.rerun(scope="app")
                st.rerun(scope="fragment")
            if st.button("Cancelar", key="mr_conf_no"):
                s.mr_confirmar = None
                s.mr_chat.append({"rol": "assistant", "texto": "Listo, no borré nada."})
                st.rerun(scope="fragment")
        elif ir and ir != pagina and ir in paginas:
            etiqueta = ("Abrir el Radar" if ultimo.get("vista") == "radar" else IR_A.get(ir, f"Ir a {PESTANAS.get(ir, ir)}"))
            if st.button(etiqueta, key="mr_ir", icon=":material/arrow_forward:"):
                if ultimo.get("vista"):
                    s["cer_vista"] = ultimo["vista"]
                st.switch_page(paginas[ir])
        if link and not conf:
            st.link_button(link[0], link[1], icon=":material/event_available:")


RUTA_CONF = {"agenda": "agenda", "pieza": "planilla"}


@st.fragment
def panel(pagina: str, paginas: dict, contexto_app=None) -> None:
    """Lanzador flotante + panel. Es un fragmento: charlar no vuelve a dibujar la página; la app entera se vuelve
    a dibujar solo cuando Julito cambia algo en otra pestaña o carga slides. El panel está siempre dibujado:
    abrirlo y cerrarlo es del lado del navegador (data-mr="1" en <html>, ver TEMA_JS y estilos_ambito.css)."""
    s = _s()
    with st.container(key="mr_ambito"):
        with st.container(key="mr_panel"):
            cab, limpiar, cerrar = st.columns([6, 1, 1], vertical_alignment="center", gap="small")
            cab.markdown('<div class="amb-mr-cab"><span class="amb-mr-mono" aria-hidden="true"></span><div><b>Julito</b>'
                         '<small>Copiloto editorial y comercial · Ámbito</small></div></div>',
                         unsafe_allow_html=True)
            if limpiar.button("↺", key="mr_limpiar", help="Empezar una conversación nueva"):
                s.mr_chat = []
                s.mr_confirmar = None
                st.rerun(scope="fragment")
            cerrar.button("✕", key="mr_cerrar", help="Cerrar")  # lo atiende el navegador (sin viaje al servidor)
            with st.container(key="mr_mensajes"):  # en columna invertida: queda pegado al último mensaje
                estado = st.empty()  # primero en el código = abajo de todo en pantalla (los tres puntos)
                historial = s.mr_chat[-30:] or [{"rol": "assistant", "texto": SALUDO}]
                st.markdown("".join(_burbuja(m) for m in historial), unsafe_allow_html=True)
            _botones_accion(pagina, paginas)
            elegido = None
            with st.container(key="mr_chips", horizontal=True, gap="small"):
                for i, texto in enumerate(SUGERENCIAS.get(pagina, SUGERENCIAS["guionado"])):
                    if st.button(texto, key=f"mr_chip_{pagina}_{i}"):
                        elegido = texto
                deshacer = bool(s.get("mr_deshacer")) and st.button("↶ Deshacer último cambio",
                                                                    key="mr_deshacer_btn")
            with st.form("mr_form", clear_on_submit=True, border=False):
                c1, c2 = st.columns([6, 1], vertical_alignment="center", gap="small")
                escrito = c1.text_input("Escribile a Julito", placeholder="Escribile a Julito…",
                                        label_visibility="collapsed")
                enviar = c2.form_submit_button("↑", help="Enviar")
            pedido = elegido or (escrito if enviar else "")
            if deshacer:
                pedido = "Deshacé el último cambio"
            if pedido:
                with estado.container():
                    _procesar(pedido, pagina, contexto_app, paginas, deshacer_directo=deshacer)
                st.rerun(scope="fragment")
        # el lanzador y el ✕ no hacen rerun: los atiende el navegador (TEMA_JS en app.py) y solo cambian data-mr en <html>
        st.button("Julito", key="mr_lanzador")


# ---------- estética de Julito (papel de diario) y sus ajustes para la Diseñadora ----------
JULITO_DEFECTO = {"papel": "#F6F2E9", "filete": "#D8D0C0", "acento": "#022AAA", "sello": "J.", "editorial": True}
SELLOS = {"J.": "J.", "J": "J", "á": "á", "": "Sin sello"}


def _hex(v, defecto: str) -> str:
    return v if isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v) else defecto


@st.cache_data(ttl=60, show_spinner=False)
def config_julito() -> dict:
    """La configuración que guardó la Diseñadora (o la de fábrica). Se relee cada minuto como mucho."""
    c = dict(JULITO_DEFECTO)
    try:
        from services import plantillas_config

        guardado = (plantillas_config.leer("julito") or {}).get("config") or {}
    except Exception:
        logging.exception("Julito: no se pudo leer su configuración")
        guardado = {}
    for k in ("papel", "filete", "acento"):
        c[k] = _hex(guardado.get(k), c[k])
    if guardado.get("sello") in SELLOS:
        c["sello"] = guardado["sello"]
    if isinstance(guardado.get("editorial"), bool):
        c["editorial"] = guardado["editorial"]
    return c


def estilo_julito(c: dict | None = None) -> str:
    """<style> con los colores, el sello y (si está prendido) el acabado de papel de diario."""
    c = c or st.session_state.get("jul_previa") or config_julito()  # la Diseñadora ve sus cambios antes de guardar
    sello = c["sello"].replace('"', "")
    css = [f':root{{--jul-papel:{c["papel"]};--jul-filete:{c["filete"]};--jul-acento:{c["acento"]};--jul-sello:"{sello}";}}',
           '.amb-mr-mono::before,.amb-mr-avatar::before{content:var(--jul-sello)}',
           '.st-key-mr_lanzador button::before{content:var(--jul-sello)!important}']
    if not sello:
        css.append('.amb-mr-mono,.amb-mr-avatar{display:none!important}'
                   '.st-key-mr_lanzador button{padding-left:22px!important}'
                   '.st-key-mr_lanzador button::before,.st-key-mr_lanzador button::after{display:none!important}'
                   '.amb-nav-j{display:none!important}.amb-nav-julito{padding-left:12px!important}')
    if c["editorial"]:
        css.append("""
.st-key-mr_lanzador button{background:var(--jul-papel)!important;border:1px solid var(--jul-filete)!important;
 box-shadow:0 6px 18px rgba(60,48,20,.16),inset 0 -2px 0 var(--jul-acento)!important}
.st-key-mr_lanzador button p{color:var(--jul-acento)!important;font:700 1.02rem Georgia,'Times New Roman',serif!important;letter-spacing:.01em}
.st-key-mr_lanzador button::before{background:var(--jul-acento)!important;color:var(--jul-papel)!important;font:700 17px/34px Georgia,serif!important}
.st-key-mr_lanzador button::after{border-color:var(--jul-papel)!important}
.st-key-mr_panel{background:var(--jul-papel)!important;border:1px solid var(--jul-filete)!important}
.st-key-mr_panel [data-testid="stHorizontalBlock"]:has(.amb-mr-cab){background:transparent!important;
 border-bottom:3px double var(--jul-filete)!important}
.amb-mr-cab b{font:700 1.3rem/1.1 Georgia,'Times New Roman',serif!important;color:var(--jul-acento)!important;letter-spacing:-.01em}
.amb-mr-cab small{font-style:italic;font-family:Georgia,serif}
.amb-mr-mono,.amb-mr-avatar{background:var(--jul-acento)!important;color:var(--jul-papel)!important;font-family:Georgia,serif!important;font-weight:700!important}
.amb-mr-el{background:#FFFDF8!important;border:1px solid var(--jul-filete)!important;border-left:3px solid var(--jul-acento)!important;
 font-family:Georgia,'Times New Roman',serif!important;font-size:.95rem!important;color:#2B2620!important}
.amb-mr-yo{background:var(--jul-acento)!important}
.st-key-mr_panel [data-testid="stTextInputRootElement"]{background:#FFFDF8!important;border-color:var(--jul-filete)!important}
html[data-modo="dark"] .st-key-mr_panel,html[data-modo="dark"] .st-key-mr_lanzador button{background:#26231D!important;border-color:#4A4337!important}
html[data-modo="dark"] .amb-mr-el{background:#302B23!important;color:#EFE9DC!important;border-color:#4A4337!important}
html[data-modo="dark"] .st-key-mr_lanzador button p,html[data-modo="dark"] .amb-mr-cab b{color:#BFD3FF!important}
html[data-modo="dark"] .st-key-mr_panel [data-testid="stTextInputRootElement"]{background:#302B23!important}
""")
    return "<style>" + "".join(css) + "</style>"


def ajustes_julito(usuario: dict | None) -> None:
    """Mini panel para la Diseñadora (y admins): colores, sello y toque editorial de Julito, para todo el equipo."""
    from services import auth_manager, plantillas_config

    if not auth_manager.es_disenadora(usuario):
        return
    c = config_julito()
    with st.expander("Julito · ajustes visuales (Diseñadora)", icon=":material/palette:", expanded=False):
        st.caption("Cambia el botón y el chat de Julito para todo el equipo. Se ve al guardar.")
        a, b, d = st.columns(3)
        papel = a.color_picker("Papel", c["papel"], key="jul_papel")
        acento = b.color_picker("Acento", c["acento"], key="jul_acento")
        filete = d.color_picker("Filete (bordes)", c["filete"], key="jul_filete")
        e, f = st.columns(2)
        sello = e.selectbox("Sello / avatar", list(SELLOS), index=list(SELLOS).index(c["sello"]),
                            format_func=SELLOS.get, key="jul_sello")
        editorial = f.toggle("Toque editorial (papel y serif)", value=c["editorial"], key="jul_editorial")
        g, h, _ = st.columns([1, 1, 2])
        if g.button("Guardar para el equipo", icon=":material/save:", key="jul_guardar", type="primary"):
            plantillas_config.guardar("julito", {"papel": papel, "acento": acento, "filete": filete, "sello": sello,
                                                 "editorial": editorial},
                                      str(usuario.get("nombre") or usuario.get("email") or ""))
            config_julito.clear()
            st.session_state.pop("jul_previa", None)
            st.toast("Julito quedó actualizado para todo el equipo.")
            st.rerun()
        if h.button("Volver a la versión de fábrica", key="jul_fabrica"):
            plantillas_config.guardar("julito", dict(JULITO_DEFECTO), str(usuario.get("nombre") or usuario.get("email") or ""))
            config_julito.clear()
            st.session_state.pop("jul_previa", None)
            for k in ("jul_papel", "jul_acento", "jul_filete", "jul_sello", "jul_editorial"):
                st.session_state.pop(k, None)
            st.rerun()
        previa = {"papel": papel, "acento": acento, "filete": filete, "sello": sello, "editorial": editorial}
        if previa != c:
            st.session_state["jul_previa"] = previa  # solo en su sesión: el resto del equipo ve lo guardado
            st.caption(":material/visibility: Estás viendo la vista previa: todavía no se guardó para el equipo.")
        else:
            st.session_state.pop("jul_previa", None)
