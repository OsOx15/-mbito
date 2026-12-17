"""
Diseño de las láminas 16:9 de Comercial con la identidad aprobada (brand_kit/: estetica.md y brand_tokens.json).

Cada lámina se arma una sola vez como una lista de elementos (rectángulos, imágenes y textos ya cortados en líneas)
sobre un lienzo de 1920×1080, y esa misma lista se dibuja tres veces:
- vista previa (PIL), para revisar y editar en pantalla;
- .pptx editable (python-pptx), con cajas de texto reales;
- .pdf apaisado de 297 × 167 mm (ReportLab), con Lato y Source Serif 4 incrustadas, fondos y links clicables.
Así lo que se ve en la app es lo que se descarga.

Tres plantillas (TEMAS): Editorial Institucional, Impacto Visual y Ejecutivo / Lectura Rápida. Reglas del kit que
se respetan acá (no las decide el modelo):
- Solo la paleta aprobada: cobalto #022AAA, azul Ámbito #0088CD, celeste, cian, hielo, blanco, gris de portada
  #E5E5E5 y negro titular #050505. Sin blanco puro ni grises neutros como fondo.
- Títulos en Source Serif 4 con la segunda parte en cursiva; cuerpo en Lato; volantas en mayúsculas espaciadas.
- Margen de 128 px, títulos a la izquierda, filetes de 2 px arriba de columnas y celdas, esquinas rectas.
- Logos reales del kit (brand_kit/assets/), «ámbito» una sola vez por lámina. Arcos y espectro solo sobre azul.
- Texto mínimo de 24 px en el lienzo; si un texto no entra, se achica hasta ese mínimo y se avisa.
"""
from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets_esteticas"
FUENTES_DIR = ASSETS / "fuentes"

W, H, M = 1920, 1080, 128
ASC = 0.80  # posición de la línea de base dentro del renglón (igual en vista previa y PDF)

FUENTES = {
    "lato": "Lato-Regular.ttf", "lato_bold": "Lato-Bold.ttf", "lato_black": "Lato-Black.ttf",
    "lato_light": "Lato-Light.ttf", "lato_italic": "Lato-Italic.ttf",
    "serif": "SourceSerif4-Regular.ttf", "serif_semi": "SourceSerif4-Semibold.ttf", "serif_it": "SourceSerif4-It.ttf",
}
# nombre de la familia en PowerPoint / Google Slides: (familia, negrita, cursiva)
FUENTES_PPTX = {
    "lato": ("Lato", False, False), "lato_bold": ("Lato", True, False), "lato_black": ("Lato Black", False, False),
    "lato_light": ("Lato Light", False, False), "lato_italic": ("Lato", False, True),
    "serif": ("Source Serif 4", False, False), "serif_semi": ("Source Serif 4 Semibold", False, False),
    "serif_it": ("Source Serif 4", False, True),
}

# ---------------------------------------------------------------- identidad (brand_kit/)

# Paleta aprobada (brand_kit/brand_tokens.json). Sin grises neutros ni blanco puro como fondo de lámina: el único
# fondo claro es el gris de portada #E5E5E5.
COBALTO, AZUL_AMB, CELESTE, CIAN, HIELO, BLANCO, GRIS, NEGRO = (
    "#022AAA", "#0088CD", "#55B3D8", "#7FCDE5", "#BFE6EF", "#FFFFFF", "#E5E5E5", "#050505")
AZUL_P, AZUL, CEL, CEL_C = COBALTO, AZUL_AMB, CELESTE, CIAN  # nombres que siguen usando el .docx y la tabla
KIT = Path(__file__).resolve().parent.parent / "brand_kit" / "assets"

# fondos: cobalto (contenido y datos), azul Ámbito (láminas conceptuales, con arcos y espectro), gris (portada o base
# clara). «interior» es el fondo de toda lámina que no figura en «fondos».
TEMAS = {
    "editorial": {
        "nombre": "Editorial Institucional",
        "para": "Propuestas comerciales y reportes ejecutivos",
        "desc": "Portada y cierre en cobalto pleno, interiores claros, títulos serif con cursiva y mucho aire.",
        "fondos": {"portada": "cobalto", "cierre": "cobalto"}, "interior": "gris",
        "titulo_tam": 72, "puntos": "lista",
    },
    "impacto": {
        "nombre": "Impacto Visual",
        "para": "Pitches rápidos y eventos",
        "desc": "Casi todo en cobalto, cifras grandes, imágenes protagonistas y poco texto por lámina.",
        "fondos": {"portada": "gris", "cita": "azul", "cierre": "azul"}, "interior": "cobalto",
        "titulo_tam": 64, "puntos": "columnas",
    },
    "ejecutivo": {
        "nombre": "Ejecutivo / Lectura Rápida",
        "para": "Enviar por mail a clientes o directorios",
        "desc": "Base clara, tablas limpias, grillas numeradas y barra de acento: se lee en 30 segundos.",
        "fondos": {"portada": "cobalto", "cierre": "cobalto"}, "interior": "gris",
        "titulo_tam": 56, "puntos": "grilla", "barra": True,
    },
}
TEMA_DEFECTO = "editorial"
# estéticas anteriores (Julito, pedidos viejos): pasan a la más parecida de las nuevas
EQUIVALENCIAS = {"comercial": "editorial", "ambito": "ejecutivo", "conecta": "impacto", "impulsa": "impacto",
                 "enfoques": "impacto"}
FONDO_COLOR = {"cobalto": COBALTO, "azul": AZUL_AMB, "gris": GRIS}
SIN_FOTO = ("cierre", "tabla", "cronograma", "datos")  # layouts que ocupan todo el ancho


def clave_tema(clave: str | None) -> str:
    if clave in TEMAS:
        return clave
    return EQUIVALENCIAS.get(clave or "", TEMA_DEFECTO)


def fondo_de(T: dict, layout: str) -> str:
    return T["fondos"].get(layout, T["interior"])


def colores(fondo: str) -> dict:
    """Combinaciones permitidas por el kit (nada de cian, celeste ni hielo sobre azul Ámbito; nada de azul Ámbito
    sobre cobalto)."""
    if fondo == "cobalto":
        return dict(titulo=BLANCO, enfasis=CIAN, cuerpo=HIELO, suave=HIELO, volanta=CIAN, acento=CIAN,
                    filete=CELESTE, cifra=BLANCO, oscuro=True)
    if fondo == "azul":  # blanco a 24 px o más; acentos cobalto solo en negrita o desde 32 px
        return dict(titulo=BLANCO, enfasis=BLANCO, cuerpo=BLANCO, suave=BLANCO, volanta=BLANCO, acento=COBALTO,
                    filete=COBALTO, cifra=BLANCO, oscuro=True)
    return dict(titulo=NEGRO, enfasis=COBALTO, cuerpo=NEGRO, suave=NEGRO, volanta=COBALTO, acento=COBALTO,
                filete=COBALTO, cifra=COBALTO, oscuro=False)


# ---------------------------------------------------------------- texto

@lru_cache(maxsize=256)
def _fuente_pil(clave: str, tam: float):
    from PIL import ImageFont

    return ImageFont.truetype(str(FUENTES_DIR / FUENTES[clave]), tam)


@lru_cache(maxsize=8192)
def _ancho100(clave: str, texto: str) -> float:
    return _fuente_pil(clave, 100).getlength(texto)


def ancho(texto: str, clave: str, tam: float, track: float = 0) -> float:
    return _ancho100(clave, texto) * tam / 100 + track * tam * max(len(texto) - 1, 0)


def cortar(texto: str, clave: str, tam: float, w: float, track: float = 0) -> list[str]:
    lineas: list[str] = []
    for parrafo in (texto or "").split("\n"):
        palabras = parrafo.split()
        if not palabras:
            lineas.append("")
            continue
        actual = palabras[0]
        for p in palabras[1:]:
            prueba = f"{actual} {p}"
            if ancho(prueba, clave, tam, track) <= w:
                actual = prueba
            else:
                lineas.append(actual)
                actual = p
        lineas.append(actual)
    while lineas and lineas[-1] == "":
        lineas.pop()
    return lineas


def texto(x, y, w, contenido, fuente, tam, color, lead=1.3, track=0.0, align="left", max_h=None, min_tam=None,
          avisos=None, campo=""):
    """Caja de texto. Si hay alto máximo, achica la letra hasta que entre (y avisa si ni así)."""
    contenido = (contenido or "").strip()
    if not contenido:
        return None
    t = tam
    lineas = cortar(contenido, fuente, t, w, track)
    if max_h:
        minimo = min_tam or tam * 0.6
        while len(lineas) * t * lead > max_h and t > minimo:
            t = max(minimo, t * 0.94)
            lineas = cortar(contenido, fuente, t, w, track)
        if len(lineas) * t * lead > max_h + 1 and avisos is not None:
            avisos.append(f"El texto de «{campo}» es largo y no entra bien: conviene acortarlo.")
    return {"t": "texto", "x": x, "y": y, "w": w, "h": len(lineas) * t * lead, "lineas": lineas,
            "contenido": contenido, "fuente": fuente, "tam": t, "color": color, "lead": lead, "track": track,
            "align": align}


def rect(x, y, w, h, color, r=0):
    return {"t": "rect", "x": x, "y": y, "w": w, "h": h, "color": color, "r": r}


def imagen(x, y, w, h, im):
    return {"t": "img", "x": x, "y": y, "w": w, "h": h, "im": im}


# ---------------------------------------------------------------- imágenes

def foto(datos: bytes, w: int, h: int, modo: str = "bn"):
    """Imagen de apoyo recortada al cuadro (cover). Nunca a color: «duotono» (cobalto a blanco, sobre fondos
    oscuros) o «bn» (blanco y negro, sobre el gris)."""
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGB")
    escala = max(w / im.width, h / im.height)
    nuevo = (max(w, round(im.width * escala)), max(h, round(im.height * escala)))
    im = im.resize(nuevo, Image.LANCZOS)
    izq, arr = (im.width - w) // 2, int((im.height - h) * 0.35)
    im = im.crop((izq, arr, izq + w, arr + h))
    gris = ImageOps.autocontrast(im.convert("L"), cutoff=1)
    if modo == "duotono":
        return ImageOps.colorize(gris, black=COBALTO, white=BLANCO).convert("RGBA")
    return gris.convert("RGBA")


def logo_cliente(datos: bytes, w: int, h: int):
    """Logo del cliente dentro de una tarjeta blanca de esquinas rectas (contain, con aire)."""
    from PIL import Image, ImageOps

    tarjeta = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    lg = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGBA")
    caja = lg.getchannel("A").getbbox()
    if caja:
        lg = lg.crop(caja)
    pad = round(h * 0.18)
    lg.thumbnail((w - 2 * pad, h - 2 * pad), Image.LANCZOS)
    tarjeta.alpha_composite(lg, ((w - lg.width) // 2, (h - lg.height) // 2))
    return tarjeta


# ---------------------------------------------------------------- marcas y tramas del kit

@lru_cache(maxsize=16)
def _kit(nombre: str):
    """PNG real del brand kit, recortado a su contenido (sin aire transparente alrededor)."""
    from PIL import Image

    im = Image.open(KIT / nombre).convert("RGBA")
    caja = im.getchannel("A").getbbox()
    return im.crop(caja) if caja else im


@lru_cache(maxsize=4)
def _trama(nombre: str):
    """Trama del kit a tamaño de lámina: arcos 1920×1080, espectro 1920×20."""
    from PIL import Image

    im = Image.open(KIT / "tramas" / nombre).convert("RGBA")
    return im.resize((W, 20 if nombre.startswith("espectro") else H), Image.LANCZOS)


def logo_ambito(x, y, w, oscuro: bool):
    """«ámbito» del kit: blanco sobre cobalto o azul, azul sobre el gris. Va una sola vez por lámina."""
    im = _kit("logo_ambito_blanco.png" if oscuro else "logo_ambito_azul.png")
    h = round(w * im.height / im.width)
    return imagen(x, y, w, h, im), h


def logo_enfoques(x, y, h, oscuro: bool):
    """Logo real de Enfoques (lente + ENFOQUES): blanco sobre fondos oscuros, cobalto sobre el gris."""
    im = _kit("logo_enfoques_blanco.png" if oscuro else "logo_enfoques_azul.png")
    w = round(h * im.width / im.height)
    return imagen(x, y, w, h, im), w


def _par_marcas(els: list, lg: dict, h_lg: float, C: dict, lado: str, alto_enf: int) -> None:
    """Suma Enfoques junto al «ámbito» ya ubicado (`lg`), separados por un filete vertical de 2 px.
    lado="izq": Enfoques va a la izquierda de ámbito; "der": a la derecha."""
    cy = lg["y"] + h_lg / 2
    sep = 34
    if lado == "izq":
        e, w = logo_enfoques(0, cy - alto_enf / 2, alto_enf, C["oscuro"])
        e["x"] = lg["x"] - 2 * sep - 2 - w
        els.append(rect(lg["x"] - sep - 2, cy - alto_enf * 0.8, 2, alto_enf * 1.6, C["filete"]))
    else:
        e, w = logo_enfoques(lg["x"] + lg["w"] + 2 * sep + 2, cy - alto_enf / 2, alto_enf, C["oscuro"])
        els.append(rect(lg["x"] + lg["w"] + sep, cy - alto_enf * 0.8, 2, alto_enf * 1.6, C["filete"]))
    els.append(e)


def _rgb(hexa: str) -> tuple[int, int, int]:
    h = hexa.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


VELO = 0.86  # fondo con foto: velo cobalto entre 85 y 98 % (kit)


@lru_cache(maxsize=12)
def fondo_editorial(datos: bytes):
    """Imagen a sangre para fondo: duotono cobalto → hielo y velo cobalto al 86 %: queda como textura, el texto
    blanco conserva todo el contraste."""
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("L")
    escala = max(W / im.width, H / im.height)
    im = im.resize((max(W, round(im.width * escala)), max(H, round(im.height * escala))), Image.LANCZOS)
    izq, arr = (im.width - W) // 2, (im.height - H) // 2
    im = ImageOps.autocontrast(im.crop((izq, arr, izq + W, arr + H)), cutoff=1)
    duo = ImageOps.colorize(im, black=COBALTO, white=HIELO).convert("RGBA")
    velo = Image.new("RGBA", (W, H), _rgb(COBALTO) + (round(255 * VELO),))
    duo.alpha_composite(velo)
    return duo


def fondo_trama(variante: int = 0) -> bytes:
    """Respaldo sin IA: cobalto con el isotipo Lente del kit en blanco al 7 %, grande y saliendo del borde derecho."""
    from PIL import Image

    base = Image.new("RGBA", (W, H), _rgb(COBALTO) + (255,))
    lente = _kit("tramas/lente_isotipo_blanco.png")
    alto = 1300 if variante == 0 else 1150  # sale por el borde derecho y no cruza los textos (van a la izquierda)
    lente = lente.resize((round(alto * lente.width / lente.height), alto), Image.LANCZOS)
    lente.putalpha(lente.getchannel("A").point(lambda a: round(a * 0.07)))
    x, y = (W - lente.width * 0.42, (H - alto) / 2) if variante == 0 else (W - lente.width * 0.4, -alto * 0.3)
    base.alpha_composite(lente, (round(x), round(y)))
    buf = io.BytesIO()
    base.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _arcos(els: list, nombre: str) -> None:
    """Arcos (trazo cian + punto cobalto, salen del borde) y espectro abajo: solo sobre azul Ámbito."""
    els.append(imagen(0, 0, W, H, _trama(nombre)))
    els.append(imagen(0, H - 20, W, 20, _trama("espectro_5_azules.png")))


def _volanta(x, y, w, txt, C, avisos=None):
    return texto(x, y, w, (txt or "").upper(), "lato_bold", 24, C["volanta"], lead=1.3, track=0.2, max_h=64,
                 avisos=avisos, campo="volanta")


def _titulo(x, y, w, titulo, enfasis, C, tam, max_lineas, min_tam, avisos, align="left"):
    """Título serif semibold y, en renglón propio, su segunda parte en cursiva con el mismo cuerpo. Achica los dos
    juntos hasta que entran en `max_lineas`. Devuelve (elementos, alto)."""
    titulo, enfasis = (titulo or "").strip(), (enfasis or "").strip()
    if not titulo and not enfasis:
        return [], 0
    t = tam
    while True:
        n = len(cortar(titulo, "serif_semi", t, w)) + len(cortar(enfasis, "serif_it", t, w))
        if n <= max_lineas or t <= min_tam:
            break
        t = max(min_tam, t * 0.94)
    if n > max_lineas and avisos is not None:
        avisos.append("El título es largo y no entra bien: conviene acortarlo.")
    els, yy = [], y
    for txt, fuente, color in ((titulo, "serif_semi", C["titulo"]), (enfasis, "serif_it", C["enfasis"])):
        e = texto(x, yy, w, txt, fuente, t, color, lead=1.05, align=align)
        if e:
            els.append(e)
            yy += e["h"]
    return els, yy - y


def _tarjeta_cliente(logo_cli, x, y, C, etiqueta_txt="PROPUESTA PARA"):
    w, h = 300, 140
    return [texto(x, y, w, etiqueta_txt, "lato_bold", 24, C["volanta"], lead=1.3, track=0.2),
            imagen(x, y + 44, w, h, logo_cliente(logo_cli, w, h))]


# ---------------------------------------------------------------- láminas

def construir(d: dict, clave_tema_: str, n: int, total: int, logo_cli: bytes | None = None,
              etiqueta: bool = False, enfoques: bool = False) -> tuple[list[dict], list[str]]:
    """Elementos de una lámina (lienzo 1920×1080, márgenes de 128) y avisos de legibilidad.
    `etiqueta` queda por compatibilidad: las plantillas nuevas no llevan la etiqueta de contenido de marca.
    `enfoques`: suma el logo de Enfoques junto al de Ámbito (portada, cierre y pie de las interiores).
    Si la lámina trae `imagen_fondo` ("ia" o "trama"), su imagen va a sangre como fondo cobalto en vez de panel."""
    T = TEMAS[clave_tema(clave_tema_)]
    lay = d.get("layout") or "contenido_bullets"
    fondo = fondo_de(T, lay)
    avisos: list[str] = []
    con_fondo = d.get("imagen_fondo") in ("ia", "trama") and bool(d.get("imagen")) and lay not in SIN_FOTO
    if con_fondo:
        fondo = "cobalto"  # foto con velo cobalto: se lee como cobalto (kit)
    C = colores(fondo)
    els: list[dict] = [rect(0, 0, W, H, FONDO_COLOR[fondo])]
    if con_fondo:
        try:
            if d["imagen_fondo"] == "ia":
                els.append(imagen(0, 0, W, H, fondo_editorial(d["imagen"])))
            else:
                from PIL import Image
                els.append(imagen(0, 0, W, H, Image.open(io.BytesIO(d["imagen"])).convert("RGBA")))
        except Exception:
            avisos.append("El fondo no se pudo leer: la lámina va en cobalto liso.")
    con_foto = bool(d.get("imagen")) and lay not in SIN_FOTO and not con_fondo
    panel_x = 1152
    if con_foto:  # sin fotos a color: duotono cobalto sobre fondos oscuros, blanco y negro sobre el gris
        try:
            els.append(imagen(panel_x, 0, W - panel_x, H,
                              foto(d["imagen"], W - panel_x, H, "duotono" if C["oscuro"] else "bn")))
        except Exception:
            avisos.append("La imagen de apoyo no se pudo leer (probá con JPG o PNG).")
            con_foto = False
    x0, x1 = M, (panel_x - 96 if con_foto else W - M)
    w = x1 - x0

    if lay == "portada":
        return _portada(d, fondo, C, els, avisos, x0, x1, con_foto, logo_cli, enfoques)
    if lay == "cierre":
        return _cierre(d, fondo, C, els, avisos, logo_cli, enfoques)

    if fondo == "azul":
        _arcos(els, "arcos_proposito.png")
    if T.get("barra") and not C["oscuro"]:
        els.append(rect(0, 0, W, 12, COBALTO))  # barra de acento de Ejecutivo
    # pie: número de lámina a la izquierda y «ámbito» a la derecha, dentro del margen
    lg, h_lg = logo_ambito(x1 - 150, 0, 150, C["oscuro"])
    lg["y"] = H - 60 - h_lg
    els.append(lg)
    if enfoques:
        _par_marcas(els, lg, h_lg, C, "izq", 22)
    num = f"{n:02d} / {total:02d}" if T.get("barra") else f"{n:02d}"
    els.append(texto(M, H - 60 - 30, 300, num, "lato_bold", 24, C["suave"], lead=1.25, track=0.1))

    if lay == "cita":
        return _cita(d, fondo, C, els, avisos, x0, w)

    y = M
    if (d.get("volanta") or "").strip():
        t = _volanta(x0, y, w, d["volanta"], C, avisos)
        els.append(t)
        y += t["h"] + 20
    tam = T["titulo_tam"] - (8 if lay in ("dato_destacado", "datos", "tabla", "cronograma") else 0)
    e, h = _titulo(x0, y, min(w, 1500), d.get("titulo"), d.get("enfasis"), C, tam, 3, 44, avisos)
    els += e
    y += h + (56 if h else 0)
    y_max = H - M
    if lay == "contenido_bullets":
        _puntos(d, T, C, els, avisos, x0, y, w, y_max)
    elif lay == "dos_columnas":
        _columnas(d, C, els, avisos, x0, y, w, y_max)
    elif lay == "dato_destacado":
        _dato(d, C, els, avisos, x0, y, w, y_max)
    elif lay == "datos":
        _datos(d, C, els, avisos, x0, y, w, y_max)
    elif lay == "cronograma":
        _cronograma(d, C, els, avisos, x0, y, w, y_max)
    elif lay == "tabla":
        _tabla(d, C, els, avisos, x0, y, w, y_max, fondo)
    return els, avisos


def _puntos(d, T, C, els, avisos, x0, y, w, y_max):
    intro = (d.get("texto") or "").strip()
    puntos = [p.strip() for p in (d.get("puntos") or []) if isinstance(p, str) and p.strip()]
    if intro:
        t = texto(x0, y, min(w, 1400), intro, "lato", 30, C["cuerpo"], lead=1.45,
                  max_h=(y_max - y) * (0.4 if puntos else 1), min_tam=24, avisos=avisos, campo="texto")
        els.append(t)
        y += t["h"] + 36
    if not puntos:
        return
    if T["puntos"] == "columnas" and 2 <= len(puntos) <= 4:  # Impacto: pocas ideas, una por columna
        _celdas(puntos, C, els, avisos, x0, y, w, y_max, len(puntos), False, 30)
    elif T["puntos"] == "grilla" and len(puntos) >= 2:  # Ejecutivo: grilla numerada
        _celdas(puntos, C, els, avisos, x0, y, w, y_max, 3 if len(puntos) in (3, 5, 6, 9) else 2, True, 28)
    else:
        _lista(puntos, C, els, avisos, x0, y, min(w, 1400), y_max)


def _lista(puntos, C, els, avisos, x0, y, w, y_max):
    for tam in (30, 28, 26, 24):
        lead, sep = 1.45, tam * 0.7
        alto = sum(len(cortar(p, "lato", tam, w - 40)) * tam * lead + sep for p in puntos) - sep
        if alto <= y_max - y:
            break
    else:
        avisos.append("Hay demasiados puntos para una sola lámina: conviene dividirla en dos.")
    for p in puntos:
        t = texto(x0 + 40, y, w - 40, p, "lato", tam, C["cuerpo"], lead=lead)
        els.append(rect(x0, y + tam * lead / 2 - 5, 10, 10, C["acento"]))
        els.append(t)
        y += t["h"] + sep


def _celdas(items, C, els, avisos, x0, y, w, y_max, cols, numerar, tam0):
    """Celdas con filete de 2 px arriba (sin cajas ni esquinas redondeadas)."""
    gap_x, gap_y = 56, 40
    filas = -(-len(items) // cols)
    cw = (w - gap_x * (cols - 1)) / cols
    extra = 24 * 1.3 + 10 if numerar else 0
    for tam in range(tam0, 23, -2):
        alturas = [max(20 + extra + len(cortar(p, "lato", tam, cw)) * tam * 1.4 for p in items[f * cols:(f + 1) * cols])
                   for f in range(filas)]
        if sum(alturas) + gap_y * (filas - 1) <= y_max - y:
            break
    else:
        avisos.append("Hay demasiado texto para la grilla: conviene acortar los puntos o dividir la lámina.")
    yy = y
    for f in range(filas):
        for c, p in enumerate(items[f * cols:(f + 1) * cols]):
            cx = x0 + c * (cw + gap_x)
            els.append(rect(cx, yy, cw, 2, C["filete"]))
            ty = yy + 20
            if numerar:
                els.append(texto(cx, ty, cw, f"{f * cols + c + 1:02d}", "lato_bold", 24, C["volanta"], lead=1.3,
                                 track=0.1))
                ty += extra
            els.append(texto(cx, ty, cw, p, "lato", tam, C["cuerpo"], lead=1.4))
        yy += alturas[f] + gap_y


def _columnas(d, C, els, avisos, x0, y, w, y_max):
    gap = 96
    cw = (w - gap) / 2
    for i, (tit, txt) in enumerate(((d.get("col1_titulo"), d.get("col1_texto")),
                                    (d.get("col2_titulo"), d.get("col2_texto")))):
        cx = x0 + i * (cw + gap)
        els.append(rect(cx, y, cw, 2, C["filete"]))
        yy = y + 20
        t = texto(cx, yy, cw, tit, "serif_semi", 36, C["titulo"], lead=1.1, max_h=36 * 1.1 * 2, min_tam=30,
                  avisos=avisos, campo=f"columna {i + 1}")
        if t:
            els.append(t)
            yy += t["h"] + 16
        t = texto(cx, yy, cw, txt, "lato", 28, C["cuerpo"], lead=1.45, max_h=y_max - yy, min_tam=24,
                  avisos=avisos, campo=f"columna {i + 1}")
        if t:
            els.append(t)


def _dato(d, C, els, avisos, x0, y, w, y_max):
    cifra = (d.get("cifra") or "").strip()
    if cifra:
        tam = 132
        while ancho(cifra, "lato_light", tam, -0.02) > w and tam > 72:
            tam *= 0.94
        t = texto(x0 - tam * 0.03, y, w + tam, cifra, "lato_light", tam, C["cifra"], lead=1.0, track=-0.02)
        els.append(t)
        y += t["h"] + 28
        els.append(rect(x0, y, 120, 2, C["filete"]))
        y += 2 + 28
    t = texto(x0, y, min(w, 1200), d.get("texto"), "lato", 34, C["cuerpo"], lead=1.4, max_h=y_max - y, min_tam=24,
              avisos=avisos, campo="texto")
    if t:
        els.append(t)


def _datos(d, C, els, avisos, x0, y, w, y_max):
    """De 2 a 4 cifras en grilla (Lato Light, tracking −0,02 em) con su lectura debajo."""
    kpis = [k for k in (d.get("kpis") or []) if isinstance(k, dict) and _s(k.get("cifra"))][:4]
    if not kpis:
        return _dato(d, C, els, avisos, x0, y, w, y_max)
    intro = (d.get("texto") or "").strip()
    if intro:
        t = texto(x0, y, min(w, 1400), intro, "lato", 30, C["cuerpo"], lead=1.45, max_h=30 * 1.45 * 2, min_tam=24,
                  avisos=avisos, campo="texto")
        els.append(t)
        y += t["h"] + 40
    n, gap = len(kpis), 64
    cw = (w - gap * (n - 1)) / n
    tam = {1: 132, 2: 120, 3: 104}.get(n, 96)
    while max(ancho(_s(k["cifra"]), "lato_light", tam, -0.02) for k in kpis) > cw and tam > 56:
        tam *= 0.94
    if tam < 64:
        avisos.append("Alguna cifra es muy larga para la grilla: conviene acortarla.")
    for i, k in enumerate(kpis):
        cx = x0 + i * (cw + gap)
        els.append(rect(cx, y, cw, 2, C["filete"]))
        els.append(texto(cx - tam * 0.03, y + 24, cw + tam, _s(k["cifra"]), "lato_light", tam, C["cifra"], lead=1.0,
                         track=-0.02))
        ty = y + 24 + tam + 20
        t = texto(cx, ty, cw, _s(k.get("texto")), "lato", 26, C["cuerpo"], lead=1.4, max_h=y_max - ty, min_tam=24,
                  avisos=avisos, campo="cifras")
        if t:
            els.append(t)


def _cita(d, fondo, C, els, avisos, x0, w):
    cita = (d.get("cita") or d.get("texto") or "").strip()
    autor = (d.get("autor") or "").strip()
    h_autor = 90 if autor else 0
    if fondo == "azul":  # los arcos ocupan la mitad de arriba: la cita va abajo, sin cruzarlos
        y, y_max, tam = 590, H - M, 56
    else:
        els.append(texto(x0 - 8, M - 40, 220, "“", "serif_semi", 220, C["enfasis"], lead=1.0))
        y, y_max, tam = M + 170, H - M, 64
    t = texto(x0, y, min(w, 1400), cita, "serif_it", tam, C["titulo"], lead=1.15, max_h=y_max - y - h_autor,
              min_tam=36, avisos=avisos, campo="cita")
    if t:
        els.append(t)
        y += t["h"] + 36
    if autor:
        els.append(rect(x0, y, 120, 2, C["filete"]))
        els.append(texto(x0, y + 20, min(w, 1400), autor.upper(), "lato_bold", 24, C["volanta"], lead=1.35,
                         track=0.2, max_h=70, avisos=avisos, campo="autor"))
    return els, avisos


def _portada(d, fondo, C, els, avisos, x0, x1, con_foto, logo_cli, enfoques=False):
    w = x1 - x0
    if fondo == "gris" and not con_foto:  # sin foto: bloques cobalto del collage de portada
        for bx, by, bw, bh, color in ((1232, 128, 288, 336, COBALTO), (1520, 464, 272, 232, AZUL_AMB),
                                      (1232, 464, 288, 232, HIELO), (1520, 696, 272, 160, COBALTO)):
            els.append(rect(bx, by, bw, bh, color))
        x1 = 1232 - 96
        w = x1 - x0
    ancho_vol = w
    if logo_cli:
        try:
            els += _tarjeta_cliente(logo_cli, x1 - 300, M, C)
            ancho_vol = w - 340
        except Exception:
            avisos.append("El logo del cliente no se pudo leer (probá con PNG o JPG).")
            logo_cli = None
    if (d.get("volanta") or "").strip():
        els.append(_volanta(x0, M, ancho_vol, d["volanta"], C, avisos))
    # pie: filete de 2 px y «ámbito» a la derecha (la única marca de la lámina)
    y_pie = H - 96
    x_fin = (W - M) if not con_foto else x1
    lg, h_lg = logo_ambito(x_fin - 200, 0, 200, C["oscuro"])
    lg["y"] = y_pie - h_lg / 2
    fin_filete = x_fin - 200 - 48
    if enfoques:
        n0 = len(els)
        _par_marcas(els, lg, h_lg, C, "izq", 28)
        fin_filete = min(e["x"] for e in els[n0:]) - 48
    els.append(rect(x0, y_pie, fin_filete - x0, 2, C["filete"]))
    els.append(lg)
    # título abajo a la izquierda, apoyado sobre el filete
    abajo, arriba = y_pie - 72, M + (230 if logo_cli else 90)
    ancho_t = min(w, 1300)
    bajada = (d.get("texto") or "").strip()
    tb = texto(x0, 0, min(ancho_t, 1100), bajada, "lato", 30, C["suave"], lead=1.4, max_h=30 * 1.4 * 3, min_tam=24,
               avisos=avisos, campo="bajada") if bajada else None
    h_bajada = tb["h"] + 36 if tb else 0
    max_lin = max(2, min(4, int((abajo - arriba - h_bajada) // (88 * 1.05))))
    e, h = _titulo(x0, 0, ancho_t, d.get("titulo"), d.get("enfasis"), C, 88, max_lin, 56, avisos)
    y = max(arriba, abajo - h_bajada - h)
    for el in e:
        el["y"] += y
    els += e
    if tb:
        tb["y"] = y + h + 36
        els.append(tb)
    if y + h + h_bajada > abajo + 8:
        avisos.append("La portada tiene mucho texto: acortá el título o la bajada.")
    return els, avisos


def _cierre(d, fondo, C, els, avisos, logo_cli, enfoques=False):
    if fondo == "azul":
        _arcos(els, "arcos_cierre.png")
    ancho_t = 820 if fondo == "azul" else 1300  # sobre azul, el texto no cruza los arcos
    cuerpo = (d.get("texto") or "").strip()
    tb = texto(M, 0, min(ancho_t, 1000), cuerpo, "lato", 30, C["suave"], lead=1.4, max_h=30 * 1.4 * 4, min_tam=24,
               avisos=avisos, campo="texto") if cuerpo else None
    e, h = _titulo(M, 0, ancho_t, d.get("titulo"), d.get("enfasis"), C, 88, 4, 56, avisos)
    alto = h + (tb["h"] + 40 if tb else 0)
    y = max(M + 80, (H - alto) / 2 - 60)
    for el in e:
        el["y"] += y
    els += e
    if tb:
        tb["y"] = y + h + 40
        els.append(tb)
    lg, h_lg = logo_ambito(M, 0, 180, True)
    lg["y"] = H - M - h_lg
    els.append(lg)
    if enfoques:
        _par_marcas(els, lg, h_lg, C, "der", 26)
    if logo_cli:
        try:
            els += _tarjeta_cliente(logo_cli, W - M - 300, H - M - 184, C, "PARA")
        except Exception:
            pass
    if y + alto > H - M - h_lg - 40:
        avisos.append("El cierre tiene mucho texto: acortalo.")
    return els, avisos


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _solo_dibujo(el):
    """Marca un elemento que solo se dibuja en la vista previa y en el PDF: en el .pptx lo reemplaza un objeto real."""
    if el:
        el["solo_dibujo"] = True
    return el


PAD_TABLA = 20


def _tabla(d, C, els, avisos, x0, y, w, y_max, fondo):
    """Tabla de dos columnas al estilo del kit: encabezado en volanta, filete de 2 px y renglones separados por filetes
    finos, sin cajas. Si no entra achica la letra (hasta 24 px) y, si igual no entra, la parte en dos tablas."""
    filas = [(_s(f[0]), _s(f[1])) for f in (d.get("filas") or [])
             if isinstance(f, (list, tuple)) and len(f) >= 2 and _s(f[0])]
    if not filas:
        return
    enc = [_s(e) for e in (d.get("encabezados") or [])][:2]
    if len(enc) < 2 or not any(enc):
        enc = ["Formato", "Cantidad"]
    disp, gap = y_max - y, 72
    alto_enc = 24 * 1.3 + 22
    elegido = None
    for ncol in (1, 2):
        cw = w if ncol == 1 else (w - gap) / 2
        por = -(-len(filas) // ncol)
        trozos = [t for t in (filas[i * por:(i + 1) * por] for i in range(ncol)) if t]
        for tam in (30, 28, 26, 24):
            val_w = min(max(180, max(ancho(c, "lato_bold", tam) for _f, c in filas) + 2 * PAD_TABLA), cw * 0.45)
            alturas = [[max(tam * 1.3 + 26, len(cortar(f, "lato", tam, cw - val_w - PAD_TABLA)) * tam * 1.3 + 26)
                        for f, _c in t] for t in trozos]
            elegido = (cw, val_w, trozos, tam, alturas)
            if max(alto_enc + sum(a) for a in alturas) <= disp:
                break
        else:
            continue  # con una sola tabla no entra: se prueba con dos
        break
    else:
        avisos.append("La tabla tiene demasiadas filas para una sola lámina: conviene dividirla.")
    cw, val_w, trozos, tam, alturas = elegido
    fondo_hex = FONDO_COLOR[fondo]
    tablas, dib = [], []
    for i, t in enumerate(trozos):
        tx, yy = x0 + i * (cw + gap), y
        dib.append(texto(tx, yy, cw - val_w, enc[0].upper(), "lato_bold", 24, C["volanta"], lead=1.3, track=0.12))
        dib.append(texto(tx + cw - val_w, yy, val_w, enc[1].upper(), "lato_bold", 24, C["volanta"], lead=1.3,
                         track=0.12, align="right"))
        dib.append(rect(tx, yy + alto_enc - 2, cw, 2, C["filete"]))
        yy += alto_enc
        for j, (f, c) in enumerate(t):
            h = alturas[i][j]
            n_lin = len(cortar(f, "lato", tam, cw - val_w - PAD_TABLA))
            dib.append(texto(tx, yy + (h - n_lin * tam * 1.3) / 2, cw - val_w - PAD_TABLA, f, "lato", tam,
                             C["cuerpo"], lead=1.3))
            dib.append(texto(tx + cw - val_w, yy + (h - tam * 1.3) / 2, val_w, c, "lato_bold", tam, C["titulo"],
                             lead=1.3, align="right"))
            if j < len(t) - 1:
                dib.append(rect(tx, yy + h - 1, cw, 1, C["filete"]))
            yy += h
        tablas.append({"x": tx, "y": y, "w": cw, "cant_w": val_w, "alto_enc": alto_enc, "alturas": alturas[i],
                       "filas": t, "tam": tam, "enc": fondo_hex, "enc_txt": C["volanta"], "fila": fondo_hex,
                       "fondo": fondo_hex, "txt": C["cuerpo"], "linea": C["filete"], "encabezados": enc})
    els += [_solo_dibujo(e) for e in dib if e]
    alto_total = max(alto_enc + sum(t["alturas"]) for t in tablas)
    els.append({"t": "tabla", "x": x0, "y": y, "w": w, "h": alto_total, "tablas": tablas})


def _cronograma(d, C, els, avisos, x0, y, w, y_max):
    """De una a tres columnas, una por etapa (filete arriba): nombre, período y entregables."""
    etapas = [e for e in (d.get("etapas") or []) if isinstance(e, dict)][:3]
    if not etapas:
        return
    n, gap = len(etapas), 64
    cw = (w - gap * (n - 1)) / n

    def columna(e, cx, tam):
        sal, yy = [rect(cx, y, cw, 2, C["filete"])], y + 20
        t = texto(cx, yy, cw, _s(e.get("nombre")), "serif_semi", 36, C["titulo"], lead=1.1, max_h=36 * 1.1 * 2,
                  min_tam=30)
        if t:
            sal.append(t)
            yy += t["h"] + 8
        t = texto(cx, yy, cw, _s(e.get("periodo")), "lato", 24, C["volanta"], lead=1.3, max_h=24 * 1.3 * 2, min_tam=24)
        if t:
            sal.append(t)
            yy += t["h"] + 20
        for p in e.get("entregables") or []:
            t = texto(cx + 28, yy, cw - 28, _s(p), "lato", tam, C["cuerpo"], lead=1.4)
            if not t:
                continue
            sal.append(rect(cx, yy + tam * 1.4 / 2 - 5, 10, 10, C["acento"]))
            sal.append(t)
            yy += t["h"] + tam * 0.5
        return sal, yy - y

    for tam in (28, 26, 24):
        cols = [columna(e, x0 + i * (cw + gap), tam) for i, e in enumerate(etapas)]
        if max(h for _x, h in cols) <= y_max - y:
            break
    else:
        avisos.append("Hay demasiado texto en las etapas para una sola lámina: conviene acortar los entregables.")
    for sal, _h in cols:
        els += sal


# ---------------------------------------------------------------- dibujo: vista previa

def a_png(els: list[dict], escala: float = 0.5) -> bytes:
    from PIL import Image, ImageDraw

    lienzo = Image.new("RGBA", (round(W * escala), round(H * escala)), (255, 255, 255, 255))
    dib = ImageDraw.Draw(lienzo)
    s = escala
    for e in els:
        if e["t"] == "rect":
            x0, y0 = e["x"] * s, e["y"] * s
            caja = (x0, y0, max(x0, (e["x"] + e["w"]) * s - 1), max(y0, (e["y"] + e["h"]) * s - 1))
            if e["r"]:
                dib.rounded_rectangle(caja, radius=e["r"] * s, fill=e["color"])
            else:
                dib.rectangle(caja, fill=e["color"])
        elif e["t"] == "img":
            tam = (max(1, round(e["w"] * s)), max(1, round(e["h"] * s)))
            im = e["im"].convert("RGBA").resize(tam, Image.LANCZOS)
            lienzo.alpha_composite(im, (round(e["x"] * s), round(e["y"] * s)))
            dib = ImageDraw.Draw(lienzo)
        elif e["t"] == "texto":
            _texto_pil(dib, e, s)
    buf = io.BytesIO()
    lienzo.convert("RGB").save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _x_linea(e, linea):
    if e["align"] == "left":
        return e["x"]
    w = ancho(linea, e["fuente"], e["tam"], e["track"])
    return e["x"] + (e["w"] - w) / (2 if e["align"] == "center" else 1)


def _base(e, i):
    return e["y"] + i * e["tam"] * e["lead"] + e["tam"] * (e["lead"] - 1) / 2 + e["tam"] * ASC


def _texto_pil(dib, e, s):
    fuente = _fuente_pil(e["fuente"], e["tam"] * s)
    for i, linea in enumerate(e["lineas"]):
        x, y = _x_linea(e, linea) * s, _base(e, i) * s
        if not e["track"]:
            dib.text((x, y), linea, font=fuente, fill=e["color"], anchor="ls")
            continue
        extra = e["track"] * e["tam"] * s
        for ch in linea:
            dib.text((x, y), ch, font=fuente, fill=e["color"], anchor="ls")
            x += fuente.getlength(ch) + extra


# ---------------------------------------------------------------- dibujo: PDF

_REGISTRADAS = False


def _registrar_pdf():
    global _REGISTRADAS
    if _REGISTRADAS:
        return
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    for clave, archivo in FUENTES.items():
        pdfmetrics.registerFont(TTFont(f"amb_{clave}", str(FUENTES_DIR / archivo)))
    _REGISTRADAS = True


# URLs, «www.», correos y dominios escritos a mano (solo ASCII: «ámbito.com» no se toma como link)
_LINK = re.compile(r"https?://[^\s<>\"]+|www\.[^\s<>\"]+|[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"
                   r"|(?<![\w@.])[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:com|ar|org|net|io|gob)(?:\.ar)?(?:/[^\s<>\"]*)?")
PDF_ANCHO_MM = 297  # A4 apaisado de ancho; el alto sale del 16:9 (167 mm)


def _destino(txt: str) -> str:
    if "@" in txt and not txt.lower().startswith(("http", "www.")):
        return "mailto:" + txt
    return txt if txt.lower().startswith("http") else "https://" + txt


def _links_pdf(c, e) -> None:
    """Hace clicables las direcciones de una caja de texto (rectángulo del tamaño de cada link)."""
    for i, linea in enumerate(e["lineas"]):
        for m in _LINK.finditer(linea):
            txt = m.group(0).rstrip(".,;:)»”")
            if not txt:
                continue
            x = _x_linea(e, linea) + ancho(linea[:m.start()], e["fuente"], e["tam"], e["track"])
            x += e["track"] * e["tam"] if m.start() else 0
            w = ancho(txt, e["fuente"], e["tam"], e["track"])
            base = H - _base(e, i)
            c.linkURL(_destino(txt), (x, base - e["tam"] * 0.22, x + w, base + e["tam"] * 0.8), relative=1,
                      thickness=0)


def a_pdf(paginas: list[list[dict]], titulo: str = "Propuesta") -> bytes:
    """PDF apaisado de 297 × 167 mm (16:9), con fondos, tramas e imágenes dibujados y los links clicables."""
    from reportlab.lib.colors import HexColor
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    _registrar_pdf()
    buf = io.BytesIO()
    pag_w = PDF_ANCHO_MM * mm
    escala = pag_w / W
    c = canvas.Canvas(buf, pagesize=(pag_w, H * escala))
    c.setTitle(titulo)
    c.setAuthor("Ámbito")
    for els in paginas:
        c.scale(escala, escala)
        for e in els:
            if e["t"] == "rect":
                c.setFillColor(HexColor(e["color"]))
                if e["r"]:
                    c.roundRect(e["x"], H - e["y"] - e["h"], e["w"], e["h"], e["r"], stroke=0, fill=1)
                else:
                    c.rect(e["x"], H - e["y"] - e["h"], e["w"], e["h"], stroke=0, fill=1)
            elif e["t"] == "img":
                im = e["im"]
                tope = 2 * max(e["w"], e["h"])  # sin resolución de más: el PDF queda liviano
                if max(im.size) > tope:
                    im = im.copy()
                    im.thumbnail((tope, tope))
                c.drawImage(ImageReader(im), e["x"], H - e["y"] - e["h"], e["w"], e["h"], mask="auto")
            elif e["t"] == "texto":
                c.setFillColor(HexColor(e["color"]))
                c.setFont(f"amb_{e['fuente']}", e["tam"])
                for i, linea in enumerate(e["lineas"]):
                    c.drawString(_x_linea(e, linea), H - _base(e, i), linea, charSpace=e["track"] * e["tam"])
                _links_pdf(c, e)
        c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- dibujo: PowerPoint

def _tabla_pptx(sl, tb: dict, EMU: int, rgb) -> None:
    """Tabla real y editable de PowerPoint (dos columnas) con los colores y la letra de la lámina."""
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.oxml.ns import qn
    from pptx.util import Emu, Pt

    filas = tb["filas"]
    alto_total = tb["alto_enc"] + sum(tb["alturas"])
    forma = sl.shapes.add_table(len(filas) + 1, 2, Emu(round(tb["x"] * EMU)), Emu(round(tb["y"] * EMU)),
                                Emu(round(tb["w"] * EMU)), Emu(round(alto_total * EMU)))
    tabla = forma.table
    estilo = tabla._tbl.tblPr.find(qn("a:tableStyleId"))
    if estilo is not None:
        estilo.text = "{2D5ABB26-0587-4C30-8999-92F81FD0307C}"  # «sin estilo, sin cuadrícula»: manda el color de cada celda
    tabla.horz_banding = False
    tabla.first_row = True
    tabla.columns[0].width = Emu(round((tb["w"] - tb["cant_w"]) * EMU))
    tabla.columns[1].width = Emu(round(tb["cant_w"] * EMU))
    tabla.rows[0].height = Emu(round(tb["alto_enc"] * EMU))
    for i, h in enumerate(tb["alturas"]):
        tabla.rows[i + 1].height = Emu(round(h * EMU))

    def celda(i, j, contenido, negrita, relleno, color, alinear):
        c = tabla.cell(i, j)
        c.fill.solid()
        c.fill.fore_color.rgb = rgb(relleno)
        c.vertical_anchor = MSO_ANCHOR.MIDDLE
        c.margin_left = c.margin_right = Emu(round(PAD_TABLA * EMU))
        c.margin_top = c.margin_bottom = Emu(round(4 * EMU))
        p = c.text_frame.paragraphs[0]
        p.alignment = alinear
        r = p.add_run()
        r.text = contenido
        r.font.name, r.font.bold, r.font.italic = "Lato", negrita, False
        r.font.size = Pt(round((tb["tam"] - (2 if i == 0 else 0)) * 0.5 * 2) / 2)
        r.font.color.rgb = rgb(color)

    enc = tb.get("encabezados") or ["Formato", "Cantidad"]
    celda(0, 0, enc[0], True, tb["enc"], tb["enc_txt"], PP_ALIGN.LEFT)
    celda(0, 1, enc[1], True, tb["enc"], tb["enc_txt"], PP_ALIGN.RIGHT)
    for i, (f, n) in enumerate(filas):
        relleno = tb["fila"] if i % 2 == 0 else tb["fondo"]
        celda(i + 1, 0, f, False, relleno, tb["txt"], PP_ALIGN.LEFT)
        celda(i + 1, 1, n, True, relleno, tb["txt"], PP_ALIGN.RIGHT)


def a_pptx(paginas: list[list[dict]], titulo: str = "Propuesta") -> bytes:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
    from pptx.util import Emu, Pt

    EMU = 6350  # 1 px del lienzo de 1920 = 6350 EMU (13,333 × 7,5 pulgadas)
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(W * EMU), Emu(H * EMU)
    prs.core_properties.title = titulo
    prs.core_properties.author = "Ámbito"
    vacia = prs.slide_layouts[6]

    def rgb(c):
        return RGBColor.from_string(c.lstrip("#").upper())

    for els in paginas:
        sl = prs.slides.add_slide(vacia)
        for e in els:
            if e.get("solo_dibujo"):  # lo dibujado a mano de la tabla: en PowerPoint va la tabla real
                continue
            x, y, w, h = (Emu(round(v * EMU)) for v in (e["x"], e["y"], e["w"], max(e["h"], 1)))
            if e["t"] == "tabla":
                for tb in e["tablas"]:
                    _tabla_pptx(sl, tb, EMU, rgb)
            elif e["t"] == "rect":
                if e["x"] == 0 and e["y"] == 0 and e["w"] == W and e["h"] == H:  # fondo de la diapositiva
                    sl.background.fill.solid()
                    sl.background.fill.fore_color.rgb = rgb(e["color"])
                    continue
                forma = sl.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE if e["r"] else MSO_SHAPE.RECTANGLE, x, y, w, h)
                if e["r"]:
                    forma.adjustments[0] = min(0.5, e["r"] / max(1, min(e["w"], e["h"])))
                forma.fill.solid()
                forma.fill.fore_color.rgb = rgb(e["color"])
                forma.line.fill.background()
                forma.shadow.inherit = False
            elif e["t"] == "img":
                im = e["im"]
                tope = 2 * max(e["w"], e["h"])
                if max(im.size) > tope:
                    im = im.copy()
                    im.thumbnail((tope, tope))
                buf = io.BytesIO()
                if im.mode == "RGBA" and im.getchannel("A").getextrema()[0] < 255:
                    im.save(buf, "PNG", optimize=True)
                else:
                    im.convert("RGB").save(buf, "JPEG", quality=88)
                buf.seek(0)
                sl.shapes.add_picture(buf, x, y, w, h)
            elif e["t"] == "texto":
                caja = sl.shapes.add_textbox(x, y, Emu(round((e["w"] + 4) * EMU)), h)
                tf = caja.text_frame
                tf.word_wrap = True
                tf.auto_size = MSO_AUTO_SIZE.NONE
                tf.vertical_anchor = MSO_ANCHOR.TOP
                tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
                familia, negrita, cursiva = FUENTES_PPTX[e["fuente"]]
                # una caja por bloque, con sus párrafos: se edita como texto normal
                for i, parrafo in enumerate(e["contenido"].split("\n")):
                    p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                    p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}[e["align"]]
                    p.line_spacing = e["lead"] * 0.83  # PowerPoint mide el renglón con 1,2 × el cuerpo
                    r = p.add_run()
                    r.text = parrafo
                    f = r.font
                    f.name, f.bold, f.italic = familia, negrita, cursiva
                    f.size = Pt(round(e["tam"] * 0.5 * 2) / 2)
                    f.color.rgb = rgb(e["color"])
                    if e["track"]:
                        r._r.get_or_add_rPr().set("spc", str(round(e["track"] * e["tam"] * 0.5 * 100)))
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- dibujo: Word

def a_docx(deck: list[dict], clave_tema: str = "comercial", logo_cli: bytes | None = None) -> bytes:
    """Documento de propuesta en Word: portada, un encabezado numerado por bloque (0-10) con su contenido, tabla real
    Formato | Cantidad, roles en tabla de dos columnas y cronograma por etapas. Lato si está disponible; si no, Calibri.
    Sin imágenes obligatorias (solo el logo del cliente, si lo hay)."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    from generador_presentaciones import NOMBRES_BLOQUE

    familia = "Lato" if (FUENTES_DIR / FUENTES["lato"]).exists() else "Calibri"
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2.3)
    sec.top_margin = sec.bottom_margin = Cm(2.2)
    portada = next((d for d in deck if d.get("layout") == "portada"), {})
    doc.core_properties.author = "Ámbito"
    doc.core_properties.title = _s(portada.get("titulo")) or "Propuesta"

    def azul(h):
        return RGBColor.from_string(h.lstrip("#").upper())

    def estilo(nombre, tam, color=AZUL_P, negrita=None, antes=None, despues=None):
        e = doc.styles[nombre]
        e.font.name, e.font.size = familia, Pt(tam)
        if color:
            e.font.color.rgb = azul(color)
        if negrita is not None:
            e.font.bold = negrita
        rfonts = e.element.get_or_add_rPr().get_or_add_rFonts()
        for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):  # el tema del Word pisaría la fuente
            rfonts.attrib.pop(qn(f"w:{a}"), None)
        for a in ("ascii", "hAnsi", "eastAsia", "cs"):
            rfonts.set(qn(f"w:{a}"), familia)
        if antes is not None:
            e.paragraph_format.space_before = Pt(antes)
        if despues is not None:
            e.paragraph_format.space_after = Pt(despues)

    estilo("Normal", 11, color="#1B2430", despues=6)
    estilo("Title", 28, negrita=True, despues=6)
    estilo("Subtitle", 14, color=AZUL, negrita=False, despues=4)
    estilo("Heading 1", 18, negrita=True, antes=22, despues=8)
    estilo("Heading 2", 14, negrita=True, antes=14, despues=6)
    estilo("Heading 3", 12, negrita=True, antes=10, despues=4)
    estilo("List Bullet", 11, color="#1B2430", despues=3)

    def parrafos(texto, estilo_=None):
        for linea in _s(texto).split("\n"):
            if linea.strip():
                doc.add_paragraph(linea.strip(), style=estilo_)

    def celda_relleno(celda, hexa):
        tc_pr = celda._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), hexa.lstrip("#").upper())
        tc_pr.append(shd)

    def tabla(encabezados, filas, anchos, derecha=()):
        t = doc.add_table(rows=1, cols=len(encabezados))
        t.style = "Table Grid"
        t.autofit = False
        for j, h in enumerate(encabezados):
            c = t.rows[0].cells[j]
            c.width = Cm(anchos[j])
            celda_relleno(c, AZUL_P)
            p = c.paragraphs[0]
            r = p.add_run(h)
            r.bold = True
            r.font.color.rgb = azul(BLANCO)
            if j in derecha:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for fila in filas:
            cs = t.add_row().cells
            for j, valor in enumerate(fila):
                cs[j].width = Cm(anchos[j])
                lineas = [x.strip() for x in _s(valor).split("\n") if x.strip()] or [""]
                for k, linea in enumerate(lineas):
                    con_punto = linea.startswith("• ")
                    texto_ = linea[2:] if con_punto else linea
                    if k == 0 and not con_punto:
                        p = cs[j].paragraphs[0]
                        p.add_run(texto_)
                    elif k == 0:
                        p = cs[j].paragraphs[0]
                        p.style = doc.styles["List Bullet"]
                        p.add_run(texto_)
                    else:
                        p = cs[j].add_paragraph(texto_, style="List Bullet" if con_punto else None)
                    if j in derecha:
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        doc.add_paragraph()

    hechos: set[int] = set()
    for d in deck:
        lay, b = d.get("layout"), d.get("bloque")
        if lay == "cierre":
            continue
        if lay == "portada":
            doc.add_heading(f"0. {NOMBRES_BLOQUE[0]}", 1)
            doc.add_paragraph(_s(d.get("titulo")) or "Propuesta", style="Title")
            if logo_cli:
                try:
                    from PIL import Image

                    im = Image.open(io.BytesIO(logo_cli)).convert("RGBA")
                    buf_logo = io.BytesIO()
                    im.save(buf_logo, "PNG")
                    buf_logo.seek(0)
                    doc.add_picture(buf_logo, width=Cm(4.2))
                except Exception:
                    pass  # un logo ilegible no frena el documento
            parrafos(d.get("texto"), "Subtitle")
            hechos.add(0)
            continue
        if isinstance(b, int) and b in NOMBRES_BLOQUE:
            if b not in hechos:
                doc.add_heading(f"{b}. {NOMBRES_BLOQUE[b]}", 1)
                hechos.add(b)
            sub = _s(d.get("titulo"))
            if sub and sub.lower() != NOMBRES_BLOQUE[b].lower():
                doc.add_heading(sub, 2)
        else:
            doc.add_heading(_s(d.get("titulo")) or "Sección", 1)
        if lay == "contenido_bullets":
            parrafos(d.get("texto"))
            for p in d.get("puntos") or []:
                doc.add_paragraph(_s(p), style="List Bullet")
        elif lay == "dos_columnas":
            tabla([_s(d.get("col1_titulo")) or "Columna 1", _s(d.get("col2_titulo")) or "Columna 2"],
                  [[d.get("col1_texto"), d.get("col2_texto")]], (7.2, 7.2))
        elif lay == "dato_destacado":
            p = doc.add_paragraph()
            r = p.add_run(_s(d.get("cifra")))
            r.bold, r.font.size = True, Pt(30)
            r.font.color.rgb = azul(AZUL)
            parrafos(d.get("texto"))
        elif lay == "cita":
            p = doc.add_paragraph()
            r = p.add_run("“" + _s(d.get("cita") or d.get("texto")) + "”")
            r.italic, r.font.size = True, Pt(14)
            if _s(d.get("autor")):
                doc.add_paragraph("— " + _s(d.get("autor")))
        elif lay == "cronograma":
            for e in d.get("etapas") or []:
                if not isinstance(e, dict):
                    continue
                nombre = _s(e.get("nombre")) + (f" · {_s(e.get('periodo'))}" if _s(e.get("periodo")) else "")
                doc.add_heading(nombre, 3)
                for p in e.get("entregables") or []:
                    doc.add_paragraph(_s(p), style="List Bullet")
        elif lay == "tabla":
            tabla(["Formato", "Cantidad"],
                  [[f[0], f[1]] for f in d.get("filas") or [] if isinstance(f, (list, tuple)) and len(f) >= 2],
                  (11.6, 2.8), derecha=(1,))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
