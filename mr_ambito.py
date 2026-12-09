"""
Mr. Ámbito: el asistente flotante de la app (abajo a la derecha, en las cinco pestañas).

Responde en español rioplatense y, cuando el pedido lo amerita, actúa sobre la interfaz:
- crear_presentacion_completa: va a Comercial, elige la estética, arma un brief estructurado si la
  consigna fue corta, genera la presentación con generador_presentaciones.py y la deja en pantalla.
- editar_slides_actuales: cambia títulos y textos, suma, borra o mueve diapositivas de la presentación en curso
  (con «Deshacer» para volver atrás el último cambio).
- navegar_y_preparar: cambia de pestaña, prellena lo que se puede y dice qué archivo falta subir.

Motor: Gemini Flash Lite con respaldo en Flash (GEMINI_API_KEY, gemini-flash-lite-latest / gemini-flash-latest) con respuesta JSON estructurada. Todo lo pesado
(requests, el generador, la composición de diapositivas) se carga recién cuando alguien le escribe, así el
arranque de servidor.py y /health no cambian.
"""
from __future__ import annotations

import copy
import hashlib
import html
import json
import re
import sys
import time
import traceback
import uuid

import streamlit as st

# Flash Lite primero (responde en ~1 s); Flash queda de respaldo si el primero falla o agotó su cuota
MODELOS = ("gemini-flash-lite-latest", "gemini-flash-latest")
PESTANAS = {"guionado": "Analista Audio", "analista-editorial": "Analista Editorial", "contenidos": "Contenidos",
            "planilla": "Planilla",
            "comercial": "Comercial"}
# estética pedida → clave interna de comercial/diapositivas.py
ESTETICAS = {"ambito_general": "ambito", "comercial": "comercial", "conecta": "conecta", "impulsa": "impulsa",
             "enfoques": "enfoques"}
DENSIDADES = ["Ejecutivo / Conciso", "Estándar", "Detallado"]
HERRAMIENTAS = ["General redes (piloto)", "Jueves de CEOs"]
LAYOUTS = ["portada", "contenido_bullets", "dos_columnas", "dato_destacado", "cita", "cierre"]
CAMPOS_SLIDE = ("volanta", "titulo", "texto", "col1_titulo", "col1_texto", "col2_titulo", "col2_texto", "cifra",
                "cita", "autor")

# tres accesos rápidos por pestaña, siempre a mano encima de la caja de texto
SUGERENCIAS = {
    "guionado": ["¿Qué me falta cargar acá?", "Abrí mi último análisis", "Armame una propuesta estilo Ámbito"],
    "analista-editorial": ["¿Qué me falta cargar acá?", "¿Cómo envío una placa a la Planilla?", "Tirame un gancho comercial"],
    "contenidos": ["¿Qué me falta cargar acá?", "Preparame un carrusel de Jueves de CEOs", "Tirame un gancho comercial"],
    "planilla": ["¿Cómo cargo una pieza nueva?", "Llevame a armar una placa", "Tirame un gancho comercial"],
    "comercial": ["Armame una propuesta estilo Ámbito", "¿Qué me falta cargar acá?", "Tirame un gancho comercial"],
}
SALUDO = ("Buenas. Soy Mr. Ámbito: te armo una propuesta de punta a punta, te edito las slides o te llevo a la "
          "sección que necesites con todo listo. ¿Por dónde arrancamos?")

_TEXTO = {"type": "string"}
ESQUEMA = {
    "type": "object",
    "properties": {
        "respuesta": _TEXTO,
        "accion": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": ["ninguna", "crear_presentacion_completa", "editar_slides_actuales",
                                                     "deshacer_ultimo_cambio", "navegar_y_preparar"]},
                "estetica": {"type": "string", "enum": list(ESTETICAS)},
                "densidad": {"type": "string", "enum": DENSIDADES},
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
def instrucciones() -> str:
    """El system prompt de Mr. Ámbito: se arma una sola vez y queda en memoria."""
    return """Sos Mr. Ámbito, el copiloto editorial y comercial del equipo de Ámbito Financiero. Hablás como alguien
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

ESTA PLATAFORMA (cinco pestañas)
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
- comercial = "Comercial": del brief a una presentación 16:9 con las cinco estéticas, editable y
  descargable en .pptx y .pdf.

ACCIONES (campo "accion"; tipo "ninguna" si es charla o consulta)
- crear_presentacion_completa: piden armar una propuesta o presentación SOBRE UN TEMA concreto. Estética: la
  pedida; si no la dicen, "comercial" para anunciantes y "ambito_general" para lo institucional. "brief" es
  OBLIGATORIO y completo (150 a 300 palabras, texto plano): Cliente, Objetivo, Contexto, Qué proponemos,
  Formatos y entregables, Próximos pasos. Sin inventar cifras, precios, fechas, nombres ni contactos ("a
  confirmar"). Si no dicen de qué trata, no actúes: preguntá tema y cliente.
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
artificial, modelos ni quién armó una pieza."""


# ---------------------------------------------------------------- estado

def _s():
    s = st.session_state
    s.setdefault("mr_chat", [])
    s.setdefault("mr_abierto", False)
    return s


def aplicar_pendientes() -> None:
    """Al principio de cada corrida completa (antes de dibujar los widgets): lo que Mr. Ámbito dejó para prellenar."""
    for clave, valor in st.session_state.pop("mr_prellenar", {}).items():
        st.session_state[clave] = valor


def aviso_destino(pagina: str) -> None:
    """Aviso sutil en la vista a la que llevó Mr. Ámbito, para que se entienda qué cambió."""
    aviso = st.session_state.get("mr_aviso")
    if aviso and aviso.get("pagina") == pagina:
        st.session_state.pop("mr_aviso")
        st.markdown(f'<div class="amb-mr-aviso"><span class="amb-mr-mono">á</span>{html.escape(aviso["texto"])}</div>',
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
        campos = {k: d.get(k) for k in ("layout", *CAMPOS_SLIDE, "puntos") if d.get(k)}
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
    return "\n\n".join(partes)


@st.cache_resource(show_spinner=False)
def _conexion():
    """Una sola conexión HTTP con Google para todo el servidor (se reusa entre pedidos: sin handshake nuevo).
    requests se importa recién la primera vez que alguien le escribe a Mr. Ámbito."""
    import requests

    s = requests.Session()
    s.headers["Content-Type"] = "application/json"
    return s


_SIN_PENSAR: dict[str, bool] = {}  # modelo → acepta thinkingLevel "minimal" (se aprende en el primer pedido)
_SIN_CUOTA: dict[str, float] = {}  # modelo → cuándo agotó su cuota diaria (se saltea 15 minutos)


def _clave() -> str:
    """La clave de Gemini: variable de entorno (GEMINI_API_KEY o GOOGLE_API_KEY) o, si no, st.secrets."""
    import os

    valor = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    if not valor.strip():
        try:  # st.secrets explota si no hay secrets.toml
            valor = str(st.secrets.get("GEMINI_API_KEY", "") or "")
        except Exception:
            valor = ""
    return valor.strip().strip('"').strip("'").strip()


def _fallo(modelo: str, detalle: str) -> None:
    print(f"Mr. Ámbito: falló {modelo}: {detalle}", file=sys.stderr, flush=True)


def _mensaje_api(r) -> str:
    try:
        return str(r.json().get("error", {}).get("message") or r.text)
    except Exception:
        return r.text or ""


def _gemini(sistema: str, contenido: str, esquema: dict) -> dict:
    """Gemini con respuesta JSON y razonamiento mínimo (responde en uno o dos segundos).
    En un chat no se hace esperar: un reintento corto por modelo y, si falla, se pasa al siguiente."""
    import momentos_entrevista as me
    import requests

    clave = _clave()
    if not clave:
        raise RuntimeError("Falta configurar GEMINI_API_KEY")
    sesion = _conexion()
    config = {"responseMimeType": "application/json", "responseSchema": me._esquema_gemini(esquema),
              "maxOutputTokens": 8192}
    disponibles = [m for m in MODELOS if time.time() - _SIN_CUOTA.get(m, 0) > 900] or list(MODELOS)
    respuesta, fallos = None, []
    for modelo in disponibles:
        reintentos = 0
        while True:
            cuerpo = {"systemInstruction": {"parts": [{"text": sistema}]},
                      "contents": [{"role": "user", "parts": [{"text": contenido}]}],
                      "generationConfig": dict(config, **({"thinkingConfig": {"thinkingLevel": "minimal"}}
                                                          if _SIN_PENSAR.get(modelo, True) else {}))}
            try:
                r = sesion.post(me.GEMINI_URL.format(modelo), json=cuerpo, headers={"x-goog-api-key": clave},
                                timeout=(5, 20))
            except Exception as e:
                _fallo(modelo, e.__class__.__name__)
                if reintentos < 1:
                    reintentos += 1
                    time.sleep(0.3)
                    continue
                fallos.append(f"{modelo}: " + ("timeout" if isinstance(e, requests.exceptions.Timeout)
                                                else e.__class__.__name__))
                break
            if r.status_code == 200:
                respuesta = r
                break
            if r.status_code == 400 and _SIN_PENSAR.get(modelo, True):  # no acepta "minimal": se repite sin esa config
                _SIN_PENSAR[modelo] = False
                continue
            _fallo(modelo, f"HTTP {r.status_code}: {_mensaje_api(r)[:160]}")
            cuota = r.status_code == 429 and "quota" in r.text.lower()
            if cuota or r.status_code == 404:  # cuota del día agotada o modelo no disponible: se saltea 15 minutos
                _SIN_CUOTA[modelo] = time.time()
            elif r.status_code in (429, 500, 502, 503, 504) and reintentos < 1:
                reintentos += 1
                time.sleep(0.8)
                continue
            fallos.append(f"{modelo}: HTTP {r.status_code}")
            break
        if respuesta is not None:
            break
    if respuesta is None:
        detalle = "; ".join(fallos)
        error = RuntimeError("No se pudo conectar con Gemini \u00b7 " + detalle)
        error.detalle = detalle
        raise error
    datos = respuesta.json()
    candidato = (datos.get("candidates") or [{}])[0]
    texto = "".join(p.get("text", "") for p in candidato.get("content", {}).get("parts", []) if not p.get("thought"))
    uso = datos.get("usageMetadata", {})
    print(f"Mr. Ámbito: {datos.get('modelVersion', '?')} entrada={uso.get('promptTokenCount', 0)} "
          f"salida={uso.get('candidatesTokenCount', 0)} razonamiento={uso.get('thoughtsTokenCount', 0)}", flush=True)
    return json.loads(texto)


def _preguntar(pedido: str, pagina: str, extra: dict) -> dict:
    historia = "\n".join(f"{'Usuario' if m['rol'] == 'user' else 'Mr. Ámbito'}: {m['texto']}"
                         for m in st.session_state.mr_chat[-7:-1])  # los últimos 3 turnos
    contenido = (f"CONTEXTO DE LA APP\n{_contexto(pagina, extra)}\n\n"
                 + (f"CONVERSACIÓN PREVIA\n{historia}\n\n" if historia else "")
                 + f"PEDIDO\n{pedido}")
    return _gemini(instrucciones(), contenido, ESQUEMA)


def _explicar(error: Exception) -> str:
    t = str(error).lower()
    if "gemini_api_key" in t:
        return "Falta configurar la clave de Gemini en el servidor, así que todavía no puedo responder."
    if "quota" in t or "cuota" in t:
        mensaje = "Se agotó por ahora la cuota gratuita de Gemini. Probá de nuevo en un rato."
    elif "403" in t:
        mensaje = "Gemini rechazó la clave (403). Revisá GEMINI_API_KEY en la configuración de Render."
    elif "429" in t or "503" in t or "límite" in t or "mucho uso" in t:
        mensaje = "Gemini está con mucha demanda en este momento. Probá de nuevo en un minuto."
    elif "timeout" in t:
        mensaje = "Gemini tardó más de 20 segundos en responder. Probá de nuevo en un momento."
    elif "404" in t:
        mensaje = "El modelo de Gemini no está disponible (404). Hay que actualizar el nombre del modelo."
    elif "conectar" in t:
        mensaje = "No pude conectarme con el servicio. Revisá la conexión y probá de nuevo."
    else:
        mensaje = "Algo falló de mi lado. Probá de nuevo con otras palabras."
    resumen = (getattr(error, "detalle", "") or error.__class__.__name__)[:140]
    return f"{mensaje}{chr(10) * 2}_Detalle técnico: {resumen}_"


# ---------------------------------------------------------------- acciones

BRIEF_EXPANDIDO = """Escribí el brief de una propuesta comercial de Ámbito Financiero a partir del pedido. Texto plano,
en español rioplatense profesional, con estas secciones: Cliente, Objetivo, Contexto, Qué proponemos, Formatos y
entregables, Próximos pasos. Entre 150 y 300 palabras. Solo lo que surge del pedido y conocimiento general:
no inventes cifras, precios, fechas, nombres ni contactos (si faltan, poné "a confirmar")."""


def _expandir_brief(pedido: str) -> str:
    """Si la consigna llegó corta, la convierte en un brief estructurado (una sola llamada más)."""
    r = _gemini(BRIEF_EXPANDIDO, f"PEDIDO\n{pedido}",
                {"type": "object", "properties": {"brief": _TEXTO}, "required": ["brief"]})
    return (r.get("brief") or "").strip()


def _crear(a: dict, aviso: list, pedido: str = "") -> str:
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
        brief = _expandir_brief(f"{pedido}\n{brief}".strip()) or f"{pedido}\n{brief}".strip()
    deck = gp.generar(brief, densidad, dz.TEMAS[tema]["nombre"])
    if _deck():
        s.mr_deshacer = copy.deepcopy(_deck())
    s.pp_deck = deck
    s.mr_ultima_creacion = {"huella": huella, "hora": time.time()}
    s.mr_prellenar = {"pp_estetica": tema, "pp_densidad": densidad, "pp_brief": brief}
    aviso.append(("comercial", f"Mr. Ámbito armó esta presentación: {len(deck)} diapositivas con la estética "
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
    hechos = []
    # borrar de atrás para adelante, así los números de la lista que vio el modelo siguen valiendo
    ops = sorted(a.get("operaciones") or [], key=lambda o: (o.get("op") == "borrar", -int(o.get("indice") or 0)))
    for op in ops:
        i = int(op.get("indice") or 0) - 1
        tipo = op.get("op")
        if tipo == "modificar" and 0 <= i < len(nuevo):
            nuevo[i].update(_texto_op(op))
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
        return "No encontré qué cambiar. Decime el número de diapositiva y qué querés modificar."
    s.mr_deshacer = copy.deepcopy(deck)
    s.pp_deck = _renovar_ids(nuevo)
    aviso.append(("comercial", "Mr. Ámbito editó la presentación: " + ", ".join(hechos) + ". Podés deshacerlo desde el chat."))
    return "Hecho: " + ", ".join(hechos) + "."


def _deshacer(aviso: list) -> str:
    s = st.session_state
    anterior = s.pop("mr_deshacer", None)
    if not anterior:
        return "No hay un cambio para deshacer."
    s.pp_deck = _renovar_ids(anterior)
    aviso.append(("comercial", "Mr. Ámbito volvió la presentación a como estaba antes del último cambio."))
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
    aviso.append((destino, texto.replace("Te traje", "Mr. Ámbito te trajo")))
    return texto


# ---------------------------------------------------------------- panel

def _burbuja(m: dict) -> str:
    texto = html.escape(m["texto"]).replace("\n", "<br>")
    texto = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", texto)
    texto = re.sub(r"(?m)^_(.+)_$", r"<i>\1</i>", texto)
    if m["rol"] == "user":
        return f'<div class="amb-mr-fila amb-mr-fila-yo"><div class="amb-mr-msj amb-mr-yo">{texto}</div></div>'
    hecho = f'<div class="amb-mr-hecho">✓ {html.escape(m["hecho"])}</div>' if m.get("hecho") else ""
    return (f'<div class="amb-mr-fila"><span class="amb-mr-avatar" aria-hidden="true">á</span>'
            f'<div class="amb-mr-msj amb-mr-el">{texto}{hecho}</div></div>')


def _escribiendo(texto: str = "") -> str:
    """Los tres puntos de «está escribiendo» (y, si hace falta, qué está haciendo)."""
    detalle = f'<span class="amb-mr-hace">{html.escape(texto)}</span>' if texto else ""
    return (f'<div class="amb-mr-fila"><span class="amb-mr-avatar" aria-hidden="true">á</span>'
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
    aviso: list[tuple[str, str]] = []
    hecho = ""
    try:
        extra = contexto_app() if contexto_app else {}  # recién ahora: no se calcula en cada corrida
        if deshacer_directo:
            respuesta, hecho = "", _deshacer(aviso)
        else:
            r = _preguntar(pedido, pagina, extra)
            respuesta = (r.get("respuesta") or "").strip()
            a = r.get("accion") or {}
            print(f"Mr. Ámbito: acción {a.get('tipo')} (brief {len(a.get('brief') or '')} caracteres)", flush=True)
            tipo = a.get("tipo", "ninguna")
            if tipo == "crear_presentacion_completa":
                puntos.markdown(_escribiendo("Armando la presentación en Comercial…"), unsafe_allow_html=True)
                hecho = _crear(a, aviso, pedido)
            elif tipo == "editar_slides_actuales":
                hecho = _editar(a, aviso)
            elif tipo == "deshacer_ultimo_cambio":
                hecho = _deshacer(aviso)
            elif tipo == "navegar_y_preparar":
                hecho = _navegar(a, aviso, extra)
    except Exception as error:  # el detalle técnico va al registro, no al chat
        print(f"Mr. Ámbito: {type(error).__name__}: {error}", flush=True)
        print(traceback.format_exc(), file=sys.stderr, flush=True)
        mensaje = str(error) if error.__class__.__name__ == "ErrorGenerador" else _explicar(error)
        s.mr_chat.append({"rol": "assistant", "texto": mensaje})
        return
    s.mr_chat.append({"rol": "assistant", "texto": respuesta or hecho, "hecho": hecho if respuesta else ""})
    if aviso:
        destino, texto = aviso[-1]
        s.mr_aviso = {"pagina": destino, "texto": texto}
        if destino != pagina:
            st.switch_page(paginas[destino])
        st.rerun(scope="app")


@st.fragment
def panel(pagina: str, paginas: dict, contexto_app=None) -> None:
    """Lanzador flotante + panel. Es un fragmento: abrirlo, cerrarlo o charlar no vuelve a dibujar la página;
    la app entera se vuelve a dibujar solo cuando Mr. Ámbito cambia algo en otra pestaña o carga slides."""
    s = _s()
    with st.container(key="mr_ambito"):
        if s.mr_abierto:
            with st.container(key="mr_panel"):
                cab, limpiar, cerrar = st.columns([6, 1, 1], vertical_alignment="center", gap="small")
                cab.markdown('<div class="amb-mr-cab"><span class="amb-mr-mono">á</span><div><b>Mr. Ámbito</b>'
                             '<small>Copiloto editorial y comercial · Ámbito</small></div></div>',
                             unsafe_allow_html=True)
                if limpiar.button("↺", key="mr_limpiar", help="Empezar una conversación nueva"):
                    s.mr_chat = []
                    st.rerun(scope="fragment")
                if cerrar.button("✕", key="mr_cerrar", help="Cerrar"):
                    s.mr_abierto = False
                    st.rerun(scope="fragment")
                with st.container(key="mr_mensajes"):  # en columna invertida: queda pegado al último mensaje
                    estado = st.empty()  # primero en el código = abajo de todo en pantalla (los tres puntos)
                    historial = s.mr_chat[-30:] or [{"rol": "assistant", "texto": SALUDO}]
                    st.markdown("".join(_burbuja(m) for m in historial), unsafe_allow_html=True)
                elegido = None
                with st.container(key="mr_chips", horizontal=True, gap="small"):
                    for i, texto in enumerate(SUGERENCIAS.get(pagina, SUGERENCIAS["guionado"])):
                        if st.button(texto, key=f"mr_chip_{pagina}_{i}"):
                            elegido = texto
                    deshacer = bool(s.get("mr_deshacer")) and st.button("↶ Deshacer último cambio",
                                                                        key="mr_deshacer_btn")
                with st.form("mr_form", clear_on_submit=True, border=False):
                    c1, c2 = st.columns([6, 1], vertical_alignment="center", gap="small")
                    escrito = c1.text_input("Escribile a Mr. Ámbito", placeholder="Escribile a Mr. Ámbito…",
                                            label_visibility="collapsed")
                    enviar = c2.form_submit_button("↑", help="Enviar")
                pedido = elegido or (escrito if enviar else "")
                if deshacer:
                    pedido = "Deshacé el último cambio"
                if pedido:
                    with estado.container():
                        _procesar(pedido, pagina, contexto_app, paginas, deshacer_directo=deshacer)
                    st.rerun(scope="fragment")
        if not s.mr_abierto and st.button("Mr. Ámbito", key="mr_lanzador"):
            s.mr_abierto = True
            st.rerun(scope="fragment")
