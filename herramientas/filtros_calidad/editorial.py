"""Filtro 1 · Editorial: reglas de Ámbito por formato (titular, gancho, densidad, jerarquía, identidad).

Python puro, sin red: cada regla resta puntos sobre 100 y deja una acción concreta. Si el Oráculo ya miró la pieza con
IA (lectura visual de placas y carruseles), su gancho y su afinidad se mezclan con las reglas (40 %), porque las
reglas no pueden leer el texto que está dentro de una imagen.
"""
from __future__ import annotations

import re

from .base import EMOJI, item, palabras, resultado, tiene_cifra

FORMATOS = {"nota_web": "Nota web", "placa": "Placa", "carrusel": "Carrusel", "reel": "Reel / video",
            "x": "Posteo en X", "copy": "Copy de redes"}
# largo ideal del titular (caracteres) por formato: (mínimo, máximo cómodo, máximo duro)
LARGO = {"nota_web": (40, 100, 120), "placa": (20, 70, 95), "carrusel": (20, 70, 95), "reel": (15, 60, 80),
         "x": (30, 200, 260), "copy": (20, 110, 150)}
APERTURAS_VAGAS = ("lo que", "todo lo que", "esto es lo que", "mira", "atencion", "ojo", "conoce", "enterate",
                   "asi es", "esto paso", "lo que nadie")
CLICKBAIT = ("no vas a creer", "no lo vas a creer", "impactante", "increible", "escandalo", "furor", "lo que paso",
             "te sorprendera", "nadie esperaba", "vas a querer")
SIGLAS_OK = {"BCRA", "FMI", "INDEC", "AFIP", "ARCA", "YPF", "PBI", "IPC", "CEO", "EEUU", "UE", "IA", "PRO", "UCR",
             "CGT", "ANSES", "MERVAL", "CEPO", "IVA", "AMBA", "CABA", "BID", "OCDE", "ONU", "OTAN", "PYME", "PYMES"}


def _apertura_vaga(t: str) -> bool:
    from .base import sin_tildes

    t = sin_tildes(t.lower()).lstrip("¿¡\"«' ")
    return any(t.startswith(a + " ") or t == a for a in APERTURAS_VAGAS)


def _gritos(t: str) -> bool:
    largas = [p for p in re.findall(r"[A-ZÁÉÍÓÚÑ]{5,}", t) if p not in SIGLAS_OK]
    return bool(largas)


def evaluar(p: dict) -> dict:
    fmt = p.get("formato") or "nota_web"
    tit = (p.get("titulo") or "").strip()
    bajada = (p.get("bajada") or "").strip()
    texto = (p.get("texto") or "").strip()
    n_img = int(p.get("n_imagenes") or 0)
    social = fmt in ("placa", "carrusel", "reel", "copy", "x")
    puntos = 100.0
    fort: list[str] = []
    cumple: list[str] = []  # reglas de base que la pieza respeta: completan las fortalezas si hay pocas
    deb: list[dict] = []
    opo: list[dict] = []

    def restar(clave, grupo, texto_, accion, pts):
        nonlocal puntos
        puntos -= pts
        deb.append(item(clave, grupo, texto_, accion, pts))

    # ---- titular y gancho
    if not tit and not texto and not n_img:
        restar("sin_material", "titular", "No hay titular, copy ni imagen para evaluar.",
               "Cargá al menos el titular o el copy de la pieza.", 40)
    elif tit:
        mn, ideal, duro = LARGO.get(fmt, LARGO["nota_web"])
        n = len(tit)
        if n > duro:
            restar("titular_largo", "titular", f"El titular tiene {n} caracteres: en {FORMATOS[fmt].lower()} se corta "
                   "o se lee a medias.", f"Llevalo a menos de {ideal} caracteres dejando el dato y el actor.", 14)
        elif n > ideal:
            restar("titular_largo", "titular", f"El titular tiene {n} caracteres, por encima de los {ideal} "
                   "cómodos para este formato.", f"Recortalo a {ideal} caracteres o menos.", 6)
        elif n < mn:
            restar("titular_corto", "titular", "El titular es muy corto: le falta contexto para entender de qué se "
                   "trata.", "Sumá el actor o el dato que explica la noticia.", 8)
        else:
            fort.append(f"Titular de largo justo para {FORMATOS[fmt].lower()} ({n} caracteres).")
        if tiene_cifra(tit):
            fort.append("El titular trae una cifra concreta: en Ámbito es el patrón que más frena el scroll.")
        elif fmt in ("nota_web", "carrusel", "placa"):
            opo.append(item("sin_cifra", "titular", "El titular no tiene ninguna cifra.",
                            "Si la nota tiene un dato duro (monto, porcentaje, fecha), llevalo al titular.", 6))
        if _apertura_vaga(tit):
            restar("apertura_vaga", "titular", "El titular arranca con una fórmula vaga («Lo que…», «Mirá…»).",
                   "Empezá por el sujeto o el dato: qué pasó y a quién le pega.", 8)
        else:
            cumple.append("Arranca por el sujeto o el dato, sin fórmulas vagas: se entiende de qué se trata de entrada.")
        clickbait = any(c in tit.lower() for c in CLICKBAIT) or any(c in _sin(tit) for c in CLICKBAIT)
        if clickbait:
            restar("clickbait", "titular", "El titular usa palabras de clickbait que no van con el tono de Ámbito.",
                   "Reemplazalas por el hecho concreto: el dato convence más que el adjetivo.", 10)
        gritos = _gritos(tit)
        if gritos:
            restar("mayusculas", "titular", "Hay palabras enteras en mayúscula en el titular.",
                   "Escribilo en caja normal: la mayúscula sostenida se lee como grito.", 6)
        exclama = bool(re.search(r"[!¡]", tit) or "??" in tit)
        if exclama:
            restar("exclamaciones", "titular", "El titular tiene signos de exclamación.",
                   "Sacá los signos de exclamación: el tono de Ámbito es sobrio e informativo.", 5)
        if not (clickbait or gritos or exclama):
            cumple.append("Tono sobrio de Ámbito: sin clickbait, sin exclamaciones ni mayúsculas sostenidas.")
        if tit.endswith("?") and fmt == "nota_web":
            opo.append(item("titular_pregunta", "titular", "El titular es una pregunta.",
                            "Si la nota tiene la respuesta, ponela en el titular: rinde más que la pregunta.", 4))

    # ---- identidad Ámbito
    todo = " ".join((tit, bajada, texto))
    if EMOJI.search(todo):
        restar("emojis", "identidad", "La pieza usa emojis.", "Sacá los emojis: la identidad de Ámbito no los usa.", 8)
    elif todo.strip():
        cumple.append("Sin emojis: respeta la identidad visual de Ámbito.")
    if len(re.findall(r"#\w+", texto)) > 5:
        restar("hashtags", "identidad", "Hay más de 5 hashtags en el copy.", "Dejá 2 o 3 hashtags temáticos.", 4)

    # ---- jerarquía y densidad por formato
    if fmt == "nota_web":
        if not bajada:
            restar("sin_bajada", "bajada", "La nota no tiene bajada.",
                   "Sumá una bajada de una oración que agregue el porqué o el impacto.", 8)
        else:
            from .base import raices

            rt, rb = raices(tit), raices(bajada)
            if rt and len(rt & rb) / len(rt) > .6:
                restar("bajada_repite", "bajada", "La bajada repite casi las mismas palabras que el titular.",
                       "Usala para sumar información nueva: causa, consecuencia o el dato que falta.", 6)
            else:
                fort.append("La bajada suma información en vez de repetir el titular.")
        n_pal = palabras(texto)
        if texto and n_pal < 250:
            restar("cuerpo_corto", "cuerpo", f"El cuerpo tiene {n_pal} palabras: queda corto para retener lectura.",
                   "Desarrollá contexto, cifras y una voz experta hasta pasar las 350 palabras.", 10)
        if texto:
            parrafos = [x for x in re.split(r"\n\s*\n|\n", texto) if x.strip()]
            if parrafos:
                medio = sum(palabras(x) for x in parrafos) / len(parrafos)
                if medio > 90:
                    restar("parrafos_largos", "cuerpo", f"Los párrafos promedian {round(medio)} palabras: en el "
                           "celular se ven como un bloque.", "Cortá en párrafos de 40 a 60 palabras.", 6)
                elif len(parrafos) >= 4:
                    fort.append("Párrafos cortos: la nota se lee cómoda en el celular.")
            if n_pal >= 350 and not re.search(r"\n\s*(#+ |[A-ZÁÉÍÓÚ][^.\n]{3,60}\n)", texto):
                opo.append(item("sin_intertitulos", "cuerpo", "La nota no tiene intertítulos.",
                                "Sumá 2 o 3 intertítulos: ayudan a escanear y sostienen el scroll.", 5))
    elif social:
        n_copy = palabras(texto)
        tope = {"x": 50, "reel": 60}.get(fmt, 120)
        if n_copy > tope:
            restar("copy_largo", "cuerpo", f"El copy tiene {n_copy} palabras: más de {tope} se corta en el feed.",
                   f"Dejá el copy en menos de {tope} palabras y la primera línea como gancho.", 6)
        elif texto:
            fort.append("Copy de largo cómodo para el feed.")
        if fmt in ("placa", "carrusel") and tit and bajada:
            from .base import raices

            rt, rb = raices(tit), raices(bajada)
            if rt and len(rt & rb) / len(rt) <= .6:
                fort.append("Jerarquía clara: la volanta o el texto de apoyo suman información en vez de repetir el título.")
        if fmt == "placa" and tit and palabras(tit) <= 18:
            fort.append("Un solo mensaje por placa: se lee en un vistazo en el feed.")
        if fmt == "carrusel" and texto:
            bloques = [x for x in re.split(r"\n\s*\n", texto) if x.strip()]
            largos = [palabras(x) for x in bloques]
            if bloques and max(largos) <= 45:
                fort.append(f"Densidad equilibrada: cada slide se lee en pocos segundos (hasta {max(largos)} palabras).")
            cifras = len(re.findall(r"\d[\d.,]*", texto))
            if cifras >= 2:
                fort.append(f"El desarrollo trae {cifras} datos concretos que sostienen el recorrido de los slides.")
        if fmt == "carrusel":
            if n_img < 3:
                restar("carrusel_corto", "formato", "Un carrusel de menos de 3 slides rinde como una placa.",
                       "Sumá slides hasta 5 a 8, o publicalo como placa única.", 6)
            elif n_img > 10:
                restar("carrusel_largo", "formato", f"Son {n_img} slides: después de 10 se pierde a casi todos.",
                       "Condensá en 8 slides o menos.", 6)
            else:
                fort.append(f"Carrusel de {n_img} slides: largo que se completa.")

    # ---- imagen (medida en memoria por el Oráculo)
    medidas = p.get("medidas") or []
    if medidas:
        lado = min(min(m.get("ancho", 0), m.get("alto", 0)) for m in medidas)
        if lado and lado < 640:
            restar("imagen_chica", "imagen", "Alguna imagen llega con poca resolución.",
                   "Exportala a 1080 px de ancho como mínimo.", 6)
        bajos = sum(1 for m in medidas if (m.get("contraste") or 99) < 35)
        if bajos:
            restar("poco_contraste", "imagen", f"{bajos} imagen(es) con poco contraste: el texto se lee mal en el "
                   "celular.", "Subí el contraste entre el texto y el fondo (texto blanco sobre azul, o negro sobre "
                   "claro).", 6)
        elif medidas:
            fort.append("Buen contraste en las imágenes.")

    if len(fort) < 4:  # que siempre se vea por qué suma: primero lo propio de la pieza, después las reglas de base
        fort += cumple[:4 - len(fort)]
    reglas = max(0.0, min(100.0, puntos))
    explic = f"Reglas de Ámbito para {FORMATOS.get(fmt, fmt).lower()}: largo y gancho del titular, jerarquía, densidad e identidad."
    # ---- lectura visual de la IA (si la hubo): suma lo que las reglas no ven dentro de la imagen
    ia = p.get("ia") or {}
    pj = ia.get("puntajes") or {}
    if pj.get("gancho") is not None and pj.get("afinidad") is not None:
        visual = (float(pj["gancho"]) + float(pj["afinidad"])) / 2
        score = .6 * reglas + .4 * visual
        explic += " Incluye la lectura visual del Oráculo (gancho y afinidad con la audiencia)."
        for f in (ia.get("fortalezas") or [])[:2]:
            if f.get("punto"):
                fort.append(f["punto"])
        for d in (ia.get("debilidades") or [])[:2]:
            if d.get("punto") and d.get("ajuste"):
                deb.append(item("ia_" + re.sub(r"\W+", "_", d["punto"].lower())[:30], _grupo_ia(d), d["punto"],
                                d["ajuste"], round(max(4.0, (100 - visual) / 6), 1)))
    else:
        score = reglas
    return resultado("editorial", score, explic, fort, deb, opo)


def _grupo_ia(d: dict) -> str:
    """Ubica la observación de la IA en el mismo grupo que las reglas, para que se unan en una sola sugerencia."""
    t = _sin(f"{d.get('punto', '')} {d.get('ajuste', '')}".lower())
    for grupo, claves in (("titular", ("titul", "clickbait", "mayuscul", "gancho", "encabez")),
                          ("bajada", ("bajada", "subtitul")),
                          ("imagen", ("imagen", "foto", "contraste", "resolucion", "legib")),
                          ("cuerpo", ("parrafo", "cuerpo", "desarroll", "contexto", "dato")),
                          ("formato", ("slide", "carrusel", "copy", "hashtag"))):
        if any(c in t for c in claves):
            return grupo
    return "visual"


def _sin(t: str) -> str:
    from .base import sin_tildes

    return sin_tildes(t.lower())
