"""Oráculo de Piezas y Notas: análisis multimodal de placas, carruseles y notas + aprendizaje con el rendimiento real.

Análisis: Gemini Flash (GEMINI_API_KEY, perfil «consulta»: solo Google, Flash y Flash-Lite de respaldo). Las imágenes se
achican en memoria antes de mandarse (máx. 1024 px de lado mayor, JPEG calidad 80) y se sueltan apenas se usan.

Aprendizaje: cada análisis queda en la tabla `oraculo_aprendizaje` (Neon; en local, resultados/oraculo_local.json).
El equipo marca después cómo rindió cada pieza publicada; los rasgos de las que superaron el promedio y de las que
rindieron bajo se suman al pedido de cada análisis nuevo. La tabla se crea con CREATE TABLE IF NOT EXISTS: no toca
ninguna otra tabla ni dato existente.
"""
from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent.parent / "resultados" / "oraculo_local.json"
MAX_IMAGENES = 8
LADO_MAX = 1024
CANALES = ("Instagram Carrusel / Feed", "Reels / TikTok", "X / Twitter", "Web / Home")
VEREDICTOS = ("Publicar así", "Ajustar antes de publicar", "Replantear enfoque")
RESULTADOS = ("Superó el promedio", "Rindió normal", "Rindió bajo")
CRITERIOS = {"gancho": "Gancho", "claridad_visual": "Claridad visual", "potencial_compartir": "Potencial de compartidos / guardados",
             "afinidad_audiencia": "Afinidad con la audiencia de Ámbito"}
_candado = threading.Lock()

TABLA = """
CREATE TABLE IF NOT EXISTS oraculo_aprendizaje (
    id          BIGSERIAL PRIMARY KEY,
    creado      TIMESTAMPTZ NOT NULL DEFAULT now(),
    autor       TEXT NOT NULL DEFAULT '',
    canal       TEXT NOT NULL DEFAULT '',
    tipo        TEXT NOT NULL DEFAULT '',
    tema        TEXT NOT NULL DEFAULT '',
    titulo      TEXT NOT NULL DEFAULT '',
    veredicto   TEXT NOT NULL DEFAULT '',
    puntajes    JSONB NOT NULL DEFAULT '{}'::jsonb,
    rasgos      TEXT NOT NULL DEFAULT '',
    resultado   TEXT NOT NULL DEFAULT '',
    metricas    JSONB NOT NULL DEFAULT '{}'::jsonb,
    actualizado TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


# ---------------------------------------------------------------- imágenes

def preparar_imagen(datos: bytes) -> bytes:
    """Achica la imagen en memoria (lado mayor ≤ 1024 px) y la pasa a JPEG calidad 80. Suelta todo lo intermedio."""
    from PIL import Image

    with Image.open(io.BytesIO(datos)) as im:
        im.draft("RGB", (LADO_MAX, LADO_MAX))  # JPEG grandes: decodifica ya achicado (menos RAM)
        im = im.convert("RGB")
        im.thumbnail((LADO_MAX, LADO_MAX))
        salida = io.BytesIO()
        im.save(salida, "JPEG", quality=80, optimize=True)
        im.close()
    return salida.getvalue()


# ---------------------------------------------------------------- almacenamiento

def _base():
    import momentos_entrevista as me

    return me if me.usa_base_de_datos() else None


_tabla_ok = False


def _con_tabla(trabajo):
    me = _base()

    def _hacer(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA)
                _tabla_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _local() -> list[dict]:
    return json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8")) if ARCHIVO_LOCAL.exists() else []


def _guardar_local(filas: list[dict]) -> None:
    ARCHIVO_LOCAL.parent.mkdir(exist_ok=True)
    tmp = ARCHIVO_LOCAL.with_suffix(".tmp")
    tmp.write_text(json.dumps(filas, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ARCHIVO_LOCAL)


def guardar(autor: str, canal: str, tipo: str, tema: str, titulo: str, veredicto: str, puntajes: dict,
            rasgos: str) -> int:
    """Suma un análisis nuevo (nunca pisa otro) y devuelve su id."""
    if _base() is None:
        with _candado:
            filas = _local()
            nuevo = max([0] + [f["id"] for f in filas]) + 1
            filas.append({"id": nuevo, "creado": time.strftime("%Y-%m-%d %H:%M"), "autor": autor, "canal": canal,
                          "tipo": tipo, "tema": tema, "titulo": titulo, "veredicto": veredicto, "puntajes": puntajes,
                          "rasgos": rasgos, "resultado": "", "metricas": {}})
            _guardar_local(filas)
            return nuevo

    def _ins(cur):
        cur.execute("INSERT INTO oraculo_aprendizaje (autor, canal, tipo, tema, titulo, veredicto, puntajes, rasgos) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s) RETURNING id",
                    (autor, canal, tipo, tema, titulo, veredicto, json.dumps(puntajes), rasgos))
        return cur.fetchone()[0]

    return _con_tabla(_ins)


def listar(n: int = 15) -> list[dict]:
    if _base() is None:
        with _candado:
            return list(reversed(_local()))[:n]

    def _sel(cur):
        cur.execute("SELECT id, to_char(creado AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM-DD HH24:MI'), "
                    "autor, canal, tipo, tema, titulo, veredicto, puntajes, rasgos, resultado, metricas "
                    "FROM oraculo_aprendizaje ORDER BY id DESC LIMIT %s", (n,))
        campos = ("id", "creado", "autor", "canal", "tipo", "tema", "titulo", "veredicto", "puntajes", "rasgos",
                  "resultado", "metricas")
        return [dict(zip(campos, f)) for f in cur.fetchall()]

    return _con_tabla(_sel)


def marcar(id_: int, resultado: str | None = None, metricas: dict | None = None) -> None:
    """Anota cómo rindió de verdad una pieza (y métricas opcionales). Solo cambia esa fila."""
    if resultado is not None and resultado not in RESULTADOS + ("",):
        raise ValueError("resultado inválido")
    if _base() is None:
        with _candado:
            filas = _local()
            for f in filas:
                if f["id"] == id_:
                    if resultado is not None:
                        f["resultado"] = resultado
                    if metricas is not None:
                        f["metricas"] = metricas
            _guardar_local(filas)
        return

    def _upd(cur):
        if resultado is not None:
            cur.execute("UPDATE oraculo_aprendizaje SET resultado = %s, actualizado = now() WHERE id = %s",
                        (resultado, id_))
        if metricas is not None:
            cur.execute("UPDATE oraculo_aprendizaje SET metricas = %s::jsonb, actualizado = now() WHERE id = %s",
                        (json.dumps(metricas), id_))

    _con_tabla(_upd)


def patrones(n: int = 5) -> tuple[list[dict], list[dict]]:
    """(los últimos que superaron el promedio, los últimos que rindieron bajo), para enseñarle al Oráculo."""
    filas = [f for f in listar(200) if f.get("resultado") in ("Superó el promedio", "Rindió bajo")]
    altos = [f for f in filas if f["resultado"] == "Superó el promedio"][:n]
    bajos = [f for f in filas if f["resultado"] == "Rindió bajo"][:n]
    return altos, bajos


# ---------------------------------------------------------------- análisis

ESQUEMA = {
    "type": "object",
    "properties": {
        "veredicto": {"type": "string", "enum": list(VEREDICTOS)},
        "resumen": {"type": "string"},
        "tema": {"type": "string"},
        "puntajes": {"type": "object", "properties": {k: {"type": "integer"} for k in CRITERIOS},
                     "required": list(CRITERIOS)},
        "diagnostico": {"type": "array", "items": {"type": "object", "properties": {
            "parte": {"type": "string"}, "funciona": {"type": "string"}, "frena": {"type": "string"}},
            "required": ["parte", "funciona", "frena"]}},
        "recomendaciones": {"type": "array", "items": {"type": "string"}},
        "propuestas": {"type": "array", "items": {"type": "object", "properties": {
            "titular": {"type": "string"}, "copy": {"type": "string"}}, "required": ["titular", "copy"]}},
        "rasgos": {"type": "string"},
    },
    "required": ["veredicto", "resumen", "tema", "puntajes", "diagnostico", "recomendaciones", "propuestas", "rasgos"],
}

SISTEMA = """Sos el Oráculo de Piezas de Ámbito, el diario de economía, finanzas y política de Argentina. Evaluás si una
pieza (placa, carrusel o nota) va a rendir en el canal elegido, con criterio de datos y de edición, y das un diagnóstico
directo, en español rioplatense, sin vueltas ni elogios vacíos.

Criterios de Ámbito:
- Gancho: lo primero que se ve (slide 1, titular) tiene que plantear una tensión, una cifra o una consecuencia para el
  bolsillo o el poder. En carruseles, el slide 1 decide todo.
- Claridad visual: jerarquía clara (un mensaje por placa), texto legible en celular, sin saturar (más de ~25 palabras
  por placa frena la lectura), contraste suficiente, coherencia visual entre slides, una sola marca de Ámbito.
- Potencial de compartidos / guardados: datos útiles, explicaciones paso a paso, listas, comparaciones y cifras que
  la gente quiere guardar o mandar.
- Afinidad con la audiencia de Ámbito: inversores, ahorristas, empresarios y lectores de economía y política; tono
  serio y claro, sin sensacionalismo ni clickbait.
- Retención de referencia del diario: 25 s de lectura promedio en web; una nota que retiene 40 s o más rinde bien.

Puntajes de 1 a 10 (10 = excelente). Veredicto:
- «Publicar así» si gancho y claridad están en 7 o más y no hay problemas de legibilidad;
- «Ajustar antes de publicar» si la idea sirve pero hay arreglos concretos;
- «Replantear enfoque» si el ángulo o el gancho no funcionan para ese canal.

En «diagnostico» va una entrada por slide (Slide 1, Slide 2…) o por párrafo / bloque de la nota (Titular, Bajada,
Párrafo 1…), con qué funciona y qué frena la lectura. «recomendaciones»: de 3 a 5 arreglos concretos y accionables.
«propuestas»: exactamente 2 alternativas mejoradas de titular de portada y su copy, listas para copiar; sin emojis,
sin inventar datos que no estén en la pieza. «rasgos»: una línea con los rasgos editoriales y visuales que definen la
pieza (formato, tipo de gancho, densidad de texto, uso de cifras, tono), para comparar con el rendimiento real.
No describas la imagen por describirla: evaluá."""


def _aprendizaje() -> str:
    try:
        altos, bajos = patrones()
    except Exception:
        return ""
    if not altos and not bajos:
        return ""
    lineas = ["\n\nAprendizaje con el rendimiento real de piezas de Ámbito (usalo para calibrar, sin copiarlo):"]
    if altos:
        lineas.append("Piezas que SUPERARON el promedio:")
        lineas += [f"- [{f['canal']}] {f['titulo'][:90]} · rasgos: {f['rasgos'][:220]}" for f in altos]
    if bajos:
        lineas.append("Piezas que RINDIERON BAJO:")
        lineas += [f"- [{f['canal']}] {f['titulo'][:90]} · rasgos: {f['rasgos'][:220]}" for f in bajos]
    return "\n".join(lineas)


def analizar(imagenes: list[bytes], canal: str, titulo: str = "", bajada: str = "", texto: str = "",
             tema: str = "") -> dict:
    """Analiza la pieza y devuelve el JSON del diagnóstico. Las imágenes ya vienen preparadas (preparar_imagen).
    Levanta services.ai_client.MotorNoDisponible si la IA no responde."""
    from google.genai import types

    from services import ai_client

    partes: list = []
    pedido = [f"Canal de destino: {canal}."]
    if tema:
        pedido.append(f"Tema o sección: {tema}.")
    if imagenes:
        pedido.append(f"La pieza tiene {len(imagenes)} imagen(es), en orden: " +
                      ("es una placa única." if len(imagenes) == 1 else "es un carrusel, Slide 1 primero."))
    if titulo or bajada or texto:
        pedido.append("Texto de la nota:\n" + "\n".join(x for x in (f"Título: {titulo}" if titulo else "",
                                                                     f"Bajada: {bajada}" if bajada else "",
                                                                     f"Texto:\n{texto[:12000]}" if texto else "") if x))
    partes.append("\n".join(pedido))
    for i, img in enumerate(imagenes, 1):
        partes.append(f"Slide {i}:")
        partes.append(types.Part.from_bytes(data=img, mime_type="image/jpeg"))
    datos, _ = ai_client.pedir_json(SISTEMA + _aprendizaje(), partes, ESQUEMA, perfil="consulta", max_tokens=8000)
    for k in CRITERIOS:
        try:
            datos["puntajes"][k] = max(1, min(10, int(datos["puntajes"].get(k, 5))))
        except (TypeError, ValueError):
            datos["puntajes"][k] = 5
    datos["propuestas"] = (datos.get("propuestas") or [])[:2]
    return datos
