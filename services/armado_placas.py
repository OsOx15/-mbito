"""Mini-chat de Contenidos: de un texto en bruto (nota, gacetilla, bajada) a las placas de un carrusel.

La CM pega el texto y pide por chat cuántas placas y con qué lógica («armalo en 5 placas: gancho, 3 claves y
cierre»). Gemini devuelve las placas ya escritas y el editor las vuelca en el carrusel. Solo Google (perfil
«consulta»): los textos de la redacción no salen a OpenRouter. Rigor: nada que no esté en el texto.
"""
from __future__ import annotations

import json
import logging
import re

log = logging.getLogger(__name__)

MAX_TEXTO = 30000
MAX_HISTORIAL = 10
PLACAS_POR_DEFECTO = 5

_COMUN = """Sos editor de redes de Ámbito, un diario económico argentino. La CM te pega un texto en bruto y te pide \
cómo dividirlo en placas de carrusel. Reglas fijas:
- Todo sale del texto: no inventes datos, cifras, nombres, cargos, fechas ni citas. Las citas textuales van \
literales, copiadas tal cual.
- ORDEN DE AUTOR: si la CM da un orden («gancho, 3 claves y cierre», «primero la cifra, después la cita del CEO»), \
seguilo a rajatabla: mismo orden, misma función para cada placa y exactamente la cantidad de placas pedida (contando \
portada y cierre). No agregues, no saques ni fusiones placas, aunque te parezca mejor otra estructura. Si no dice \
cuántas, armá {defecto} en total contando portada y cierre.
- MODO LITERAL (si la CM lo pide): usá las frases del texto tal cual, sin reescribir, resumir ni cambiar palabras; \
solo elegí qué fragmento va en cada placa. Repartí el texto parejo entre las placas y cortá solo entre oraciones completas (nunca a mitad de una palabra ni de una oración). En MODO LITERAL no agregues **negritas** ni //palabras clave//: dejá solo las que ya vengan escritas en el texto. MODO OPTIMIZADO: podés sintetizar y \
reescribir para diseño, siempre sin inventar.
- Frases cortas y directas para diseño, en español rioplatense, sin emojis, sin signos de exclamación, sin hashtags \
genéricos. Mayúsculas editoriales normales.
- Si en la charla la CM pide cambios («la tercera más corta», «sacá la cifra»), devolvé TODAS las placas de nuevo \
con el cambio aplicado.
- "respuesta": una o dos oraciones para la CM contando cómo lo dividiste (o qué cambiaste).
{reglas}"""

SISTEMA_JUEVES = _COMUN + """
Formato Jueves de CEOs (entrevista a un CEO). "placas": lista en orden; cada una con "tipo" ("portada", \
"contexto", "cita" o "cierre"), "cita" y "texto":
- portada: la primera. "cita": la frase textual más fuerte del entrevistado (sin comillas). "texto": "".
- contexto: "texto" de presentación de la empresa y la entrevista (hasta 60 palabras), con **negritas** en los \
datos clave. "cita": "".
- cita: "cita" textual (sin comillas, de una a cinco líneas) con UNA palabra clave entre //doble barra//; "texto" \
que desarrolla la idea (hasta 55 palabras) con **negritas** en lo importante.
- cierre: la última. "cita": "Leé la entrevista completa en ambito.com" salvo que la CM pida otra cosa; "texto": \
una bajada corta con un #hashtag de la empresa o el tema si sale del texto.
"ficha": nombre, cargo y empresa del entrevistado si están en el texto (si no, "")."""

SISTEMA_REDES = _COMUN + """
Formato General redes (carrusel de noticia). Devolvé:
- "titular": la portada, de 6 a 14 palabras, con UNA palabra clave (1 a 4 palabras, literal del titular) entre \
//doble barra//. "bajada": una o dos oraciones que completen el titular sin repetirlo.
- "paginas": las placas del medio, cada una con "a" (título corto, hasta 8 palabras) y "c" (desarrollo, hasta 45 \
palabras). La cantidad es el total pedido menos portada y cierre.
- "cierre": {{"t": título corto del cierre, "b": una oración}}."""

_TEXTO = {"type": "string"}
ESQUEMA_JUEVES = {
    "type": "object",
    "properties": {
        "respuesta": _TEXTO,
        "ficha": {"type": "object", "properties": {"nombre": _TEXTO, "cargo": _TEXTO, "empresa": _TEXTO},
                  "required": ["nombre", "cargo", "empresa"]},
        "placas": {"type": "array", "items": {
            "type": "object",
            "properties": {"tipo": {"type": "string", "enum": ["portada", "contexto", "cita", "cierre"]},
                           "cita": _TEXTO, "texto": _TEXTO},
            "required": ["tipo", "cita", "texto"]}},
    },
    "required": ["respuesta", "ficha", "placas"],
}
ESQUEMA_REDES = {
    "type": "object",
    "properties": {
        "respuesta": _TEXTO, "titular": _TEXTO, "bajada": _TEXTO,
        "paginas": {"type": "array", "items": {"type": "object", "properties": {"a": _TEXTO, "c": _TEXTO},
                                               "required": ["a", "c"]}},
        "cierre": {"type": "object", "properties": {"t": _TEXTO, "b": _TEXTO}, "required": ["t", "b"]},
    },
    "required": ["respuesta", "titular", "bajada", "paginas", "cierre"],
}


def _reglas_equipo() -> str:
    try:
        import memoria_ia
        reglas = (memoria_ia.leer_reglas("editorial") or "").strip()
        return f"\nCriterio editorial del equipo (respetalo):\n{reglas[:4000]}\n" if reglas else ""
    except Exception as error:  # sin base: se arma igual con las reglas fijas
        log.warning("armado de placas: sin reglas del equipo (%s)", type(error).__name__)
        return ""


def _cuantas(r: dict, jueves: bool) -> int:
    if jueves:
        return len([p for p in r.get("placas", []) if isinstance(p, dict)])
    return len([p for p in r.get("paginas", []) if isinstance(p, dict)]) + 2  # portada + medio + cierre


def _recortar(r: dict, jueves: bool, cantidad: int) -> dict:
    """Si sobran placas, deja la cantidad pedida (la última, el cierre, siempre queda)."""
    if jueves:
        placas = [p for p in r.get("placas", []) if isinstance(p, dict)]
        if len(placas) > cantidad >= 2:
            r["placas"] = placas[:cantidad - 1] + placas[-1:]
    else:
        paginas = [p for p in r.get("paginas", []) if isinstance(p, dict)]
        if len(paginas) > max(0, cantidad - 2):
            r["paginas"] = paginas[:max(0, cantidad - 2)]
    return r


_MARCA = re.compile(r"(\*\*\*|\*\*|\*(?=\S)|//)(.+?)\1", re.S)


def sin_marcas_nuevas(r: dict, original: str) -> dict:
    """Modo Literal: saca las **negritas** y //palabras clave// que no estaban escritas en el texto original.

    Las que la CM escribió a mano (el mismo tramo marcado igual en el original) se conservan o se reponen."""
    original = original or ""
    manuales = list(_MARCA.finditer(original))

    def limpiar(t):
        if not isinstance(t, str):
            return t
        t = _MARCA.sub(lambda m: m.group(0) if m.group(0) in original else m.group(2), t)
        for m in manuales:  # las marcas que la CM escribió a mano vuelven si la IA las sacó
            if m.group(2) in t and m.group(0) not in t:
                t = t.replace(m.group(2), m.group(0), 1)
        return t

    def recorrer(x):
        if isinstance(x, dict):
            return {k: (recorrer(v) if k not in ("respuesta", "tipo") else v) for k, v in x.items()}
        if isinstance(x, list):
            return [recorrer(v) for v in x]
        return limpiar(x)

    return recorrer(r)


def armar(plantilla: str, texto: str, pedido: str, historial: list | None = None, seccion: str = "",
          on_espera=None, cantidad: int | None = None) -> dict:
    """Devuelve el JSON del esquema (jueves o redes). Levanta ValueError si falta el texto.

    Con cantidad: se exige ese total de placas; si la IA no cumple, se le pide una vez más y, si sobran, se recortan."""
    from services import ai_client

    texto = (texto or "").strip()[:MAX_TEXTO]
    if len(texto) < 40:
        raise ValueError("texto")
    jueves = "jueves" in (plantilla or "").lower()
    sistema = (SISTEMA_JUEVES if jueves else SISTEMA_REDES).format(defecto=PLACAS_POR_DEFECTO, reglas=_reglas_equipo())
    charla = "\n".join(f"{'CM' if m.get('rol') == 'user' else 'Vos'}: {str(m.get('texto', ''))[:600]}"
                       for m in (historial or [])[-MAX_HISTORIAL:] if isinstance(m, dict))
    contenido = (f"<texto_en_bruto>\n{texto}\n</texto_en_bruto>\n\n"
                 + (f"Sección: {seccion}\n\n" if seccion else "")
                 + (f"<charla_previa>\n{charla}\n</charla_previa>\n\n" if charla else "")
                 + f"Pedido de la CM: {(pedido or '').strip()[:800] or 'Armá el carrusel.'}")
    esquema = ESQUEMA_JUEVES if jueves else ESQUEMA_REDES

    def _pedir(extra: str = "") -> dict:
        ultimo = None
        for _ in range(2):  # un corte de la IA (cupo, demora, JSON cortado) se reintenta una vez
            try:
                r, _modelo = ai_client.pedir_json(sistema, contenido + extra, esquema, perfil="consulta",
                                                  max_tokens=16384, on_espera=on_espera)
                if isinstance(r, dict):
                    return r
                ultimo = RuntimeError("respuesta vacía")
            except ai_client.MotorNoDisponible as error:
                ultimo = error
            except Exception as error:  # noqa: BLE001 - se registra y se reintenta
                log.warning("armado de placas: %s: %s", type(error).__name__, error)
                ultimo = error
        raise ultimo or RuntimeError("respuesta vacía")

    try:
        resultado = _pedir()
    except Exception as error:  # noqa: BLE001 - ningún motor respondió: se reparte el texto con reglas locales
        from services import respaldo_local

        log.warning("armado de placas: respaldo local (%s)", type(error).__name__)
        return respaldo_local.armado(plantilla, texto, cantidad)
    if cantidad and _cuantas(resultado, jueves) != cantidad:
        n = _cuantas(resultado, jueves)
        log.info("armado de placas: pidió %s placas y vinieron %s; se corrige", cantidad, n)
        try:
            otra = _pedir(f"\n\nIMPORTANTE: devolviste {n} placas y se pidieron EXACTAMENTE {cantidad} en total "
                          "(contando portada y cierre). Rehacelo con esa cantidad exacta, respetando el orden de autor.")
            if abs(_cuantas(otra, jueves) - cantidad) < abs(n - cantidad) or _cuantas(otra, jueves) == cantidad:
                resultado = otra
        except Exception as error:  # noqa: BLE001 - se usa la primera respuesta
            log.warning("armado de placas: la corrección falló (%s)", type(error).__name__)
        resultado = _recortar(resultado, jueves, cantidad)
    return json.loads(json.dumps(resultado, ensure_ascii=False))
