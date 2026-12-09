"""
Diseño de las diapositivas 16:9 con las cinco estéticas de Ámbito (assets_esteticas/guias/).

Cada diapositiva se arma una sola vez como una lista de elementos (rectángulos, imágenes y textos ya
cortados en líneas) sobre un lienzo de 1920×1080, y esa misma lista se dibuja tres veces:
- vista previa (PIL), para editar en pantalla;
- .pptx editable (python-pptx), cajas de texto reales;
- .pdf 16:9 (ReportLab) con Lato y Source Serif 4 incrustadas.
Así lo que se ve en la app es lo que se descarga.

Reglas que se respetan acá (no las decide el modelo):
- Solo la paleta vigente: #022AAA, #0088CD (principal), #55B3D8, #7FCDE5, #BFE6EF, blanco.
- Margen 128 px, todo alineado a la izquierda (salvo el cierre, centrado).
- Una sola marca de Ámbito por diapositiva. En Enfoques, Ámbito solo en portada y cierre.
- Isologos de Conecta e Impulsa (PNG cuadrados sobre azul) en un contenedor redondeado.
"""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets_esteticas"
FUENTES_DIR = ASSETS / "fuentes"
LOGOS_DIR = ASSETS / "logos"

W, H, M = 1920, 1080, 128
AZUL_P, AZUL, CEL, CEL_C, HIELO, BLANCO = "#022AAA", "#0088CD", "#55B3D8", "#7FCDE5", "#BFE6EF", "#FFFFFF"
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

# ---------------------------------------------------------------- estéticas

TEMAS = {
    "comercial": {
        "nombre": "Ámbito / Comercial (Ámbito + IMPULSA)",
        "fondos": {"portada": "profundo", "contenido_bullets": "blanco", "dos_columnas": "blanco",
                   "dato_destacado": "profundo", "cita": "azul", "cierre": "profundo"},
        "titulo": "serif_semi", "portada_mayus": False, "interior": "ambito+impulsa", "firma": "impulsa",
        "gesto": "sube", "duotono": False, "etiqueta": True,
    },
    "ambito": {
        "nombre": "Ámbito Financiero General",
        "fondos": {"portada": "azul", "contenido_bullets": "blanco", "dos_columnas": "blanco",
                   "dato_destacado": "blanco", "cita": "hielo", "cierre": "profundo"},
        "titulo": "lato_black", "portada_mayus": True, "interior": "ambito", "firma": None,
        "gesto": None, "duotono": False, "etiqueta": False,
    },
    "conecta": {
        "nombre": "Ámbito Conecta",
        "fondos": {"portada": "azul", "contenido_bullets": "azul", "dos_columnas": "blanco",
                   "dato_destacado": "profundo", "cita": "profundo", "cierre": "azul"},
        "titulo": "serif_semi", "portada_mayus": False, "interior": "conecta", "firma": "conecta",
        "gesto": "lineas", "duotono": True, "etiqueta": False,
    },
    "impulsa": {
        "nombre": "Ámbito Impulsa",
        "fondos": {"portada": "profundo", "contenido_bullets": "profundo", "dos_columnas": "blanco",
                   "dato_destacado": "profundo", "cita": "azul", "cierre": "profundo"},
        "titulo": "serif_semi", "portada_mayus": False, "interior": "impulsa", "firma": "impulsa",
        "gesto": "sube", "duotono": False, "etiqueta": True,
    },
    "enfoques": {
        "nombre": "Enfoques",
        "fondos": {"portada": "sala", "contenido_bullets": "sala", "dos_columnas": "sala",
                   "dato_destacado": "sala", "cita": "blanco", "cierre": "sala"},
        "titulo": "lato_black", "portada_mayus": False, "interior": "enfoques", "firma": "enfoques",
        "gesto": None, "duotono": True, "etiqueta": False,
    },
}

FONDO_COLOR = {"azul": AZUL, "profundo": AZUL_P, "sala": AZUL_P, "blanco": BLANCO, "hielo": HIELO}


def colores(fondo: str) -> dict:
    if fondo == "azul":
        return dict(titulo=BLANCO, cuerpo=BLANCO, volanta=BLANCO, acento=BLANCO, filete=BLANCO,
                    linea=HIELO, oscuro=True)
    if fondo in ("profundo", "sala"):
        return dict(titulo=BLANCO, cuerpo=HIELO, volanta=CEL_C, acento=CEL_C, filete=CEL, linea=CEL, oscuro=True)
    if fondo == "hielo":
        return dict(titulo=AZUL_P, cuerpo=AZUL_P, volanta=AZUL_P, acento=AZUL_P, filete=AZUL, linea=AZUL,
                    oscuro=False)
    return dict(titulo=AZUL_P, cuerpo=AZUL_P, volanta=AZUL, acento=AZUL, filete=CEL, linea=HIELO, oscuro=False)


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

@lru_cache(maxsize=64)
def _logo(nombre: str):
    """Logo del kit recortado a su contenido (sin aire transparente alrededor)."""
    from PIL import Image

    im = Image.open(LOGOS_DIR / nombre).convert("RGBA")
    caja = im.getchannel("A").getbbox()
    return im.crop(caja) if caja else im


def _redondear(im, radio: float):
    from PIL import Image, ImageDraw

    im = im.convert("RGBA")
    f = 3  # se dibuja la máscara más grande y se achica: bordes suaves
    mascara = Image.new("L", (im.width * f, im.height * f), 0)
    ImageDraw.Draw(mascara).rounded_rectangle((0, 0, im.width * f - 1, im.height * f - 1), radius=radio * f, fill=255)
    mascara = mascara.resize(im.size, Image.LANCZOS)
    alfa = Image.composite(im.getchannel("A"), Image.new("L", im.size, 0), mascara)
    im.putalpha(alfa)
    return im


@lru_cache(maxsize=16)
def _isologo(nombre: str, lado: int):
    """Isologo de Conecta o Impulsa (cuadrado sobre azul) en un contenedor redondeado."""
    from PIL import Image

    im = _logo(nombre).resize((lado * 2, lado * 2), Image.LANCZOS)
    return _redondear(im, lado * 2 * 0.22).resize((lado, lado), Image.LANCZOS)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def foto(datos: bytes, w: int, h: int, duotono: bool = False, fundido: str | None = None, radio: float = 0):
    """Imagen de apoyo recortada al cuadro (cover); duotono azul profundo + blanco si la estética lo pide."""
    from PIL import Image, ImageOps

    im = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGB")
    escala = max(w / im.width, h / im.height)
    nuevo = (max(w, round(im.width * escala)), max(h, round(im.height * escala)))
    im = im.resize(nuevo, Image.LANCZOS)
    izq, arr = (im.width - w) // 2, int((im.height - h) * 0.35)
    im = im.crop((izq, arr, izq + w, arr + h))
    if duotono:
        im = ImageOps.colorize(ImageOps.autocontrast(im.convert("L"), cutoff=1), black=AZUL_P, white=BLANCO)
    im = im.convert("RGBA")
    if fundido:  # degradado desde el color del fondo, para que la foto entre sin corte
        capa = Image.new("RGBA", (w, h), _hex(fundido) + (0,))
        ancho_f = min(420, w // 2)
        grad = Image.linear_gradient("L").rotate(90, expand=True).resize((ancho_f, h))
        grad = grad.point(lambda v: 255 - v)
        capa.putalpha(Image.new("L", (w, h), 0))
        capa.paste(Image.new("RGBA", (ancho_f, h), _hex(fundido) + (255,)), (0, 0), grad)
        im = Image.alpha_composite(im, capa)
    if radio:
        im = _redondear(im, radio)
    return im


def logo_cliente(datos: bytes, w: int, h: int):
    """Logo del cliente dentro de una tarjeta blanca redondeada (contain, con aire)."""
    from PIL import Image, ImageOps

    tarjeta = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    lg = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGBA")
    caja = lg.getchannel("A").getbbox()
    if caja:
        lg = lg.crop(caja)
    pad = round(h * 0.18)
    lg.thumbnail((w - 2 * pad, h - 2 * pad), Image.LANCZOS)
    tarjeta.alpha_composite(lg, ((w - lg.width) // 2, (h - lg.height) // 2))
    return _redondear(tarjeta, 16)


@lru_cache(maxsize=8)
def _gesto(tipo: str, variante: str = ""):
    """Gestos de marca como imagen transparente de 1920×1080: la línea que sube (Impulsa), las dos líneas
    que se encuentran (Conecta) y la luz de la sala oscura (Enfoques)."""
    from PIL import Image, ImageDraw, ImageFilter

    if tipo == "sala":  # radial-gradient(90% 80% at 85% 0%, rgba(0,136,205,.45), transparent 65%)
        f = 4
        im = Image.new("RGBA", (W // f, H // f), (0, 0, 0, 0))
        px = im.load()
        cx, cy, rx, ry = 0.85 * W / f, 0, 0.9 * W / f, 0.8 * H / f
        for yy in range(H // f):
            for xx in range(W // f):
                d = (((xx - cx) / rx) ** 2 + ((yy - cy) / ry) ** 2) ** 0.5
                a = max(0.0, 1 - d / 0.65) * 0.45
                px[xx, yy] = (0, 136, 205, round(a * 255))
        return im.resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(6))
    f = 2
    im = Image.new("RGBA", (W * f, H * f), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if tipo == "sube":
        if variante == "portada":
            for gx in range(1056, W, 96):  # grilla de mercado, celeste suave
                d.line([(gx * f, 0), (gx * f, H * f)], fill=_hex(CEL) + (46,), width=f)
            for gy in range(0, H, 96):
                d.line([(1056 * f, gy * f), (W * f, gy * f)], fill=_hex(CEL) + (46,), width=f)
        pts = []
        for i in range(81):  # base que avanza y despega
            t = i / 80
            x = 1000 + 920 * t
            y = 880 - (560 * (max(0, t - 0.35) / 0.65) ** 2.2)
            pts.append((x * f, y * f))
        d.line(pts, fill=_hex(CEL_C) + (255,), width=6 * f, joint="curve")
    elif tipo == "lineas":
        if variante == "cierre":
            p = (W / 2, 880)
            d.line([(M * f, p[1] * f), (p[0] * f, p[1] * f)], fill=(255, 255, 255, 230), width=4 * f)
            d.line([((W - M) * f, p[1] * f), (p[0] * f, p[1] * f)], fill=(255, 255, 255, 230), width=4 * f)
        else:
            p = (1560, 540)
            d.line([(1150 * f, 0), (p[0] * f, p[1] * f)], fill=(255, 255, 255, 230), width=4 * f)
            d.line([(1150 * f, H * f), (p[0] * f, p[1] * f)], fill=(255, 255, 255, 230), width=4 * f)
        r = 16
        d.ellipse([((p[0] - r) * f, (p[1] - r) * f), ((p[0] + r) * f, (p[1] + r) * f)], fill=(255, 255, 255, 255))
    return im.resize((W, H), Image.LANCZOS)


@lru_cache(maxsize=4)
def _linea_cifra():
    """La línea que sube, corta, para subrayar una cifra."""
    from PIL import Image, ImageDraw

    f, w, h = 2, 520, 90
    im = Image.new("RGBA", (w * f, h * f), (0, 0, 0, 0))
    pts = [((8 + 504 * t) * f, (80 - 70 * (max(0, t - 0.4) / 0.6) ** 2) * f) for t in [i / 60 for i in range(61)]]
    ImageDraw.Draw(im).line(pts, fill=_hex(CEL_C) + (255,), width=6 * f, joint="curve")
    return im.resize((w, h), Image.LANCZOS)


# ---------------------------------------------------------------- marcas

def logo_ambito(x, y, w, oscuro: bool, centrado=False):
    im = _logo("ambito_financiero_blanco.png" if oscuro else "ambito_financiero_azul.png")
    h = round(w * im.height / im.width)
    return [imagen(x - w / 2 if centrado else x, y, w, h, im)], h


def firma(tipo: str, x, y, lado: int, fondo: str, centrado=False):
    """Firma de vertical: isologo redondeado + barra + palabra espaciada (Conecta / Impulsa),
    o la firma horizontal de Enfoques. Devuelve (elementos, ancho, alto)."""
    oscuro = colores(fondo)["oscuro"]
    if tipo == "enfoques":
        im = _logo("enfoques_firma_horizontal_sobre_oscuro.png" if oscuro else "enfoques_firma_horizontal_sobre_blanco.png")
        w = lado * 5
        h = round(w * im.height / im.width)
        x0 = x - w / 2 if centrado else x
        return [imagen(x0, y, w, h, im)], w, h
    nombre = "CONECTA" if tipo == "conecta" else "IMPULSA"
    iso = _isologo("conecta_isologo_fondo_azul.png" if tipo == "conecta" else "impulsa_isologo_fondo_azul.png", lado)
    if tipo == "impulsa":
        color = CEL_C if fondo in ("profundo", "sala") else (BLANCO if oscuro else AZUL_P)
    else:
        color = CEL_C if fondo in ("profundo", "sala") else (BLANCO if oscuro else AZUL_P)
    barra = (CEL_C if tipo == "impulsa" else BLANCO) if oscuro else AZUL_P
    tam = lado * 0.39
    sep = lado * 0.29
    w_txt = ancho(nombre, "lato_light", tam, 0.42)
    total = lado + sep + 2 + sep + w_txt
    x0 = x - total / 2 if centrado else x
    alto_barra = lado * 0.57
    els = [imagen(x0, y, lado, lado, iso),
           rect(x0 + lado + sep, y + (lado - alto_barra) / 2, 2, alto_barra, barra)]
    t = texto(x0 + lado + 2 * sep + 2, y + (lado - tam * 1.2) / 2, w_txt + 10, nombre, "lato_light", tam, color,
              lead=1.2, track=0.42)
    els.append(t)
    return els, total, lado


def etiqueta_marca(x, y):
    tam = 22
    w = ancho("CONTENIDO DE MARCA", "lato_bold", tam, 0.16) + 40
    return [rect(x, y, w, 44, HIELO, 4),
            texto(x + 20, y + (44 - tam * 1.2) / 2, w, "CONTENIDO DE MARCA", "lato_bold", tam, AZUL_P, lead=1.2,
                  track=0.16)], 44


# ---------------------------------------------------------------- diapositivas

def construir(d: dict, clave_tema: str, n: int, total: int, logo_cli: bytes | None = None,
              etiqueta: bool = False) -> tuple[list[dict], list[str]]:
    """Elementos de una diapositiva (lienzo 1920×1080) y avisos de legibilidad."""
    T = TEMAS[clave_tema]
    lay = d.get("layout", "contenido_bullets")
    fondo = T["fondos"].get(lay, "blanco")
    C = colores(fondo)
    avisos: list[str] = []
    els: list[dict] = [rect(0, 0, W, H, FONDO_COLOR[fondo])]
    if fondo == "sala":
        els.append(imagen(0, 0, W, H, _gesto("sala")))
    etiqueta = etiqueta and T["etiqueta"]
    tit_f = T["titulo"]
    con_foto = bool(d.get("imagen")) and lay != "cierre"

    # columna de texto (si hay imagen de apoyo, la imagen ocupa la derecha)
    panel_x = 1152
    x0, x1 = M, (panel_x - 96 if con_foto else W - M)
    ancho_txt = x1 - x0

    if con_foto:
        try:
            fund = FONDO_COLOR[fondo] if lay == "portada" else None
            els.append(imagen(panel_x, 0, W - panel_x, H,
                              foto(d["imagen"], W - panel_x, H, duotono=T["duotono"], fundido=fund)))
        except Exception:
            avisos.append("La imagen de apoyo no se pudo leer (probá con JPG o PNG).")
            con_foto = False

    if lay == "portada":
        return _portada(d, T, clave_tema, fondo, C, els, avisos, x0, ancho_txt, con_foto, logo_cli, etiqueta)
    if lay == "cierre":
        return _cierre(d, T, clave_tema, fondo, C, els, avisos, logo_cli)

    # ---- encabezado de interiores: una sola marca
    y_marca = 80
    if T["interior"] in ("ambito", "ambito+impulsa"):
        e, _ = logo_ambito(M, y_marca, 170, C["oscuro"])
        els += e
    elif T["interior"] in ("conecta", "impulsa"):
        e, _, _ = firma(T["interior"], M, y_marca, 64, fondo)
        els += e
    elif T["interior"] == "enfoques":
        e, _, _ = firma("enfoques", M, y_marca + 6, 60, fondo)
        els += e
    if T["interior"] == "ambito+impulsa":  # firma conjunta: Impulsa al pie
        e, _, _ = firma("impulsa", M, H - 72 - 56, 56, fondo)
        els += e
    if not con_foto:
        num = texto(W - M - 80, H - 72 - 28, 80, f"{n:02d}", "lato_bold", 22, C["acento"], lead=1.2, align="right")
        els.append(num)

    y = 228
    if etiqueta:
        e, h = etiqueta_marca(x0, y)
        els += e
        y += h + 28
    vol = (d.get("volanta") or "").upper()
    if lay == "cita" and not vol:
        vol = (d.get("titulo") or "").upper()
    if vol:
        t = texto(x0, y, ancho_txt, vol, "lato_bold", 24, C["volanta"], lead=1.3, track=0.2, max_h=64,
                  avisos=avisos, campo="volanta")
        els.append(t)
        y += t["h"] + 24
    fondo_inferior = H - (200 if T["interior"] == "ambito+impulsa" else 128)

    if lay == "cita":
        return _cita(d, T, C, els, avisos, x0, y, ancho_txt, fondo_inferior)

    titulo_tam = 48 if lay == "dato_destacado" else 64
    t = texto(x0, y, ancho_txt, d.get("titulo"), tit_f, titulo_tam, C["titulo"], lead=1.08,
              max_h=titulo_tam * 1.08 * 3, min_tam=40, avisos=avisos, campo="título")
    if t:
        els.append(t)
        y += t["h"] + 36
    els.append(rect(x0, y, 56, 3, C["filete"]))
    y += 3 + 44

    if lay == "contenido_bullets":
        _puntos(d, C, els, avisos, x0, y, ancho_txt, fondo_inferior)
    elif lay == "dos_columnas":
        _columnas(d, T, C, els, avisos, x0, y, ancho_txt, fondo_inferior)
    elif lay == "dato_destacado":
        _dato(d, T, C, els, avisos, x0, y, ancho_txt, fondo_inferior)
    return els, avisos


def _puntos(d, C, els, avisos, x0, y, w, y_max):
    intro = (d.get("texto") or "").strip()
    puntos = [p for p in (d.get("puntos") or []) if p.strip()]
    disponible = y_max - y
    for tam in (32, 30, 28, 26, 24, 22):
        lead, sep = 1.4, tam * 0.75
        h_intro = len(cortar(intro, "lato", tam + 2, w)) * (tam + 2) * 1.45 + sep if intro else 0
        h_p = sum(len(cortar(p, "lato", tam, w - 44)) * tam * lead + sep for p in puntos)
        if h_intro + h_p <= disponible:
            break
    else:
        avisos.append("Hay demasiados puntos para una sola diapositiva: conviene dividirla en dos.")
    if intro:
        t = texto(x0, y, w, intro, "lato", tam + 2, C["cuerpo"], lead=1.45)
        els.append(t)
        y += t["h"] + sep
    for p in puntos:
        t = texto(x0 + 44, y, w - 44, p, "lato", tam, C["cuerpo"], lead=lead)
        els.append(rect(x0, y + tam * lead / 2 - 6, 12, 12, C["acento"]))
        els.append(t)
        y += t["h"] + sep


def _columnas(d, T, C, els, avisos, x0, y, w, y_max):
    gap = 72
    cw = (w - gap) / 2
    tf, tt = (T["titulo"], 40) if T["titulo"] == "serif_semi" else ("lato_black", 36)
    for i, (tit, txt) in enumerate(((d.get("col1_titulo"), d.get("col1_texto")),
                                    (d.get("col2_titulo"), d.get("col2_texto")))):
        cx = x0 + i * (cw + gap)
        els.append(rect(cx, y, cw, 1 if C["oscuro"] else 2, C["linea"]))
        yy = y + 28
        t = texto(cx, yy, cw, tit, tf, tt, C["titulo"], lead=1.12, max_h=tt * 1.12 * 2, min_tam=28, avisos=avisos,
                  campo=f"columna {i + 1}")
        if t:
            els.append(t)
            yy += t["h"] + 20
        t = texto(cx, yy, cw, txt, "lato", 28, C["cuerpo"], lead=1.45, max_h=y_max - yy, min_tam=20,
                  avisos=avisos, campo=f"columna {i + 1}")
        if t:
            els.append(t)


def _dato(d, T, C, els, avisos, x0, y, w, y_max):
    cifra = (d.get("cifra") or "").strip()
    if cifra:
        tam = 240
        while ancho(cifra, "lato_black", tam, -0.02) > w and tam > 110:
            tam *= 0.94
        t = texto(x0 - tam * 0.04, y - tam * 0.12, w + tam, cifra, "lato_black", tam, C["acento"], lead=1.0,
                  track=-0.02)
        els.append(t)
        y += tam * 0.95
        if T["gesto"] == "sube" and C["oscuro"]:
            els.append(imagen(x0, y, 520, 90, _linea_cifra()))
            y += 90 + 24
        else:
            y += 32
    t = texto(x0, y, min(w, 1180), d.get("texto"), "lato", 36, C["cuerpo"], lead=1.35, max_h=y_max - y,
              min_tam=24, avisos=avisos, campo="texto")
    if t:
        els.append(t)


def _cita(d, T, C, els, avisos, x0, y, w, y_max):
    comilla_color = C["acento"] if C["oscuro"] else AZUL
    els.append(texto(x0 - 6, y - 30, 200, "“", "serif_semi", 200, comilla_color, lead=1.0))
    y += 130
    autor = (d.get("autor") or "").strip()
    h_autor = 90 if autor else 0
    t = texto(x0, y, min(w, 1500), d.get("cita") or d.get("texto"), "serif_semi", 64, C["titulo"], lead=1.15,
              max_h=y_max - y - h_autor, min_tam=36, avisos=avisos, campo="cita")
    if t:
        els.append(t)
        y += t["h"] + 40
    if autor:
        els.append(rect(x0, y, 56, 3, C["filete"]))
        els.append(texto(x0, y + 22, w, autor.upper(), "lato_bold", 24, C["volanta"], lead=1.35, track=0.16,
                         max_h=70, avisos=avisos, campo="autor"))
    return els, avisos


def _tarjeta_cliente(logo_cli, x, y, C, etiqueta_txt="PROPUESTA PARA"):
    w, h = 360, 170
    els = [texto(x, y, w, etiqueta_txt, "lato_bold", 20, C["volanta"], lead=1.2, track=0.16),
           imagen(x, y + 40, w, h, logo_cliente(logo_cli, w, h))]
    return els


def _portada(d, T, clave, fondo, C, els, avisos, x0, w, con_foto, logo_cli, etiqueta):
    if not con_foto:
        if T["gesto"] == "sube":
            els.append(imagen(0, 0, W, H, _gesto("sube", "portada")))
        elif T["gesto"] == "lineas":
            els.append(imagen(0, 0, W, H, _gesto("lineas")))
    # marca madre arriba a la izquierda (en todas: es la apertura)
    e, h_logo = logo_ambito(M, 112, 300 if clave == "ambito" else 260, True)
    els += e
    if logo_cli:
        try:
            els += _tarjeta_cliente(logo_cli, W - M - 360, 100, C)
        except Exception:
            avisos.append("El logo del cliente no se pudo leer (probá con PNG o JPG).")
    ancho_t = min(w, 1240 if not con_foto else w)
    if T["gesto"] and not con_foto:
        ancho_t = min(ancho_t, 1000 if T["gesto"] == "lineas" else 900)
    sub = T["firma"]
    y_abajo = H - M - (112 if sub in ("conecta", "impulsa") else 60 if sub == "enfoques" else 0)
    arriba, abajo = 112 + h_logo + 72, y_abajo - 56  # entre la marca de arriba y la firma de abajo
    antes, despues = [], []
    if etiqueta:
        e, _ = etiqueta_marca(x0, 0)
        antes.append((e, 44 + 28))
    vol = (d.get("volanta") or "").upper()
    if vol:
        t = texto(x0, 0, ancho_t, vol, "lato_bold", 24, C["volanta"], lead=1.3, track=0.2, max_h=64, avisos=avisos,
                  campo="volanta")
        antes.append(([t], t["h"] + 32))
    t = texto(x0, 0, min(ancho_t, 1100), d.get("texto"), "lato", 34, C["cuerpo"], lead=1.32, max_h=34 * 1.32 * 3,
              min_tam=26, avisos=avisos, campo="bajada")
    if t:
        despues.append(([t], t["h"]))
    # el título usa el lugar que queda (hasta 4 renglones) y se achica si hace falta
    libre = abajo - arriba - sum(h for _, h in antes + despues) - 40
    tit = d.get("titulo") or ""
    if T["portada_mayus"]:
        t = texto(x0, 0, ancho_t, tit.upper(), "lato_black", 96, C["titulo"], lead=0.98,
                  max_h=min(96 * 0.98 * 4, libre), min_tam=52, avisos=avisos, campo="título")
    else:
        t = texto(x0, 0, ancho_t, tit, T["titulo"], 96, C["titulo"], lead=1.04, max_h=min(96 * 1.04 * 4, libre),
                  min_tam=52, avisos=avisos, campo="título")
    bloque = antes + ([([t], t["h"] + 40)] if t else []) + despues
    alto = sum(h for _, h in bloque)
    y = max(arriba, min((arriba + abajo) / 2 - alto / 2, abajo - alto))
    for grupo, h in bloque:
        for el in grupo:
            el["y"] += y
        els += grupo
        y += h
    if y > abajo + 8:
        avisos.append("La portada tiene mucho texto: acortá el título o la bajada.")
    if sub in ("conecta", "impulsa"):
        e, _, _ = firma(sub, M, H - M - 112, 112, fondo)
        els += e
    elif sub == "enfoques":
        e, wf, hf = firma("enfoques", M, H - M - 100, 72, fondo)
        els += e
        els.append(texto(M, H - M - 100 + hf + 14, 800, "Un encuentro de Ámbito Conecta", "serif_it", 28,
                         C["cuerpo"], lead=1.2))
    return els, avisos


def _cierre(d, T, clave, fondo, C, els, avisos, logo_cli):
    if T["gesto"] == "sube":
        els.append(imagen(0, 0, W, H, _gesto("sube")))
    elif T["gesto"] == "lineas":
        els.append(imagen(0, 0, W, H, _gesto("lineas", "cierre")))
    cx = W / 2
    y = 200
    if clave == "enfoques":
        lente = _logo("enfoques_lente_sobre_oscuro.png")
        els.append(imagen(cx - 70, y, 140, 140, lente))
        y += 140 + 28
        els.append(texto(cx - 600, y, 1200, "ENFOQUES", "lato_light", 56, BLANCO, lead=1.2, track=0.42,
                         align="center"))
        y += 56 * 1.2 + 10
        els.append(texto(cx - 600, y, 1200, "Un encuentro de Ámbito Conecta", "serif_it", 30, C["cuerpo"],
                         lead=1.2, align="center"))
        y += 30 * 1.2 + 70
    else:
        e, h_logo = logo_ambito(cx, y, 560 if clave == "ambito" else 420, True, centrado=True)
        els += e
        y += h_logo + 80
    tit = d.get("titulo") or ""
    if T["portada_mayus"]:
        t = texto(M, y, W - 2 * M, tit.upper(), "lato_black", 96, C["titulo"], lead=0.98, align="center",
                  max_h=96 * 0.98 * 2, min_tam=56, avisos=avisos, campo="título")
    else:
        t = texto(M, y, W - 2 * M, tit, T["titulo"], 88, C["titulo"], lead=1.06, align="center",
                  max_h=88 * 1.06 * 2, min_tam=52, avisos=avisos, campo="título")
    if t:
        els.append(t)
        y += t["h"] + 32
    t = texto(M + 160, y, W - 2 * M - 320, d.get("texto"), "lato", 32, C["cuerpo"], lead=1.4, align="center",
              max_h=32 * 1.4 * 3, min_tam=24, avisos=avisos, campo="texto")
    if t:
        els.append(t)
        y += t["h"] + 24
    if clave == "ambito":
        els.append(texto(M, H - M - 40, W - 2 * M, "El valor de la información", "lato", 30, CEL_C, lead=1.2,
                         align="center"))
    sub = T["firma"]
    if sub in ("conecta", "impulsa"):
        y_f = H - M - 96 if T["gesto"] != "lineas" else 900 + 48
        y_f = min(y_f, H - 72 - 96)
        e, _, _ = firma(sub, cx, y_f, 96, fondo, centrado=True)
        els += e
    elif sub == "enfoques":
        e, h = logo_ambito(cx, H - M - 70, 200, True, centrado=True)
        els += e
    if logo_cli:
        try:
            els += _tarjeta_cliente(logo_cli, W - M - 360, H - 72 - 210, C, "PARA")
        except Exception:
            pass
    if y > H - 200:
        avisos.append("El cierre tiene mucho texto: acortalo.")
    return els, avisos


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


def a_pdf(paginas: list[list[dict]], titulo: str = "Propuesta") -> bytes:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    _registrar_pdf()
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(W / 2, H / 2))
    c.setTitle(titulo)
    c.setAuthor("Ámbito")
    for els in paginas:
        c.scale(0.5, 0.5)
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
        c.showPage()
    c.save()
    return buf.getvalue()


# ---------------------------------------------------------------- dibujo: PowerPoint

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
            x, y, w, h = (Emu(round(v * EMU)) for v in (e["x"], e["y"], e["w"], max(e["h"], 1)))
            if e["t"] == "rect":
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
