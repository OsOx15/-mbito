"""
Mr. Ámbito: el asistente flotante de la app (abajo a la derecha, en las cuatro pestañas).

Responde en español rioplatense y, cuando el pedido lo amerita, actúa sobre la interfaz:
- crear_presentacion_completa: va a Comercial (Propuestas), elige la estética, arma un brief estructurado si la
  consigna fue corta, genera la presentación con generador_presentaciones.py y la deja en pantalla.
- editar_slides_actuales: cambia títulos y textos, suma, borra o mueve diapositivas de la presentación en curso
  (con «Deshacer» para volver atrás el último cambio).
- navegar_y_preparar: cambia de pestaña, prellena lo que se puede y dice qué archivo falta subir.

Motor: Gemini Flash (GEMINI_API_KEY, gemini-flash-latest) con respuesta JSON estructurada. Todo lo pesado
(requests, el generador, la composición de diapositivas) se carga recién cuando alguien le escribe, así el
arranque de servidor.py y /health no cambian.
"""
from __future__ import annotations

import copy
import hashlib
import html
import json
import re
import time
import uuid

import streamlit as st

# Flash primero; si su cuota diaria se agotó (la gratuita es de 20 pedidos por modelo), Flash Lite tiene la suya
MODELOS = ("gemini-flash-latest", "gemini-flash-lite-latest")
PESTANAS = {"guionado": "Analista online", "contenidos": "Contenidos", "planilla": "Planilla",
            "comercial": "Comercial (Propuestas)"}
# estética pedida → clave interna de comercial/diapositivas.py
ESTETICAS = {"ambito_general": "ambito", "comercial": "comercial", "conecta": "conecta", "impulsa": "impulsa",
             "enfoques": "enfoques"}
DENSIDADES = ["Ejecutivo / Conciso", "Estándar", "Detallado"]
HERRAMIENTAS = ["General redes (piloto)", "Jueves de CEOs"]
LAYOUTS = ["portada", "contenido_bullets", "dos_columnas", "dato_destacado", "cita", "cierre"]
CAMPOS_SLIDE = ("volanta", "titulo", "texto", "col1_titulo", "col1_texto", "col2_titulo", "col2_texto", "cifra",
                "cita", "autor")

# tres accesos rápidos por pestaña, para cuando el chat está vacío
SUGERENCIAS = {
    "guionado": ["¿Cómo analizo una entrevista?", "Abrí mi último análisis", "Armar propuesta estilo Ámbito"],
    "contenidos": ["Preparame un carrusel de Jueves de CEOs", "¿Qué necesito para una placa?",
                   "Armar propuesta estilo Ámbito"],
    "planilla": ["¿Cómo cargo una pieza nueva?", "Llevame a armar una placa", "Armar propuesta estilo Ámbito"],
    "comercial": ["Armar propuesta estilo Ámbito", "¿Qué datos faltan acá?", "Resumir última slide"],
}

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

INSTRUCCIONES = """Sos Mr. Ámbito, el asistente de la web interna del equipo de Ámbito Financiero (diario argentino de
economía y negocios). Hablás en español rioplatense profesional: breve, directo, cálido, sin emojis. Como máximo
3 oraciones en "respuesta", salvo que te pidan un resumen o una lista.

La web tiene cuatro pestañas:
- guionado = "Analista online": se sube el audio de una entrevista (.mp3 o .wav), se tocan "Analizar entrevista"
  y aparecen los mejores momentos para redes; después se ajustan por chat y se exportan a Word o Google Docs.
  También se puede abrir un análisis anterior. Hay una subpestaña con las reglas editoriales.
- contenidos = "Contenidos": herramientas de piezas para redes. "General redes (piloto)" (placas, carruseles,
  historias, portadas de reel) y "Jueves de CEOs" (carrusel, portada, placa con cita, historia y portada de
  YouTube). Se sube la foto y se escriben los textos adentro de la herramienta.
- planilla = "Planilla": la pauta compartida del mes (piezas en curso, listas y publicadas). Se carga una pieza
  con "+ Pieza nueva".
- comercial = "Comercial (Propuestas)": del brief a una presentación 16:9 con cinco estéticas (ambito_general,
  comercial, conecta, impulsa, enfoques), editable y descargable en .pptx y .pdf.

Acciones (campo "accion"; usá tipo "ninguna" si es solo una consulta):
- crear_presentacion_completa: cuando piden armar una propuesta o presentación SOBRE UN TEMA concreto.
  Elegí la estética pedida (si no la dicen: "comercial" para propuestas a anunciantes, "ambito_general" para lo
  institucional). En "brief" escribí un brief estructurado y completo en texto plano (Cliente, Objetivo,
  Contexto, Qué proponemos, Formatos o entregables, Próximos pasos), solo con lo que dijo el usuario y
  conocimiento general no numérico. No inventes cifras, precios, fechas, nombres ni contactos: si faltan, el
  brief dice "a confirmar". Si el pedido no dice de qué trata, no actúes: preguntá el tema y el cliente.
- editar_slides_actuales: cambios sobre la presentación en curso. Cada operación usa el número de diapositiva
  (desde 1) de la lista que te paso. "modificar": completá solo los campos que cambian. "agregar": la nueva va
  DESPUÉS de "indice" (0 = al principio) con su layout y textos. "borrar". "mover": a "nueva_posicion".
- deshacer_ultimo_cambio: si piden volver atrás el último cambio de la presentación.
- navegar_y_preparar: para ir a otra pestaña y dejarla lista. "destino" es la pestaña. En comercial podés
  prellenar "brief", "estetica" y "densidad" sin generar; en contenidos, "herramienta"; en guionado, "analisis"
  con el nombre EXACTO de un análisis guardado. En "falta_subir" decí qué archivo local tiene que subir la
  persona (ej. "el audio de la entrevista en .mp3", "la foto del entrevistado en .jpg o .png", "el brief en
  .docx"), o dejalo vacío.

En "respuesta" contá en una oración qué hiciste o vas a hacer. Nunca menciones inteligencia artificial, modelos
ni quién armó una pieza."""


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
        partes.append(f"Análisis abierto en Analista online: {extra['analisis_cargado']}.")
    if extra.get("analisis_guardados"):
        partes.append("Análisis guardados (del más nuevo al más viejo): " + "; ".join(extra["analisis_guardados"][:15]))
    return "\n\n".join(partes)


def _gemini(sistema: str, contenido: str, esquema: dict) -> dict:
    """Gemini Flash con respuesta JSON. En un chat no se hace esperar: un solo reintento corto si está saturado."""
    import os

    import requests  # recién acá: no pesa en el arranque

    import momentos_entrevista as me

    clave = os.getenv("GEMINI_API_KEY", "").strip().strip('"').strip("'")
    if not clave:
        raise RuntimeError("Falta configurar GEMINI_API_KEY")
    cuerpo = {"systemInstruction": {"parts": [{"text": sistema}]},
              "contents": [{"role": "user", "parts": [{"text": contenido}]}],
              "generationConfig": {"responseMimeType": "application/json",
                                   "responseSchema": me._esquema_gemini(esquema), "maxOutputTokens": 8192}}
    for modelo in MODELOS:
        for intento in range(2):
            try:
                r = requests.post(me.GEMINI_URL.format(modelo), json=cuerpo, headers={"x-goog-api-key": clave},
                                  timeout=90)
            except requests.RequestException as e:
                raise RuntimeError(f"No se pudo conectar con Gemini ({e.__class__.__name__})") from e
            cuota = r.status_code == 429 and "quota" in r.text.lower()
            if r.status_code not in (429, 500, 502, 503, 504) or cuota or intento == 1:
                break
            time.sleep(2)
        if not (cuota or r.status_code == 404):  # cuota del día agotada o modelo no habilitado: se prueba el otro
            break
        print(f"Mr. Ámbito: {modelo} sin cuota o no disponible ({r.status_code}), pruebo el siguiente", flush=True)
    if r.status_code != 200:
        raise RuntimeError(f"Gemini devolvió un error ({r.status_code}): {r.text[:200]}")
    candidato = (r.json().get("candidates") or [{}])[0]
    texto = "".join(p.get("text", "") for p in candidato.get("content", {}).get("parts", []) if not p.get("thought"))
    return json.loads(texto)


def _preguntar(pedido: str, pagina: str, extra: dict) -> dict:
    historia = "\n".join(f"{'Usuario' if m['rol'] == 'user' else 'Mr. Ámbito'}: {m['texto']}"
                         for m in st.session_state.mr_chat[-10:-1])
    contenido = (f"CONTEXTO DE LA APP\n{_contexto(pagina, extra)}\n\n"
                 + (f"CONVERSACIÓN PREVIA\n{historia}\n\n" if historia else "")
                 + f"PEDIDO\n{pedido}")
    return _gemini(INSTRUCCIONES, contenido, ESQUEMA)


def _explicar(error: Exception) -> str:
    t = str(error).lower()
    if "gemini_api_key" in t:
        return "Falta configurar la clave de Gemini en el servidor, así que todavía no puedo responder."
    if "quota" in t or "cuota" in t:
        return "Se agotó por ahora la cuota gratuita de Gemini. Probá de nuevo en un rato."
    if "429" in t or "503" in t or "límite" in t or "mucho uso" in t:
        return "Gemini está con mucha demanda en este momento. Probá de nuevo en un minuto."
    if "conectar" in t or "timeout" in t:
        return "No pude conectarme con el servicio. Revisá la conexión y probá de nuevo."
    return "Algo falló de mi lado. Probá de nuevo con otras palabras."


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
    clase = "amb-mr-yo" if m["rol"] == "user" else "amb-mr-el"
    hecho = f'<div class="amb-mr-hecho">✓ {html.escape(m["hecho"])}</div>' if m.get("hecho") else ""
    return f'<div class="amb-mr-msj {clase}">{texto}{hecho}</div>'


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
    aviso: list[tuple[str, str]] = []
    hecho = ""
    try:
        extra = contexto_app() if contexto_app else {}  # recién ahora: no se calcula en cada corrida
        if deshacer_directo:
            respuesta, hecho = "", _deshacer(aviso)
        else:
            with st.spinner("Pensando…"):
                r = _preguntar(pedido, pagina, extra)
            respuesta = (r.get("respuesta") or "").strip()
            a = r.get("accion") or {}
            print(f"Mr. Ámbito: acción {a.get('tipo')} (brief {len(a.get('brief') or '')} caracteres)", flush=True)
            tipo = a.get("tipo", "ninguna")
            if tipo == "crear_presentacion_completa":
                with st.spinner("Armando la presentación en Comercial…"):
                    hecho = _crear(a, aviso, pedido)
            elif tipo == "editar_slides_actuales":
                hecho = _editar(a, aviso)
            elif tipo == "deshacer_ultimo_cambio":
                hecho = _deshacer(aviso)
            elif tipo == "navegar_y_preparar":
                hecho = _navegar(a, aviso, extra)
    except Exception as error:  # el detalle técnico va al registro, no al chat
        print(f"Mr. Ámbito: {type(error).__name__}: {error}", flush=True)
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
    """Lanzador flotante + panel. Es un fragmento: abrirlo, cerrarlo o escribirle no vuelve a dibujar la página."""
    s = _s()
    with st.container(key="mr_ambito"):
        if s.mr_abierto:
            with st.container(key="mr_panel"):
                cab1, cab2 = st.columns([5, 1], vertical_alignment="center")
                cab1.markdown('<div class="amb-mr-cab"><span class="amb-mr-mono">á</span><div><b>Mr. Ámbito</b>'
                              '<small>Te ayuda a moverte y a armar propuestas</small></div></div>',
                              unsafe_allow_html=True)
                if cab2.button("✕", key="mr_cerrar", help="Cerrar"):
                    s.mr_abierto = False
                    st.rerun(scope="fragment")
                with st.container(key="mr_mensajes"):  # en columna invertida: queda pegado al último mensaje
                    estado = st.empty()  # primero en el código = abajo de todo en pantalla (el «Pensando…»)
                    if not s.mr_chat:
                        st.markdown('<div class="amb-mr-msj amb-mr-el">Hola. Puedo armarte una propuesta completa, '
                                    'editar las diapositivas o llevarte a otra sección con todo listo. '
                                    '¿Qué necesitás?</div>', unsafe_allow_html=True)
                    else:
                        st.markdown("".join(_burbuja(m) for m in s.mr_chat[-30:]), unsafe_allow_html=True)
                elegido = None
                if not s.mr_chat:
                    with st.container(key="mr_chips"):
                        for i, texto in enumerate(SUGERENCIAS.get(pagina, SUGERENCIAS["guionado"])):
                            if st.button(texto, key=f"mr_chip_{pagina}_{i}"):
                                elegido = texto
                deshacer = False
                if s.get("mr_deshacer"):
                    deshacer = st.button("↶ Deshacer el último cambio", key="mr_deshacer_btn")
                with st.form("mr_form", clear_on_submit=True, border=False):
                    c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
                    escrito = c1.text_input("Escribile a Mr. Ámbito", placeholder="Pedile algo…",
                                            label_visibility="collapsed")
                    enviar = c2.form_submit_button("➤", help="Enviar")
                pedido = elegido or (escrito if enviar else "")
                if deshacer:
                    pedido = "Deshacé el último cambio"
                if pedido:
                    with estado.container():
                        _procesar(pedido, pagina, contexto_app, paginas, deshacer_directo=deshacer)
                    st.rerun(scope="fragment")
        etiqueta = "Cerrar" if s.mr_abierto else "Mr. Ámbito"
        if st.button(etiqueta, key="mr_lanzador", help="Asistente de la web"):
            s.mr_abierto = not s.mr_abierto
            st.rerun(scope="fragment")
