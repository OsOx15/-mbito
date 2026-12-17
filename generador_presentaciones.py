"""
Motor del generador de presentaciones (pestaña Comercial · Propuestas).

La propuesta tiene una estructura fija de 10 bloques (0 portada … 10 acción opcional). El modelo escribe solo los
TEXTOS de cada bloque (cliente central services/ai_client.py, perfil «comercial»: solo Google, nada sale a otros
proveedores); la cantidad de cada activo, la tabla de entregables (bloque 9) y las etapas las calcula Python con
REGLAS_ENTREGABLES, y consistencia() corrige cualquier número de la prosa que no coincida con esa tabla.
El diseño (colores, tipografías, logos) no lo decide el modelo: lo aplica comercial/diapositivas.py.

Todo se carga recién al usarlo (python-docx, el cliente de IA), así no frena el arranque de servidor.py.
"""
from __future__ import annotations

import copy
import datetime
import io
import re
import uuid

LAYOUTS = ("portada", "contenido_bullets", "dos_columnas", "dato_destacado", "datos", "cita", "cierre", "cronograma",
           "tabla")
NOMBRES_LAYOUT = {
    "portada": "Portada",
    "contenido_bullets": "Contenido con puntos",
    "dos_columnas": "Dos columnas",
    "dato_destacado": "Dato destacado",
    "datos": "Cifras en grilla",
    "cita": "Cita",
    "cierre": "Cierre",
    "cronograma": "Cronograma por etapas",
    "tabla": "Tabla",
}
NOMBRES_BLOQUE = {
    0: "Portada", 1: "Objetivo", 2: "Concepto creativo", 3: "Propuesta de contenidos", 4: "Público objetivo",
    5: "Cronograma", 6: "Producción y coordinación", 7: "Medición de resultados", 8: "Propuesta de valor",
    9: "Resumen de entregables", 10: "Acción adicional opcional",
}
# densidad -> (puntos por lista, entregables que escribe el modelo por etapa, indicación para el modelo)
DENSIDADES = {
    "Ejecutivo / Conciso": "Ejecutiva: textos muy cortos (una o dos frases por campo) y 3 puntos por lista.",
    "Estándar": "Estándar: textos de dos o tres frases y 4 puntos por lista.",
    "Detallado": "Detallada: textos más completos (tres o cuatro frases) y 5 puntos por lista.",
}
PUNTOS_POR_DENSIDAD = {"Ejecutivo / Conciso": 3, "Estándar": 4, "Detallado": 5}
ENTREGABLES_POR_ETAPA = {"Ejecutivo / Conciso": 2, "Estándar": 3, "Detallado": 4}
MAX_DIAPOSITIVAS = 30
MAX_SLIDES_DEFECTO = 6  # tope por defecto de la propuesta generada (con portada y cierre); más, solo si se pide

# ---------------------------------------------------------------- catálogo de activos y entregables

REDES = ("LinkedIn", "Instagram", "Facebook", "X")
ACCIONES = ("Ámbito Conecta", "Enfoques")
NOMBRES_ACTIVO = {
    "historias": "Historias que Inspiran · Branded Content",
    "jueves": "Entrevista Jueves de CEOs",
    "especial": "Especial Digital en ambito.com",
    "redes": "Amplificación en redes",
}
TIPOS_ACTIVO = ("historias", "jueves", "especial", "redes")

# Reglas de cálculo del bloque 9 (Resumen de entregables). Para cambiar una regla se toca solo este diccionario.
REGLAS_ENTREGABLES = {
    # cápsulas audiovisuales para redes que salen de cada entrevista de Jueves de CEOs
    "capsulas_por_entrevista": 2,
    # Especial Digital en ambito.com: siempre una pieza, se tilde la cantidad que se tilde
    "especial_digital": 1,
    # publicaciones en cada red tildada = notas + entrevistas + (esta cantidad si hay Especial Digital)
    "publicaciones_por_especial": 1,
    # informes de resultados: uno por etapa; y un reporte final consolidado al cierre
    "informes_por_etapa": 1,
    "reporte_final": 1,
    # acción presencial (Ámbito Conecta o ciclo Enfoques): una, y va marcada como opcional
    "accion_presencial": 1,
}
ETIQUETAS_ENTREGABLE = {
    "historias": "Notas «Historias que Inspiran»",
    "jueves": "Entrevistas «Jueves de CEOs»",
    "capsulas": "Cápsulas audiovisuales para redes",
    "especial": "Especial Digital en ambito.com",
    "informes": "Informes de resultados por etapa",
    "reporte": "Reporte final consolidado",
    "Ámbito Conecta": "Encuentro Ámbito Conecta (opcional)",
    "Enfoques": "Ciclo Enfoques (opcional)",
}
RANGOS = {"historias": (1, 60), "jueves": (1, 10)}


def _entero(v, defecto: int = 0) -> int:
    try:
        return int(float(str(v).replace(",", ".")))
    except (TypeError, ValueError):
        return defecto


def entregables(activos, etapas, redes_lista, presencial) -> list[tuple[str, int]]:
    """Filas (formato, cantidad) del bloque 9, en orden fijo. Función pura: no toca IA ni pantalla.

    activos: lista de {"tipo", "cantidad"} (o dict tipo -> cantidad) con historias / jueves / especial;
    etapas: cantidad de etapas (o la lista de etapas); redes_lista: redes tildadas; presencial: None,
    «Ámbito Conecta» o «Enfoques»."""
    if isinstance(activos, dict):
        cant = {k: _entero(v) for k, v in activos.items() if v}
    else:
        cant = {a.get("tipo"): _entero(a.get("cantidad")) for a in (activos or []) if isinstance(a, dict)}
    n_etapas = etapas if isinstance(etapas, int) else len(etapas or [])
    notas = max(cant.get("historias", 0), 0)
    entrevistas = max(cant.get("jueves", 0), 0)
    especial = REGLAS_ENTREGABLES["especial_digital"] if cant.get("especial") else 0
    filas: list[tuple[str, int]] = []
    if notas:
        filas.append((ETIQUETAS_ENTREGABLE["historias"], notas))
    if entrevistas:
        filas.append((ETIQUETAS_ENTREGABLE["jueves"], entrevistas))
        filas.append((ETIQUETAS_ENTREGABLE["capsulas"], entrevistas * REGLAS_ENTREGABLES["capsulas_por_entrevista"]))
    if especial:
        filas.append((ETIQUETAS_ENTREGABLE["especial"], especial))
    por_red = notas + entrevistas + (REGLAS_ENTREGABLES["publicaciones_por_especial"] if especial else 0)
    if por_red:
        for red in REDES:  # orden fijo
            if red in (redes_lista or []):
                filas.append((f"Publicaciones en {red}", por_red))
    if n_etapas:
        filas.append((ETIQUETAS_ENTREGABLE["informes"], n_etapas * REGLAS_ENTREGABLES["informes_por_etapa"]))
        filas.append((ETIQUETAS_ENTREGABLE["reporte"], REGLAS_ENTREGABLES["reporte_final"]))
    if presencial in ACCIONES:
        filas.append((ETIQUETAS_ENTREGABLE[presencial], REGLAS_ENTREGABLES["accion_presencial"]))
    return filas


def catalogo_normalizado(cat: dict | None) -> dict | None:
    """El catálogo de la pantalla (claves sin prefijo) en forma de trabajo; None si no hay ningún activo tildado
    (modo libre: el modelo propone los activos)."""
    if not cat:
        return None
    activos = []
    if cat.get("historias"):
        activos.append({"tipo": "historias", "cantidad": min(max(_entero(cat.get("historias_n"), 6), 1), 60)})
    if cat.get("jueves"):
        activos.append({"tipo": "jueves", "cantidad": min(max(_entero(cat.get("jueves_n"), 1), 1), 10)})
    if cat.get("especial"):
        activos.append({"tipo": "especial", "cantidad": REGLAS_ENTREGABLES["especial_digital"]})
    redes = [r for r in REDES if r in (cat.get("redes_lista") or [])] if cat.get("redes") else []
    presencial = cat.get("presencial_tipo") if cat.get("presencial") and cat.get("presencial_tipo") in ACCIONES else None
    if cat.get("presencial") and not presencial:
        presencial = ACCIONES[0]
    if not (activos or redes or presencial):
        return None
    etapas = min(max(_entero(cat.get("etapas"), 2), 1), 3)
    # libre: no hay ningún activo de contenido tildado (solo, a lo sumo, la acción presencial): el modelo propone los
    # activos y las etapas; la acción presencial tildada se respeta igual
    return {"activos": activos, "redes_lista": redes, "presencial": presencial, "etapas": etapas,
            "libre": not (activos or redes)}


def entregables_de_catalogo(cat: dict | None, n_etapas: int | None = None) -> list[tuple[str, int]] | None:
    """Tabla de entregables a partir del catálogo de la pantalla (None si el catálogo está vacío)."""
    c = catalogo_normalizado(cat)
    if not c or c["libre"]:
        return None
    return entregables(c["activos"], n_etapas or c["etapas"], c["redes_lista"], c["presencial"])


# ---------------------------------------------------------------- esquema y prompt

_S = {"type": "STRING"}
_LISTA = {"type": "ARRAY", "items": {"type": "STRING"}}


def _obj(propiedades: dict, requeridos: list[str] | None = None) -> dict:
    return {"type": "OBJECT", "properties": propiedades, "required": requeridos or list(propiedades)}


def esquema(con_accion: bool = True) -> dict:
    """Esquema de salida del modelo, por bloque (no por diapositiva). El bloque 9 no lo escribe el modelo."""
    props = {
        "cliente": _S, "anio": {"type": "INTEGER"}, "claim": _S, "subtitulo": _S,
        "objetivo": _obj({"titulo": _S, "texto": _S, "puntos": _LISTA}),
        "concepto": _obj({"claim_paraguas": _S, "narrativa": _S}),
        "activos": {"type": "ARRAY", "items": _obj({
            "tipo": {"type": "STRING", "enum": list(TIPOS_ACTIVO)}, "cantidad": {"type": "INTEGER"},
            "enfoque": _S, "produccion": _S, "amplificacion": _S, "redes": _LISTA,
        }, ["tipo", "cantidad", "enfoque", "produccion", "amplificacion"])},
        "publico": _obj({"perfiles": _LISTA, "geografia": _S}),
        "etapas": {"type": "ARRAY", "items": _obj({"nombre": _S, "periodo": _S, "entregables": _LISTA})},
        "roles": _obj({"ambito": _LISTA, "cliente": _LISTA}),
        "kpis": {"type": "ARRAY", "items": _obj({"formato": _S, "indicadores": _S})},
        "cadencia_informes": _S,
        "valor": _obj({"titulo": _S, "texto": _S}),
    }
    requeridos = list(props)
    if con_accion:
        props["accion_opcional"] = _obj({"tipo": {"type": "STRING", "enum": list(ACCIONES)}, "titulo": _S, "texto": _S})
        if con_accion == "obligatoria":
            requeridos.append("accion_opcional")
    return {"type": "OBJECT", "properties": props, "required": requeridos, "propertyOrdering": list(props)}


INSTRUCCIONES = """Sos el redactor comercial de Ámbito Financiero (diario argentino de economía y negocios).
Con el brief que te pasan escribís los textos de una propuesta integral para un anunciante. La propuesta tiene una
estructura FIJA de bloques; vos escribís el contenido de cada uno y la app arma el diseño, las cantidades y la tabla
de entregables.

Tono: institucional, claro y sobrio, en español de Argentina. Hablás a un cliente que quiere posicionarse frente a la
comunidad de Ámbito: empresarios, ejecutivos, inversores y decisores. Sin emojis, sin exclamaciones.
Densidad pedida: {densidad}

Bloques (cada uno es un campo del JSON):
0. Portada: cliente, año de la campaña, claim rector (una frase corta, potente) y subtítulo de propuesta integral.
1. Objetivo (objetivo): posicionamiento del cliente frente a la comunidad de Ámbito (empresarios, ejecutivos, inversores,
   decisores) y construcción de valor y oportunidades. titulo, texto y puntos.
2. Concepto creativo (concepto): claim paraguas (frase corta) y narrativa editorial común que unifica toda la campaña.
3. Propuesta de contenidos (activos): ecosistema de activos de Ámbito: Historias que Inspiran / Branded Content, Entrevista
   Jueves de CEOs, Especial Digital en ambito.com y Amplificación segmentada en LinkedIn, Instagram, Facebook y X. Por
   cada activo: enfoque editorial, alcance de producción y amplificación (una o dos frases cada uno).
4. Público objetivo (publico): perfiles (CEOs, inversores, emprendedores, talento, sector productivo, según el brief) y
   recorte geográfico.
5. Cronograma (etapas): etapas o meses con entregables concretos por fase. nombre, periodo y entregables de cada etapa.
6. Producción y coordinación (roles): qué ejecuta Ámbito y qué aporta el cliente.
7. Medición (kpis, cadencia_informes): KPIs por formato (lectura y usuarios en web, alcance e interacción en redes,
   reproducciones en video) y cadencia de los informes.
8. Propuesta de valor (valor): Ámbito como plataforma de vinculación y credibilidad editorial, más allá de la pauta
   tradicional.
10. Acción adicional opcional (accion_opcional): una acción presencial o de relacionamiento (Ámbito Conecta o ciclo Enfoques).
(El bloque 9, Resumen de entregables, NO lo escribís: lo calcula la app.)

Reglas:
- Usá solo información del brief y conocimiento general de Ámbito. No inventes cifras de inversión, precios, métricas
  ni resultados esperados que no estén en el brief; tampoco nombres, fechas ni contactos.
- NO escribas cantidades de entregables en ningún texto (nada de «12 notas», «3 entrevistas», «dos cápsulas»): decí «la
  serie de notas», «las entrevistas», «las cápsulas». Las cantidades las pone el sistema y todo número que escribas se
  va a descartar. Lo mismo vale para la cantidad de etapas: no la nombres en la prosa.
- Los entregables de cada etapa son frases cortas (hasta 12 palabras) sin números de cantidad. No escribas allí el informe de
  resultados ni el reporte final: los suma el sistema.
- Títulos y claims de hasta 9 palabras; puntos de hasta 18 palabras, sin punto final.
- No menciones inteligencia artificial ni quién armó la propuesta.
{catalogo}"""

CATALOGO_LIBRE = """
Catálogo: el cliente no marcó activos, elegí vos los que mejor sirvan al brief (entre historias, jueves, especial y
redes). En «activos» devolvé cada uno con su «cantidad» (historias: entre 1 y 60, jueves: entre 1 y 10, especial: 1,
redes: 1; si el brief no la dice, proponé una razonable y modesta). En «redes» de ese activo, las redes elegidas entre
LinkedIn, Instagram, Facebook y X. Decidí también la cantidad de etapas (entre 1 y 3). Sumá «accion_opcional» solo si
el brief la sugiere o si suma claramente."""

CATALOGO_FIJO = """
Catálogo cerrado del cliente: en «activos» devolvé EXACTAMENTE los activos listados en el pedido, con la cantidad
indicada en «cantidad» (no sumes ni quites activos). Escribí para cada uno el enfoque, la producción y la amplificación.
La cantidad de etapas es la indicada en el pedido: devolvé exactamente esa cantidad en «etapas».
{accion}"""


class ErrorGenerador(RuntimeError):
    """Error con un mensaje para mostrarle a la persona tal cual."""


def texto_de_docx(datos: bytes) -> str:
    """Texto de un .docx: párrafos y tablas, en orden."""
    from docx import Document

    doc = Document(io.BytesIO(datos))
    partes: list[str] = []
    cuerpo = doc.element.body
    for hijo in cuerpo.iterchildren():
        etiqueta = hijo.tag.rsplit("}", 1)[-1]
        if etiqueta == "p":
            texto = "".join(t.text or "" for t in hijo.iter() if t.tag.endswith("}t")).strip()
            if texto:
                partes.append(texto)
        elif etiqueta == "tbl":
            for fila in hijo.iter():
                if fila.tag.endswith("}tr"):
                    celdas = []
                    for celda in fila.iterchildren():
                        if celda.tag.endswith("}tc"):
                            celdas.append(" ".join((t.text or "") for t in celda.iter() if t.tag.endswith("}t")).strip())
                    if any(celdas):
                        partes.append(" | ".join(celdas))
    return "\n".join(partes)


def nueva_diapositiva(layout: str = "contenido_bullets", **campos) -> dict:
    d = {"id": uuid.uuid4().hex[:10], "layout": layout if layout in LAYOUTS else "contenido_bullets",
         "volanta": "", "titulo": "", "enfasis": "", "texto": "", "puntos": [], "col1_titulo": "", "col1_texto": "",
         "col2_titulo": "", "col2_texto": "", "cifra": "", "kpis": [], "cita": "", "autor": "", "bloque": None,
         "filas": [], "encabezados": [], "etapas": [], "imagen": None}
    for k, v in campos.items():
        if k in d and k not in ("id", "imagen"):
            d[k] = copy.deepcopy(v)
    return d


def normalizar(datos: dict) -> list[dict]:
    """Pasa una lista de diapositivas (crudas) a la de la app: portada primero y cierre al final. No cambia el
    orden ni recorta lo que ya viene armado por bloques."""
    diapositivas = []
    for crudo in (datos.get("diapositivas") or [])[:MAX_DIAPOSITIVAS]:
        if not isinstance(crudo, dict):
            continue
        campos = {k: (str(v).strip() if isinstance(v, str) else v) for k, v in crudo.items()}
        campos["puntos"] = [str(p).strip().rstrip(".") for p in (crudo.get("puntos") or []) if str(p).strip()]
        layout = campos.pop("layout", "")
        diapositivas.append(nueva_diapositiva(layout if isinstance(layout, str) else "", **campos))
    titulo = str(datos.get("titulo_presentacion") or "").strip()
    if not diapositivas or diapositivas[0]["layout"] != "portada":
        diapositivas.insert(0, nueva_diapositiva("portada", titulo=titulo or "Propuesta", bloque=0))
    if len(diapositivas) < 2 or diapositivas[-1]["layout"] != "cierre":
        diapositivas.append(nueva_diapositiva("cierre", titulo="Gracias"))
    return diapositivas


# ---------------------------------------------------------------- texto: listas, plurales, alcance

def _t(v) -> str:
    return v.strip() if isinstance(v, str) else ""


def _lista(v, maximo: int | None = None) -> list[str]:
    salida = [str(p).strip().rstrip(".") for p in (v or []) if isinstance(p, (str, int, float)) and str(p).strip()]
    return salida[:maximo] if maximo else salida


def _unir(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " y " + items[-1]


def _plural(n: int, singular: str, plural: str) -> str:
    return singular if n == 1 else plural


def _alcance(tipo: str, cantidad: int, redes: list[str], por_red: int) -> str:
    amplif = f" · amplificación en {_unir(redes)}" if redes else ""
    if tipo == "historias":
        return (f"{cantidad} {_plural(cantidad, 'nota', 'notas')} de branded content · publicación en ambito.com"
                + amplif)
    if tipo == "jueves":
        caps = cantidad * REGLAS_ENTREGABLES["capsulas_por_entrevista"]
        return (f"{cantidad} {_plural(cantidad, 'entrevista', 'entrevistas')} de Jueves de CEOs · {caps} "
                f"{_plural(caps, 'cápsula', 'cápsulas')} audiovisuales para redes" + amplif)
    if tipo == "especial":
        return "1 especial digital en ambito.com" + amplif
    return (f"{por_red} {_plural(por_red, 'publicación', 'publicaciones')} en cada red "
            f"({por_red * len(redes)} en total): {_unir(redes)}")


_GENERICO = {
    "historias": ("Historias de empresas y liderazgos con mirada periodística, ligadas al concepto de la campaña.",
                  "Producción editorial completa a cargo de Ámbito: investigación, redacción, edición y fotografía.",
                  "Publicación destacada en ambito.com y difusión en los canales de Ámbito."),
    "jueves": ("Conversación con un referente del cliente, en el formato de Jueves de CEOs.",
               "Grabación y edición de la entrevista y de las cápsulas audiovisuales para redes.",
               "Difusión de la entrevista y de las cápsulas en los canales de Ámbito."),
    "especial": ("Una pieza digital que reúne el concepto de la campaña en un único recorrido de lectura.",
                 "Diseño y producción del especial a cargo de Ámbito.",
                 "Visibilidad destacada en ambito.com y difusión en redes."),
    "redes": ("Contenidos adaptados al lenguaje de cada red y al perfil de la audiencia.",
              "Adaptación de las piezas a cada formato.",
              "Amplificación segmentada hacia decisores, empresarios e inversores."),
}


# ---------------------------------------------------------------- validación y armado del deck

def completar(datos: dict, catalogo: dict | None, densidad: str = "Estándar") -> dict:
    """Valida lo que devolvió el modelo (también en la ruta de Gemini) y lo completa: bloques presentes, etapas
    exactas, activos y cantidades forzados al catálogo cuando existe. Devuelve la estructura de trabajo."""
    datos = datos if isinstance(datos, dict) else {}
    maxp = PUNTOS_POR_DENSIDAD.get(densidad, 4)
    max_ent = ENTREGABLES_POR_ETAPA.get(densidad, 3)
    anio = _entero(datos.get("anio"))
    if not 2000 <= anio <= 2100:
        anio = datetime.date.today().year
    cliente = _t(datos.get("cliente")) or "Cliente"

    # --- activos (el modelo aporta los textos; tipo y cantidad los pone Python cuando hay catálogo)
    del_modelo = {}
    for a in datos.get("activos") or []:
        if isinstance(a, dict) and a.get("tipo") in TIPOS_ACTIVO and a["tipo"] not in del_modelo:
            del_modelo[a["tipo"]] = a
    if catalogo and not catalogo["libre"]:
        activos_cat = list(catalogo["activos"])
        redes_lista = list(catalogo["redes_lista"])
        presencial = catalogo["presencial"]
        n_etapas = catalogo["etapas"]
    else:  # modo libre: lo que propuso el modelo, acotado
        activos_cat = []
        for tipo in ("historias", "jueves", "especial"):
            if tipo in del_modelo:
                if tipo == "especial":
                    cantidad = REGLAS_ENTREGABLES["especial_digital"]
                else:
                    lo, hi = RANGOS[tipo]
                    cantidad = min(max(_entero(del_modelo[tipo].get("cantidad"), lo), lo), hi)
                activos_cat.append({"tipo": tipo, "cantidad": cantidad})
        if "redes" in del_modelo:
            elegidas = [r for r in REDES if r in (del_modelo["redes"].get("redes") or [])]
            redes_lista = elegidas or list(REDES)
        else:
            redes_lista = []
        if not activos_cat and not redes_lista:  # el modelo no propuso nada: un mínimo institucional
            activos_cat = [{"tipo": "historias", "cantidad": 6}, {"tipo": "jueves", "cantidad": 1}]
            redes_lista = list(REDES)
        accion = datos.get("accion_opcional") if isinstance(datos.get("accion_opcional"), dict) else {}
        presencial = accion.get("tipo") if accion.get("tipo") in ACCIONES and _t(accion.get("titulo")) else None
        if catalogo and catalogo["presencial"]:  # tildada en pantalla: manda la pantalla
            presencial = catalogo["presencial"]
        n_etapas = min(max(len(datos.get("etapas") or []), 1), 3) if datos.get("etapas") else 2
    tabla = entregables(activos_cat, n_etapas, redes_lista, presencial)
    notas = next((c for f, c in tabla if f == ETIQUETAS_ENTREGABLE["historias"]), 0)
    entrevistas = next((c for f, c in tabla if f == ETIQUETAS_ENTREGABLE["jueves"]), 0)
    por_red = next((c for f, c in tabla if f.startswith("Publicaciones en ")), 0)

    activos = []
    lista_final = list(activos_cat) + ([{"tipo": "redes", "cantidad": 1}] if redes_lista and por_red else [])
    for a in lista_final:
        tipo = a["tipo"]
        m = del_modelo.get(tipo, {})
        g = _GENERICO[tipo]
        activos.append({
            "tipo": tipo, "cantidad": a["cantidad"],
            "nombre": NOMBRES_ACTIVO[tipo],
            "enfoque": _t(m.get("enfoque")) or g[0],
            "produccion": _t(m.get("produccion")) or g[1],
            "amplificacion": _t(m.get("amplificacion")) or g[2],
            "alcance": _alcance(tipo, a["cantidad"], redes_lista if tipo != "redes" else redes_lista, por_red),
        })
    # --- etapas: exactamente N; Python suma los informes
    etapas = []
    crudas = [e for e in (datos.get("etapas") or []) if isinstance(e, dict)][:n_etapas]
    for i in range(n_etapas):
        e = crudas[i] if i < len(crudas) else {}
        ent = _lista(e.get("entregables"), max_ent)
        ent.append("Informe de resultados de la etapa")
        if i == n_etapas - 1:
            ent.append("Reporte final consolidado")
        etapas.append({"nombre": _t(e.get("nombre")) or f"Etapa {i + 1}", "periodo": _t(e.get("periodo")),
                       "entregables": ent})
    roles = datos.get("roles") if isinstance(datos.get("roles"), dict) else {}
    obj = datos.get("objetivo") if isinstance(datos.get("objetivo"), dict) else {}
    con = datos.get("concepto") if isinstance(datos.get("concepto"), dict) else {}
    pub = datos.get("publico") if isinstance(datos.get("publico"), dict) else {}
    val = datos.get("valor") if isinstance(datos.get("valor"), dict) else {}
    kpis = [{"formato": _t(k.get("formato")), "indicadores": _t(k.get("indicadores"))}
            for k in (datos.get("kpis") or []) if isinstance(k, dict) and _t(k.get("formato"))]
    accion = datos.get("accion_opcional") if isinstance(datos.get("accion_opcional"), dict) else {}
    accion_ok = None
    if presencial:
        accion_ok = {"tipo": presencial,
                     "titulo": _t(accion.get("titulo")) if accion.get("tipo") == presencial and _t(accion.get("titulo"))
                     else ETIQUETAS_ENTREGABLE[presencial].replace(" (opcional)", ""),
                     "texto": _t(accion.get("texto")) if accion.get("tipo") == presencial else ""}
    return {
        "cliente": cliente, "anio": anio, "claim": _t(datos.get("claim")), "subtitulo": _t(datos.get("subtitulo")),
        "objetivo": {"titulo": _t(obj.get("titulo")) or "Objetivo de la propuesta", "texto": _t(obj.get("texto")),
                     "puntos": _lista(obj.get("puntos"), maxp)},
        "concepto": {"claim_paraguas": _t(con.get("claim_paraguas")), "narrativa": _t(con.get("narrativa"))},
        "activos": activos, "redes_lista": redes_lista, "etapas": etapas,
        "publico": {"perfiles": _lista(pub.get("perfiles"), maxp), "geografia": _t(pub.get("geografia"))},
        "roles": {"ambito": _lista(roles.get("ambito"), maxp + 1), "cliente": _lista(roles.get("cliente"), maxp + 1)},
        "kpis": kpis[:maxp + 1], "cadencia_informes": _t(datos.get("cadencia_informes")),
        "valor": {"titulo": _t(val.get("titulo")) or "Más que pauta tradicional", "texto": _t(val.get("texto"))},
        "accion_opcional": accion_ok, "entregables": tabla, "_conteos": (notas, entrevistas, por_red),
    }


def _bullets(items: list[str]) -> str:
    return "\n".join(f"• {i}" for i in items)


def bloques_a_diapositivas(datos: dict, entregables_: list[tuple[str, int]]) -> list[dict]:
    """De la estructura de 10 bloques (ya validada por completar) a la lista de diapositivas, con `bloque` 0-10."""
    d = datos
    sl = []
    claim_sub = "\n".join(x for x in (d["claim"], d["subtitulo"]) if x)
    sl.append(nueva_diapositiva("portada", bloque=0, volanta="Propuesta integral",
                                titulo=f"{d['cliente']} – Ámbito {d['anio']}", texto=claim_sub))
    sl.append(nueva_diapositiva("contenido_bullets", bloque=1, volanta="Objetivo", titulo=d["objetivo"]["titulo"],
                                texto=d["objetivo"]["texto"], puntos=d["objetivo"]["puntos"]))
    sl.append(nueva_diapositiva("contenido_bullets", bloque=2, volanta="Concepto creativo",
                                titulo=d["concepto"]["claim_paraguas"] or "Concepto creativo",
                                texto=d["concepto"]["narrativa"]))
    for a in d["activos"]:
        puntos = [f"Enfoque editorial: {a['enfoque'].rstrip('.')}", f"Producción: {a['produccion'].rstrip('.')}",
                  f"Amplificación: {a['amplificacion'].rstrip('.')}", f"Alcance: {a['alcance']}"]
        sl.append(nueva_diapositiva("contenido_bullets", bloque=3, volanta="Propuesta de contenidos",
                                    titulo=a["nombre"], puntos=puntos))
    sl.append(nueva_diapositiva("contenido_bullets", bloque=4, volanta="Público objetivo", titulo="A quién llegamos",
                                texto=(f"Recorte geográfico: {d['publico']['geografia']}" if d["publico"]["geografia"] else ""),
                                puntos=d["publico"]["perfiles"]))
    sl.append(nueva_diapositiva("cronograma", bloque=5, volanta="Plan de trabajo", titulo="Cronograma por etapas",
                                etapas=d["etapas"]))
    sl.append(nueva_diapositiva("dos_columnas", bloque=6, volanta="Producción y coordinación",
                                titulo="Quién hace qué", col1_titulo="Qué ejecuta Ámbito",
                                col1_texto=_bullets(d["roles"]["ambito"]), col2_titulo="Qué aporta el cliente",
                                col2_texto=_bullets(d["roles"]["cliente"])))
    sl.append(nueva_diapositiva("contenido_bullets", bloque=7, volanta="Medición", titulo="Medición de resultados",
                                texto=(f"Cadencia de informes: {d['cadencia_informes']}" if d["cadencia_informes"] else ""),
                                puntos=[f"{k['formato']}: {k['indicadores']}" if k["indicadores"] else k["formato"]
                                        for k in d["kpis"]]))
    sl.append(nueva_diapositiva("contenido_bullets", bloque=8, volanta="Propuesta de valor",
                                titulo=d["valor"]["titulo"], texto=d["valor"]["texto"]))
    sl.append(nueva_diapositiva("tabla", bloque=9, volanta="Alcance de la propuesta", titulo="Resumen de entregables",
                                filas=[[f, c] for f, c in entregables_]))
    if d["accion_opcional"]:
        a = d["accion_opcional"]
        sl.append(nueva_diapositiva("contenido_bullets", bloque=10, volanta=("Acción adicional opcional · " + a["tipo"]) if a.get("tipo") else "Acción adicional opcional",
                                    titulo=a["titulo"], texto=a["texto"]))
    return sl


def _corto(t: str, n: int = 160) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def compactar(sl: list[dict], max_slides: int = MAX_SLIDES_DEFECTO) -> list[dict]:
    """Lleva el deck de bloques a `max_slides` diapositivas contando el cierre (que agrega normalizar), sin cambiar
    el orden editorial: primero agrupa (activos en una, objetivo + concepto en dos columnas, acción opcional dentro
    de los contenidos) y después saca lo accesorio en este orden: roles, público, valor, medición. Portada,
    contenidos, cronograma y tabla de entregables quedan siempre (mínimo 5 + cierre)."""
    try:
        objetivo = max(int(max_slides), 6) - 1  # 6 es el mínimo con el que entra lo esencial
    except (TypeError, ValueError):
        objetivo = MAX_SLIDES_DEFECTO - 1
    sl = list(sl)
    if len(sl) <= objetivo:
        return sl
    por = lambda b: [d for d in sl if d.get("bloque") == b]
    # 1) todos los activos en una sola diapositiva
    activos = por(3)
    if len(activos) > 1:
        puntos = []
        for a in activos:
            alcance = next((p[len("Alcance: "):] for p in a.get("puntos") or [] if p.startswith("Alcance: ")), "")
            puntos.append(f"{a.get('titulo', '')}: {_corto(alcance, 140)}" if alcance else a.get("titulo", ""))
        una = nueva_diapositiva("contenido_bullets", bloque=3, volanta="Propuesta de contenidos",
                                titulo="Qué proponemos", puntos=puntos)
        i = sl.index(activos[0])
        sl = [d for d in sl if d.get("bloque") != 3]
        sl.insert(i, una)
    # 2) objetivo + concepto en dos columnas
    if len(sl) > objetivo and por(1) and por(2):
        o, c = por(1)[0], por(2)[0]
        col1 = "\n".join(x for x in (o.get("titulo"), _corto(o.get("texto"), 220)) if x)
        col2 = "\n".join(x for x in (c.get("titulo"), _corto(c.get("texto"), 220)) if x)
        dos = nueva_diapositiva("dos_columnas", bloque=1, volanta="Objetivo y concepto", titulo=o.get("titulo") or "Objetivo",
                                col1_titulo="Objetivo", col1_texto=col1, col2_titulo="Concepto creativo", col2_texto=col2)
        i = sl.index(o)
        sl = [d for d in sl if d not in (o, c)]
        sl.insert(i, dos)
    # 3) la acción opcional pasa a ser un punto de la propuesta de contenidos
    if len(sl) > objetivo and por(10) and por(3):
        acc, cont = por(10)[0], por(3)[0]
        cont["puntos"] = list(cont.get("puntos") or []) + [f"Acción adicional opcional: {acc.get('titulo', '')}"]
        sl.remove(acc)
    # 4) lo accesorio, de menos a más importante
    for bloque in (6, 4, 8, 7):
        if len(sl) <= objetivo:
            break
        sl = [d for d in sl if d.get("bloque") != bloque]
    return sl


# ---------------------------------------------------------------- consistencia texto <-> tabla

_NUMERO = re.compile(r"(?<![\d.,])(\d+)\s+(notas?|entrevistas?|cápsulas?|publicaciones?|informes?|etapas?)\b",
                     re.IGNORECASE)
_PLURALES = {"nota": "notas", "entrevista": "entrevistas", "cápsula": "cápsulas", "publicación": "publicaciones",
             "informe": "informes", "etapa": "etapas"}
_SINGULARES = {v: k for k, v in _PLURALES.items()}


def _esperados(deck: list[dict]) -> dict[str, tuple[int, set[int]]]:
    """Por sustantivo: (número que se usa para corregir, números válidos), según la tabla y las etapas del deck."""
    filas = []
    n_etapas = None
    for d in deck:
        if d.get("layout") == "tabla" and d.get("filas"):
            filas = [(str(f[0]), _entero(f[1])) for f in d["filas"] if isinstance(f, (list, tuple)) and len(f) >= 2]
        if d.get("layout") == "cronograma" and d.get("etapas"):
            n_etapas = len(d["etapas"])
    esp: dict[str, tuple[int, set[int]]] = {}
    if not filas:
        return esp
    pubs = [c for f, c in filas if f.lower().startswith("publicaciones en")]
    for f, c in filas:
        bajo = f.lower()
        if bajo.startswith("notas"):
            esp["nota"] = (c, {c})
        elif bajo.startswith("entrevistas"):
            esp["entrevista"] = (c, {c})
        elif bajo.startswith("cápsulas") or bajo.startswith("capsulas"):
            esp["cápsula"] = (c, {c})
        elif bajo.startswith("informes"):
            valido = {c, c + 1}
            esp["informe"] = (c, valido)
            if n_etapas is None:
                n_etapas = c
    if pubs:
        esp["publicación"] = (pubs[0], set(pubs) | {sum(pubs)})
    if n_etapas:
        esp["etapa"] = (n_etapas, {n_etapas})
    return esp


def _base(palabra: str) -> str:
    p = palabra.lower()
    return _SINGULARES.get(p, p)


def consistencia(deck: list[dict], corregir: bool = True) -> list[str]:
    """Busca números de entregables en la prosa («12 notas») y los compara con la tabla de entregables (y con la
    cantidad de etapas). Si no coinciden, con corregir=True reemplaza el número por el de la tabla (modifica el
    deck); siempre devuelve la lista de avisos."""
    esp = _esperados(deck)
    avisos: list[str] = []
    if not esp:
        return avisos

    def _arreglar(m: re.Match) -> str:
        palabra = m.group(2)
        base = _base(palabra)
        if base not in esp:
            return m.group(0)
        usar, validos = esp[base]
        if _entero(m.group(1)) in validos:
            return m.group(0)
        avisos.append(f"El texto decía «{m.group(0)}» y la tabla de entregables indica {usar}"
                      + (": se corrigió." if corregir else "."))
        if not corregir:
            return m.group(0)
        nueva = _PLURALES[base] if usar != 1 else base
        if palabra[:1].isupper():
            nueva = nueva.capitalize()
        return f"{usar} {nueva}"

    def _procesar(s):
        return _NUMERO.sub(_arreglar, s) if isinstance(s, str) and s else s

    for d in deck:
        if d.get("layout") == "tabla":
            continue
        for k in ("volanta", "titulo", "texto", "col1_titulo", "col1_texto", "col2_titulo", "col2_texto", "cita"):
            nuevo = _procesar(d.get(k))
            if corregir and nuevo != d.get(k):
                d[k] = nuevo
        if d.get("puntos"):
            nuevos = [_procesar(p) for p in d["puntos"]]
            if corregir:
                d["puntos"] = nuevos
        for e in d.get("etapas") or []:
            for k in ("nombre", "periodo"):
                nuevo = _procesar(e.get(k))
                if corregir and nuevo != e.get(k):
                    e[k] = nuevo
            if e.get("entregables"):
                nuevos = [_procesar(p) for p in e["entregables"]]
                if corregir:
                    e["entregables"] = nuevos
    return avisos


def recalcular_tabla(deck: list[dict], filas: list[tuple[str, int]]) -> list[str]:
    """Pone `filas` en la diapositiva de la tabla de entregables y corrige los números de la prosa."""
    for d in deck:
        if d.get("layout") == "tabla":
            d["filas"] = [[f, c] for f, c in filas]
    return consistencia(deck)


# ---------------------------------------------------------------- generación

def _pedido(brief: str, estetica: str, catalogo: dict | None) -> tuple[str, str]:
    """(texto del catálogo para el prompt de sistema, pedido para el usuario)."""
    partes = []
    if estetica:
        partes.append(f"Estética elegida (solo como contexto del tono): {estetica}")
    if catalogo and not catalogo["libre"]:
        lineas = []
        for a in catalogo["activos"]:
            lineas.append(f"- tipo «{a['tipo']}» ({NOMBRES_ACTIVO[a['tipo']]}): cantidad {a['cantidad']}")
        if catalogo["redes_lista"]:
            lineas.append(f"- tipo «redes» ({NOMBRES_ACTIVO['redes']}): redes {', '.join(catalogo['redes_lista'])}; "
                          "cantidad 1")
        partes.append("ACTIVOS DEL CATÁLOGO (los únicos que van en «activos»):\n" + "\n".join(lineas))
        partes.append(f"CANTIDAD DE ETAPAS: exactamente {catalogo['etapas']}.")
        accion = (f"Incluí «accion_opcional» de tipo «{catalogo['presencial']}»." if catalogo["presencial"]
                  else "NO incluyas «accion_opcional».")
        partes.append(accion)
        sistema_cat = CATALOGO_FIJO.format(accion=accion)
    else:
        sistema_cat = CATALOGO_LIBRE
        if catalogo and catalogo["presencial"]:
            sistema_cat += f"\nIncluí «accion_opcional» de tipo «{catalogo['presencial']}»."
    partes.append(f"BRIEF:\n{brief[:60000]}")
    return sistema_cat, "\n\n".join(partes)


def generar(brief: str, densidad: str = "Estándar", estetica: str = "", on_espera=None,
            catalogo: dict | None = None, max_slides: int = MAX_SLIDES_DEFECTO, on_etapa=None) -> list[dict]:
    """Le pide los textos de los 10 bloques a la IA y devuelve la lista de diapositivas.

    `catalogo` es el catálogo de activos de la pantalla (claves sin prefijo: historias, historias_n, jueves, …);
    si no hay ningún activo tildado el modelo propone los activos y Python calcula igual.
    Si ningún motor responde levanta services.ai_client.MotorNoDisponible (mensaje en español, sin detalle técnico)."""
    from services import ai_client  # recién acá: no pesa en el arranque

    brief = (brief or "").strip()
    if len(brief) < 20:
        raise ErrorGenerador("El brief es muy corto: contá de qué se trata la propuesta (o subí el .docx).")
    cat = catalogo_normalizado(catalogo)
    sistema_cat, pedido = _pedido(brief, estetica, cat)
    sistema = INSTRUCCIONES.format(densidad=DENSIDADES.get(densidad, DENSIDADES["Estándar"]), catalogo=sistema_cat)
    if cat and not cat["libre"]:
        con_accion = "obligatoria" if cat["presencial"] else False
    else:
        con_accion = "obligatoria" if cat and cat["presencial"] else True
    datos, _ = ai_client.pedir_json(sistema, pedido, esquema(con_accion), perfil="comercial", temperatura=0.4,
                                    on_espera=on_espera)
    if on_etapa:  # la IA ya respondió: lo que sigue es armado local (rápido)
        on_etapa("armando")
    trabajo = completar(datos, cat, densidad)
    slides = bloques_a_diapositivas(trabajo, trabajo["entregables"])
    consistencia(slides)
    slides = compactar(slides, max_slides)
    titulo = slides[0]["titulo"]
    return normalizar({"titulo_presentacion": titulo, "diapositivas": slides})


# ---------------------------------------------------------------- texto libre → N láminas (pantalla simple de Comercial)

CANTIDADES = (5, 8, 10, 12)  # opciones de la pantalla: con portada y cierre
INTERIORES = ("contenido_bullets", "dos_columnas", "dato_destacado", "datos", "cita", "tabla")
GUIAS_PLANTILLA = {
    "editorial": "Editorial Institucional: narrativa ordenada y con aire. Preferí contenido_bullets (hasta 4 puntos de "
                 "hasta 18 palabras) y dos_columnas; cita solo si hay una frase textual; como máximo un dato_destacado.",
    "impacto": "Impacto Visual: poco texto por lámina y protagonismo de los números. Cada vez que el texto tenga cifras, "
               "usá dato_destacado o datos; contenido_bullets con 2 a 3 puntos de hasta 12 palabras; sin párrafos.",
    "ejecutivo": "Ejecutivo / Lectura Rápida: se tiene que leer en 30 segundos. La primera interior es un resumen "
                 "ejecutivo (contenido_bullets con 3 o 4 puntos clave, volanta «Resumen»). Preferí datos, tabla y "
                 "contenido_bullets con puntos de hasta 14 palabras; sin introducciones largas.",
}
INSTRUCCIONES_LIBRE = """Sos editor de presentaciones de Ámbito (diario argentino de economía, política, finanzas y
negocios). Te pasan un texto en bruto (una propuesta, un reporte o notas sueltas) y lo distribuís en una presentación de
EXACTAMENTE {n} láminas: la portada, {interiores} láminas interiores y el cierre. El diseño lo pone la app: vos
escribís los textos y elegís el layout de cada interior.

Plantilla elegida: {guia}

Reglas:
- Usá solo la información del texto. No inventes cifras, nombres, fechas, precios, contactos ni resultados. Si el texto
  no tiene cifras, no uses dato_destacado ni datos.
- «diapositivas» tiene EXACTAMENTE {interiores} elementos. Repartí todo lo importante del texto entre ellas, en su orden
  lógico, sin repetir ideas entre láminas.
- Cada lámina: volanta (la sección, de 1 a 3 palabras), titulo (hasta 8 palabras) y enfasis (la segunda parte del
  título, en cursiva: una frase corta de hasta 6 palabras que remata la idea; puede quedar vacía). El énfasis no
  promete resultados: nada de «garantizado», «asegurado» ni superlativos.
- Layouts:
  · contenido_bullets: texto opcional (hasta 30 palabras) y de 2 a 5 puntos, sin punto final.
  · dos_columnas: col1_titulo y col2_titulo (hasta 4 palabras) con col1_texto y col2_texto (hasta 40 palabras cada uno).
  · dato_destacado: una cifra que figure en el texto (cifra, corta, ej. «$4.800.000» o «73 %») y texto con qué
    significa (hasta 25 palabras).
  · datos: de 2 a 4 cifras del texto en kpis, cada una con su lectura (texto, hasta 10 palabras).
    Cada cifra va entera en un solo kpi: «$18.500.000 + IVA» es UNA cifra (nunca separes «+ IVA», la moneda
    o la unidad en otro kpi). Si el texto tiene una sola cifra, usá dato_destacado y no datos.
  · cita: solo si el texto trae una frase textual entre comillas: cita y autor (nombre y cargo si figuran).
  · tabla: cuando el texto tiene datos comparables: encabezados (2 columnas) y filas de 2 valores (hasta 7 filas).
- Portada: volanta (el tipo de documento, ej. «Propuesta comercial» o «Reporte»), titulo, enfasis y bajada (hasta 20
  palabras).
- Cierre: titulo corto (ej. «Gracias» o el próximo paso), enfasis opcional y texto con el contacto o el próximo paso
  solo si figuran en el texto.
- Español de Argentina, tono institucional, claro y sobrio. Sin emojis ni exclamaciones. No menciones inteligencia
  artificial ni quién armó la presentación."""


def esquema_libre() -> dict:
    kpi = _obj({"cifra": _S, "texto": _S}, ["cifra", "texto"])
    lamina = _obj({
        "layout": {"type": "STRING", "enum": list(INTERIORES)}, "volanta": _S, "titulo": _S, "enfasis": _S,
        "texto": _S, "puntos": _LISTA, "col1_titulo": _S, "col1_texto": _S, "col2_titulo": _S, "col2_texto": _S,
        "cifra": _S, "kpis": {"type": "ARRAY", "items": kpi}, "cita": _S, "autor": _S, "encabezados": _LISTA,
        "filas": {"type": "ARRAY", "items": _LISTA},
    }, ["layout", "volanta", "titulo"])
    return _obj({
        "portada": _obj({"volanta": _S, "titulo": _S, "enfasis": _S, "bajada": _S}, ["volanta", "titulo"]),
        "diapositivas": {"type": "ARRAY", "items": lamina},
        "cierre": _obj({"titulo": _S, "enfasis": _S, "texto": _S}, ["titulo"]),
    }, ["portada", "diapositivas", "cierre"])


def _lamina_valida(d: dict) -> dict | None:
    """Corrige el layout cuando le falta lo esencial (sin inventar nada) y descarta las láminas vacías."""
    lay = d.get("layout")
    kpis = [k for k in d.get("kpis") or [] if isinstance(k, dict) and _t(k.get("cifra"))]
    d["kpis"] = [{"cifra": _t(k.get("cifra")), "texto": _t(k.get("texto"))} for k in kpis][:4]
    d["filas"] = [[_t(f[0]), _t(f[1])] for f in d.get("filas") or [] if isinstance(f, list) and len(f) >= 2
                  and _t(f[0])][:10]
    d["encabezados"] = [_t(e) for e in d.get("encabezados") or []][:2]
    if lay == "datos" and len(d["kpis"]) < 2:
        if d["kpis"]:
            d["cifra"], d["texto"] = d["kpis"][0]["cifra"], d.get("texto") or d["kpis"][0]["texto"]
        lay = "dato_destacado"
    if lay == "dato_destacado" and not _t(d.get("cifra")):
        lay = "contenido_bullets"
    if lay == "cita" and not _t(d.get("cita")):
        lay = "contenido_bullets"
    if lay == "tabla" and not d["filas"]:
        lay = "contenido_bullets"
    if lay == "dos_columnas" and not (_t(d.get("col1_texto")) or _t(d.get("col2_texto"))):
        lay = "contenido_bullets"
    d["layout"] = lay if lay in INTERIORES else "contenido_bullets"
    tiene = any(_t(d.get(k)) for k in ("texto", "cifra", "cita", "col1_texto", "col2_texto")) or d.get("puntos") \
        or d["kpis"] or d["filas"]
    return d if (tiene or _t(d.get("titulo"))) else None


def _partir(sl: list[dict]) -> bool:
    """Divide en dos la lámina que más texto tiene (puntos, filas de tabla o dos columnas). True si pudo."""
    candidatas = []
    for i, d in enumerate(sl):
        if d["layout"] == "contenido_bullets" and len(d.get("puntos") or []) >= 4:
            candidatas.append((len(d["puntos"]), i))
        elif d["layout"] == "tabla" and len(d.get("filas") or []) >= 6:
            candidatas.append((len(d["filas"]) / 2, i))
        elif d["layout"] == "dos_columnas":
            candidatas.append((1, i))
    if not candidatas:
        return False
    _n, i = max(candidatas)
    d = sl[i]
    a, b = copy.deepcopy(d), copy.deepcopy(d)
    b["id"], b["enfasis"] = uuid.uuid4().hex[:10], ""
    if d["layout"] == "contenido_bullets":
        mitad = (len(d["puntos"]) + 1) // 2
        a["puntos"], b["puntos"], b["texto"] = d["puntos"][:mitad], d["puntos"][mitad:], ""
    elif d["layout"] == "tabla":
        mitad = (len(d["filas"]) + 1) // 2
        a["filas"], b["filas"] = d["filas"][:mitad], d["filas"][mitad:]
    else:  # cada columna pasa a ser su propia lámina
        a.update(layout="contenido_bullets", titulo=d.get("col1_titulo") or d.get("titulo"), texto=d.get("col1_texto"))
        b.update(layout="contenido_bullets", titulo=d.get("col2_titulo") or d.get("titulo"), texto=d.get("col2_texto"))
    sl[i:i + 1] = [a, b]
    return True


def ajustar_cantidad(interiores: list[dict], objetivo: int) -> list[dict]:
    """Deja exactamente `objetivo` láminas interiores: si sobran, se suman a la anterior del mismo tipo o se quitan
    las últimas; si faltan, se dividen las que más texto tienen."""
    sl = list(interiores)
    while len(sl) > objetivo:
        ult = sl.pop()
        prev = sl[-1] if sl else None
        if prev is not None and prev["layout"] == ult["layout"] == "contenido_bullets":
            prev["puntos"] = (prev.get("puntos") or []) + (ult.get("puntos") or [])
    while len(sl) < objetivo and _partir(sl):
        pass
    return sl


def _oraciones(texto: str) -> list[str]:
    partes = re.split(r"(?<=[.!?])\s+|\n+", texto or "")
    return [p.strip(" -•·*\t").rstrip(".") for p in partes if len(p.strip(" -•·*\t")) > 2]


def _palabras(t: str, n: int) -> str:
    pal = (t or "").split()
    return " ".join(pal[:n]) + ("…" if len(pal) > n else "")


def reparto_local(texto: str, n: int) -> list[dict]:
    """Respaldo sin IA: el primer renglón es el título y el resto se reparte en partes parejas, en orden."""
    lineas = [l.strip() for l in (texto or "").splitlines() if l.strip()]
    titulo = _palabras(lineas[0].rstrip("."), 12) if lineas else "Presentación"
    resto = _oraciones("\n".join(lineas[1:])) or _oraciones(texto)
    k, total = max(1, n - 2), len(resto)
    grupos = [g for g in (resto[round(i * total / k):round((i + 1) * total / k)] for i in range(k)) if g] or [[titulo]]
    sl = [nueva_diapositiva("portada", volanta="Presentación", titulo=titulo)]
    for g in grupos:
        sl.append(nueva_diapositiva("contenido_bullets", titulo=_palabras(g[0], 8),
                                    puntos=[_palabras(p, 24) for p in g[1:]] or [_palabras(g[0], 24)]))
    sl.append(nueva_diapositiva("cierre", titulo="Gracias"))
    return sl


def generar_libre(texto: str, n: int, plantilla: str = "editorial", on_espera=None, on_etapa=None) -> tuple[list[dict], str]:
    """Distribuye un texto en bruto en exactamente `n` láminas (portada + interiores + cierre) pensadas para la
    plantilla elegida. Devuelve (láminas, aviso para la persona o «»). Si ningún motor de IA responde, arma un
    reparto local en orden, para no dejar a nadie sin presentación."""
    from services import ai_client  # recién acá: no pesa en el arranque

    texto = (texto or "").strip()
    if len(texto) < 20:
        raise ErrorGenerador("El texto es muy corto: pegá la información de la propuesta o del reporte (o subí el .docx).")
    n = max(3, min(int(n or 8), MAX_DIAPOSITIVAS))
    interiores = n - 2
    sistema = INSTRUCCIONES_LIBRE.format(n=n, interiores=interiores,
                                         guia=GUIAS_PLANTILLA.get(plantilla, GUIAS_PLANTILLA["editorial"]))
    try:
        datos, _ = ai_client.pedir_json(sistema, f"TEXTO:\n{texto[:60000]}", esquema_libre(), perfil="comercial",
                                        temperatura=0.4, on_espera=on_espera)
    except ai_client.MotorNoDisponible:
        sl = reparto_local(texto, n)
        return sl, ("El motor de redacción no respondió: armamos un reparto automático en orden. Revisá los títulos "
                    "antes de descargar.")
    if on_etapa:
        on_etapa("armando")
    por = datos.get("portada") or {}
    cie = datos.get("cierre") or {}
    sl = []
    for crudo in datos.get("diapositivas") or []:
        if not isinstance(crudo, dict):
            continue
        campos = {k: (v.strip() if isinstance(v, str) else v) for k, v in crudo.items()}
        campos["puntos"] = [str(p).strip().rstrip(".") for p in crudo.get("puntos") or [] if str(p).strip()][:6]
        lay = campos.pop("layout", "contenido_bullets")
        d = _lamina_valida(nueva_diapositiva(lay, **campos) | {"kpis": campos.get("kpis") or []})
        if d:
            sl.append(d)
    sl = ajustar_cantidad(sl, interiores)
    aviso = ""
    if len(sl) < interiores:
        aviso = (f"El texto alcanzó para {len(sl) + 2} láminas (pediste {n}): sumá más información o agregá láminas "
                 "a mano.")
    portada = nueva_diapositiva("portada", volanta=_t(por.get("volanta")), titulo=_t(por.get("titulo")) or "Presentación",
                                enfasis=_t(por.get("enfasis")), texto=_t(por.get("bajada")))
    cierre = nueva_diapositiva("cierre", titulo=_t(cie.get("titulo")) or "Gracias", enfasis=_t(cie.get("enfasis")),
                               texto=_t(cie.get("texto")))
    return [portada] + sl + [cierre], aviso


def en_blanco() -> list[dict]:
    return [nueva_diapositiva("portada", volanta="Propuesta comercial", titulo="Título de la presentación",
                              enfasis="Segunda parte en cursiva.", texto="Bajada"),
            nueva_diapositiva("contenido_bullets", volanta="Tema", titulo="Título de la sección",
                              puntos=["Primer punto", "Segundo punto"]),
            nueva_diapositiva("cierre", titulo="Gracias.", enfasis="Conversemos.")]
