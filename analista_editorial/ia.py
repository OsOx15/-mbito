"""
Analista Editorial: una sola llamada a Gemini que lee la nota completa y devuelve la tesis, tres placas,
un carrusel de cinco slides, el dato duro y el copy para Instagram y X.

Sin interfaz acá: la pantalla está en pagina.py. Todo lo pesado (google-genai, python-docx) se carga bajo demanda.
"""
from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import momentos_entrevista as me  # liviano: palabras() y frase_en_texto() para chequear las citas

CARPETA_RESULTADOS = me.SALIDAS
MAX_FRASE = 125
MAX_TITULO_SLIDE = 60
MAX_TEXTO_SLIDE = 160
MAX_X = 280
MAX_CARACTERES_NOTA = 150_000  # una nota larguísima igual entra; más que esto casi seguro no es una nota

SIN_VERTICAL = "Sin especificar"
VERTICALES = [SIN_VERTICAL, "Financiero General", "Comercial", "Conecta", "Impulsa", "Enfoques"]
ROLES = ["Portada gancho", "Clave 1", "Clave 2", "Dato / contexto", "Cierre editorial"]

REGISTROS = {
    "Financiero General": "sobrio y económico: dato duro antes que adjetivo",
    "Comercial": "institucional, de marcas: claro y sin estridencias",
    "Conecta": "cercano: la mirada de quien se encuentra con otros",
    "Impulsa": "corporativo-emprendedor: el impulso, la cifra al frente",
    "Enfoques": "de análisis y opinión: la mirada en foco, con matices",
}

_TEXTO = {"type": "string"}
ESQUEMA = {
    "type": "object",
    "properties": {
        "tesis": {"type": "string", "description": "La idea central y el espíritu de la nota en 1 o 2 frases (para la "
                                                    "community manager, no se publica)."},
        "placas": {
            "type": "array", "minItems": 3, "maxItems": 3,
            "items": {
                "type": "object",
                "properties": {
                    "volanta": {"type": "string", "description": "Corta, con mayúscula inicial."},
                    "frase": {"type": "string", "description": f"Hasta {MAX_FRASE} caracteres."},
                    "palabra_clave": {"type": "string", "description": "Lo que la placa debe resaltar: de 1 a 4 palabras "
                                      "copiadas LITERALES de la frase (mismas mayúsculas y tildes)."},
                    "es_cita_textual": {"type": "boolean"},
                    "atribucion": {"type": "string", "description": "Quién lo dijo, si es cita; si no, vacío."},
                },
                "required": ["volanta", "frase", "es_cita_textual", "atribucion"],
            },
        },
        "carrusel": {
            "type": "array", "minItems": 5, "maxItems": 5,
            "items": {
                "type": "object",
                "properties": {
                    "slide": {"type": "integer"},
                    "rol": {"type": "string", "enum": ROLES},
                    "titulo": {"type": "string", "description": f"Hasta {MAX_TITULO_SLIDE} caracteres."},
                    "palabra_clave": {"type": "string", "description": "Solo en el slide 1 (portada): lo que debe resaltar, "
                                      "de 1 a 4 palabras copiadas LITERALES del título. En los demás slides, vacío."},
                    "texto": {"type": "string", "description": f"Hasta {MAX_TEXTO_SLIDE} caracteres."},
                },
                "required": ["slide", "rol", "titulo", "texto"],
            },
        },
        "dato_duro": {
            "type": "object",
            "properties": {"cifra": _TEXTO, "contexto": _TEXTO},
            "required": ["cifra", "contexto"],
        },
        "copy": {
            "type": "object",
            "properties": {"instagram": _TEXTO, "x": {"type": "string", "description": f"Hasta {MAX_X} caracteres."}},
            "required": ["instagram", "x"],
        },
    },
    "required": ["tesis", "placas", "carrusel", "dato_duro", "copy"],
}

SISTEMA = f"""Sos editor/a senior de redes de Ámbito, medio argentino de economía, política y negocios cuyo lema es \
«El valor de la información». Escribís en español rioplatense neutro, con el tono de Ámbito: riguroso, claro, sin solemnidad.

Tu trabajo: leer la nota COMPLETA, captar su tesis y su espíritu real (no resumir el primer párrafo) y preparar el \
material para las redes. Reglas:
- "tesis": la idea central de la nota en 1 o 2 frases. Es para la community manager; no se publica.
- "placas": exactamente 3, distintas entre sí, cada una con una volanta corta (mayúscula inicial) y una frase de \
hasta {MAX_FRASE} caracteres. Las citas textuales deben ser LITERALES de la nota, con "es_cita_textual" en true y \
la atribución. Si no hay una cita fuerte, escribí una frase propia y marcá "es_cita_textual" en false (atribución vacía).
- "palabra_clave" (en cada placa y en el slide 1 del carrusel): lo que la pieza debe resaltar, de 1 a 4 palabras. Tiene que aparecer EXACTA dentro de la frase o del título: copiada literal, sin cambiar mayúsculas ni tildes ni agregar signos. No uses paréntesis ni corchetes en las frases.
- "carrusel": exactamente 5 slides, con estos roles y en este orden: {", ".join(ROLES)}. Textos breves para \
diseño: título de hasta {MAX_TITULO_SLIDE} caracteres y texto de hasta {MAX_TEXTO_SLIDE}.
- "dato_duro": la cifra protagonista tal cual figura en la nota (con su unidad) y su contexto (qué mide, fuente y \
fecha si la nota los da). Si la nota no tiene cifras, dejá "cifra" vacía y decilo en "contexto".
- "copy": "instagram" (riguroso, sin clickbait) y "x" (hasta {MAX_X} caracteres).
- En todo el material: sin emojis, sin signos de exclamación y sin hashtags genéricos. Nunca inventes datos, cifras, \
nombres ni fechas que no estén en la nota.
- Si te indican una vertical, adaptá el registro: Financiero General, sobrio y económico; Comercial, institucional y \
de marcas; Conecta, cercano; Impulsa, corporativo-emprendedor; Enfoques, de análisis y opinión."""


# ---------------------------------------------------------------- entrada

def leer_archivo(nombre: str, datos: bytes) -> str:
    """El texto de una nota subida como .docx o .txt."""
    sufijo = Path(nombre).suffix.lower()
    if sufijo == ".docx":
        from docx import Document  # solo hace falta si suben un Word

        doc = Document(io.BytesIO(datos))
        partes = [p.text for p in doc.paragraphs]
        for tabla in doc.tables:
            partes += [celda.text for fila in tabla.rows for celda in fila.cells]
        return "\n".join(p for p in partes if p.strip())
    for codificacion in ("utf-8-sig", "cp1252"):
        try:
            return datos.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return datos.decode("utf-8", errors="replace")


def id_analisis(nota: str, vertical: str) -> str:
    return hashlib.sha1(f"{vertical}\n{nota}".encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- análisis

def analizar_nota(nota: str, vertical: str = SIN_VERTICAL, memoria: str = "",
                  on_espera=None) -> tuple[dict, list[str]]:
    """Una llamada a la IA (cliente central, perfil «redaccion»). Devuelve (resultado, avisos): los avisos dicen
    qué se pasó de largo o no es literal. Si no hay motor disponible levanta MotorNoDisponible."""
    from services import ai_client

    nota = nota.strip()
    if not nota:
        raise ValueError("Pegá la nota o subí un archivo para analizarla.")
    if len(nota) > MAX_CARACTERES_NOTA:
        raise ValueError("La nota es demasiado larga para analizarla de una vez.")
    sistema = SISTEMA + (f"\n\n{memoria.strip()}" if memoria.strip() else "")
    pista = ""
    if vertical in REGISTROS:
        pista = f"Vertical: {vertical} ({REGISTROS[vertical]}).\n\n"
    contenido = f"{pista}<nota>\n{nota}\n</nota>\n\nPreparame el material para redes de esta nota."
    try:
        resultado, _ = ai_client.pedir_json(sistema, contenido, ESQUEMA, perfil="redaccion", max_tokens=16384,
                                            thinking=1024, on_espera=on_espera)
    except ai_client.MotorNoDisponible:  # ningún motor respondió: versión de contingencia con frases de la nota
        from services import respaldo_local

        resultado = respaldo_local.analista_editorial(nota)
        ai_client.anotar_respaldo(3, "reglas locales")
        ordenar(resultado)
        return resultado, [respaldo_local.AVISO] + validar(resultado, nota)
    ordenar(resultado)
    return resultado, validar(resultado, nota)


def ordenar(r: dict) -> None:
    """Deja el carrusel numerado de 1 a 5 en orden (por si el modelo salteó o repitió números)."""
    for i, s in enumerate(r.get("carrusel", []), 1):
        s["slide"] = i


def _aviso_palabra_clave(clave: str, texto: str, donde: str) -> str:
    """La palabra clave es opcional (los análisis viejos no la traen); si viene, tiene que estar en el texto."""
    clave = (clave or "").strip()
    if not clave:
        return ""
    if clave.lower() not in (texto or "").lower():
        return f"La palabra clave de {donde} no aparece en el texto: no se va a marcar."
    if len(clave.split()) > 4:
        return f"La palabra clave de {donde} tiene más de cuatro palabras."
    return ""


def validar(r: dict, nota: str = "") -> list[str]:
    """Avisos (no se corrige nada solo): largos pasados y citas que no están literales en la nota."""
    avisos = []
    texto_palabras = me.palabras(nota) if nota else []
    for i, p in enumerate(r.get("placas", []), 1):
        if len(p["frase"]) > MAX_FRASE:
            avisos.append(f"La placa {i} tiene {len(p['frase'])} caracteres (máximo {MAX_FRASE}).")
        if nota and p.get("es_cita_textual") and not me.frase_en_texto(p["frase"], texto_palabras):
            avisos.append(f"La cita de la placa {i} no aparece textual en la nota: revisala.")
    for i, p in enumerate(r.get("placas", []), 1):
        aviso = _aviso_palabra_clave(p.get("palabra_clave", ""), p["frase"], f"la placa {i}")
        if aviso:
            avisos.append(aviso)
    for s in r.get("carrusel", [])[:1]:
        aviso = _aviso_palabra_clave(s.get("palabra_clave", ""), s["titulo"], "la portada del carrusel")
        if aviso:
            avisos.append(aviso)
    for s in r.get("carrusel", []):
        if len(s["titulo"]) > MAX_TITULO_SLIDE:
            avisos.append(f"El título de la slide {s['slide']} tiene {len(s['titulo'])} caracteres (máximo {MAX_TITULO_SLIDE}).")
        if len(s["texto"]) > MAX_TEXTO_SLIDE:
            avisos.append(f"El texto de la slide {s['slide']} tiene {len(s['texto'])} caracteres (máximo {MAX_TEXTO_SLIDE}).")
    x = r.get("copy", {}).get("x", "")
    if len(x) > MAX_X:
        avisos.append(f"El copy para X tiene {len(x)} caracteres (máximo {MAX_X}).")
    return avisos


# ---------------------------------------------------------------- auditor (Jefe de Redacción)

CORTE = 8.0  # puntaje mínimo (sobre 10) para considerar la propuesta óptima para redes
VALORES = {"SI": 10, "REGULAR": 5, "NO": 0}
MAX_OBSERVACION = 140
SIN_OBSERVACION = "Sin observación del auditor"
MAX_CORRECCIONES = 3  # correcciones automáticas seguidas (después se ajusta a mano)

ESQUEMA_AUDITORIA = {
    "type": "object",
    "properties": {
        "criterios": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer", "description": "El id del criterio, tal cual figura en la lista."},
                    "veredicto": {"type": "string", "enum": ["SI", "REGULAR", "NO"]},
                    "explicacion_cm": {"type": "string", "description": f"Hasta {MAX_OBSERVACION} caracteres."},
                },
                "required": ["id", "veredicto", "explicacion_cm"],
            },
        },
    },
    "required": ["criterios"],
}

SISTEMA_AUDITOR = (
    "Sos el Jefe de Redacción de Ámbito. Auditá con rigor y sin complacencia las piezas para redes contra la nota "
    "original. Para cada criterio respondé SI, REGULAR o NO y una observación breve y accionable para la Community "
    f"Manager (máximo {MAX_OBSERVACION} caracteres, en español rioplatense neutro, sin tecnicismos).")


def texto_piezas(d: dict) -> str:
    """Las piezas en texto legible (lo que lee el auditor); también sirve de huella para saber si se editaron."""
    partes = [f"TESIS\n{d.get('tesis', '')}", "PLACAS"]
    for i, p in enumerate(d.get("placas", []), 1):
        tipo = "cita textual" if p.get("es_cita_textual") else "frase propia"
        partes.append(f"Placa {i} ({tipo})\n{texto_placa(p)}")
    partes.append(f"CARRUSEL\n{guion_carrusel(d.get('carrusel', []))}")
    partes.append(f"DATO DURO\n{texto_dato(d.get('dato_duro', {'cifra': '', 'contexto': ''}))}")
    c = d.get("copy", {})
    partes.append(f"COPY INSTAGRAM\n{c.get('instagram', '')}")
    partes.append(f"COPY X\n{c.get('x', '')}")
    return "\n\n".join(partes)


def hash_piezas(d: dict) -> str:
    """Huella del contenido de las piezas: cambia si alguien edita cualquier texto."""
    return hashlib.sha1(texto_piezas(d).encode("utf-8")).hexdigest()


def _recortar(texto: str, maximo: int = MAX_OBSERVACION) -> str:
    """Recorta a `maximo` caracteres sin cortar palabras (suma «…» si recortó)."""
    texto = " ".join((texto or "").split())
    if len(texto) <= maximo:
        return texto
    corte = texto[: maximo - 1]
    if not texto[maximo - 1].isspace():  # cayó en medio de una palabra: se vuelve al último espacio
        corte = corte.rsplit(" ", 1)[0] if " " in corte else corte
    return corte.rstrip(" ,;:.-") + "…"


def _veredicto(valor) -> str:
    v = str(valor or "").strip().upper().replace("Í", "I")
    return v if v in VALORES else "REGULAR"


def auditar(nota: str, datos: dict, preguntas: list[dict], on_espera=None) -> dict:
    """Una llamada (perfil «auditor») que puntúa las piezas contra la nota según los criterios activos.
    `preguntas`: [{id, pregunta, peso}]. Devuelve {items, motor, hash, n_correcciones}; el snapshot de preguntas y
    pesos queda adentro de los items, así un cambio posterior de la configuración no mueve el puntaje vigente."""
    from services import ai_client

    if not preguntas:
        raise ValueError("No hay preguntas activas para auditar.")
    lista = "\n".join(f"{p['id']}. {p['pregunta']}" for p in preguntas)
    contenido = (f"<nota>\n{nota.strip()}\n</nota>\n\n<piezas>\n{texto_piezas(datos)}\n</piezas>\n\n"
                 f"<criterios>\n{lista}\n</criterios>\n\nAuditá las piezas con cada criterio, usando su id.")
    respuesta, motor = ai_client.pedir_json(SISTEMA_AUDITOR, contenido, ESQUEMA_AUDITORIA, perfil="auditor",
                                            max_tokens=4096, thinking=0, on_espera=on_espera)
    por_id: dict[int, dict] = {}
    for c in respuesta.get("criterios", []):
        try:
            por_id[int(c.get("id"))] = c
        except (TypeError, ValueError):
            continue
    items = []
    for p in preguntas:
        c = por_id.get(int(p["id"]))
        veredicto = _veredicto(c.get("veredicto")) if c else "REGULAR"
        explicacion = _recortar(c.get("explicacion_cm", "")) if c else ""
        items.append({"id": int(p["id"]), "pregunta": p["pregunta"], "peso": int(p.get("peso", 1) or 1),
                      "veredicto": veredicto, "explicacion_cm": explicacion or (SIN_OBSERVACION if not c else ""),
                      "veredicto_equipo": None})
    return {"items": items, "motor": motor, "hash": hash_piezas(datos), "n_correcciones": 0}


def veredicto_vigente(item: dict) -> str:
    """El veredicto del equipo si lo ajustó; si no, el del auditor."""
    return item.get("veredicto_equipo") or item["veredicto"]


def puntaje(items: list[dict], preguntas_snapshot: list[dict] | None = None) -> float:
    """SI = 10, REGULAR = 5, NO = 0, ponderado por peso. Sin redondear (se redondea a 1 decimal solo al mostrar).
    Los pesos salen de `items` (snapshot de la auditoría); `preguntas_snapshot` completa los que falten."""
    pesos = {int(p["id"]): int(p.get("peso", 1) or 1) for p in (preguntas_snapshot or [])}
    total = suma = 0
    for it in items:
        peso = int(it.get("peso") or pesos.get(int(it["id"]), 1))
        total += peso
        suma += VALORES[_veredicto(veredicto_vigente(it))] * peso
    return suma / total if total else 0.0


def aprobado(p: float) -> bool:
    return p >= CORTE - 1e-9


def observaciones(audit: dict) -> list[dict]:
    """Los criterios en REGULAR o NO (con el veredicto vigente) y su explicación, para corregir."""
    return [{"pregunta": it["pregunta"], "veredicto": veredicto_vigente(it), "explicacion": it.get("explicacion_cm", "")}
            for it in audit.get("items", []) if veredicto_vigente(it) != "SI"]


def regenerar(nota: str, datos: dict, obs: list[dict], vertical: str = SIN_VERTICAL, memoria: str = "",
              on_espera=None) -> dict:
    """Nuevas propuestas corrigiendo las observaciones del auditor (perfil «redaccion», mismo esquema que
    analizar_nota). Reemplaza placas, carrusel, dato duro y copy; la tesis de la nota se mantiene."""
    from services import ai_client

    sistema = SISTEMA + (f"\n\n{memoria.strip()}" if memoria.strip() else "")
    pista = f"Vertical: {vertical} ({REGISTROS[vertical]}).\n\n" if vertical in REGISTROS else ""
    previa = {k: datos[k] for k in ("placas", "carrusel", "dato_duro", "copy") if k in datos}
    filas = "\n".join(f"- [{o['veredicto']}] {o['pregunta']} -> {o['explicacion'] or 'sin detalle'}" for o in obs)
    contenido = (f"{pista}<nota>\n{nota.strip()}\n</nota>\n\n"
                 f"<propuesta_anterior>\n{json.dumps(previa, ensure_ascii=False)}\n</propuesta_anterior>\n\n"
                 f"<observaciones_del_jefe_de_redaccion>\n{filas}\n</observaciones_del_jefe_de_redaccion>\n\n"
                 "Corregí estas observaciones manteniendo lo que estaba bien.")
    nuevo, _ = ai_client.pedir_json(sistema, contenido, ESQUEMA, perfil="redaccion", max_tokens=16384, thinking=1024,
                                    on_espera=on_espera)
    ordenar(nuevo)
    nuevo["tesis"] = datos.get("tesis") or nuevo.get("tesis", "")
    return nuevo


# ---------------------------------------------------------------- textos para copiar / enviar

def texto_placa(p: dict) -> str:
    texto = f"{p['volanta']}\n{p['frase']}"
    if p.get("es_cita_textual") and p.get("atribucion"):
        texto += f"\n— {p['atribucion']}"
    return texto


def guion_carrusel(slides: list[dict]) -> str:
    return "\n\n".join(f"{s['slide']}. {s['rol']}\n{s['titulo']}\n{s['texto']}" for s in slides)


def texto_dato(d: dict) -> str:
    return f"{d['cifra']}\n{d['contexto']}".strip()


# ---------------------------------------------------------------- planilla

def _notas_planilla(notas: str, url: str = "") -> str:
    return notas.strip() + "\n\nOrigen: Analista Editorial" + (f"\nNota original: {url}" if url else "")


def enviar_a_planilla(formato: str, titulo: str, notas: str, estado: int = 1, serie: str = "", url: str = "") -> str:
    """Suma la pieza a la planilla compartida (por defecto en «En edición») y devuelve su id. `url` es el link de la
    nota original de ámbito.com: va dentro de las notas de la pieza, no en el link de entrega."""
    from planilla import datos

    return datos.agregar_pieza(formato, titulo, _notas_planilla(notas, url), estado=estado, serie=serie)


def actualizar_en_planilla(id_pieza: str, titulo: str, notas: str, serie: str = "", url: str = "") -> dict:
    """Vuelve a mandar una pieza ya creada: actualiza título, notas y serie, y la deja al menos «En edición» (1) sin
    bajarla si en la Planilla ya avanzó."""
    from planilla import datos

    return datos.actualizar_pieza(id_pieza, st_min=1, t=" ".join(titulo.split()), n=_notas_planilla(notas, url),
                                  se=serie)


# ---------------------------------------------------------------- guardado para reabrir

def guardar_resultado(id_: str, vertical: str, resultado: dict) -> None:
    """Deja el resultado en resultados/editorial_<id>.json (por si hace falta reabrirlo)."""
    CARPETA_RESULTADOS.mkdir(exist_ok=True)
    (CARPETA_RESULTADOS / f"editorial_{id_}.json").write_text(
        json.dumps({"vertical": vertical, **resultado}, ensure_ascii=False, indent=2), encoding="utf-8")
