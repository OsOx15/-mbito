"""
Extrae los gráficos de Jueves de CEOs (logos de la sección, comillas, flecha y trama de líneas)
de las piezas publicadas de Honda, como PNG con transparencia y recoloreables.

Es provisorio: cuando lleguen los SVG/PNG originales de diseño, se reemplazan los archivos de
`contenidos/assets/graficos/` con los mismos nombres y nada más cambia.

Uso (una sola vez, en local):
    venv\\Scripts\\python contenidos\\extraer_assets.py CARPETA_PIEZAS CARPETA_KIT_LOGOS
CARPETA_PIEZAS: HONDA-01.jpg, HONDA-03.jpg, historia-honda.jpg, youtube.jpeg
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

DESTINO = Path(__file__).resolve().parent / "assets" / "graficos"

GRIS_F4 = (244, 244, 244)
BLANCO = (255, 255, 255)
CELESTE = (191, 229, 238)
LINEA_TRAMA = (127, 205, 229)  # #7FCDE5 de la paleta


def _arr(img: Image.Image, caja) -> np.ndarray:
    return np.asarray(img.convert("RGB").crop(caja)).astype(float)


def alfa_contra_fondo(px: np.ndarray, fondo, tinta) -> np.ndarray:
    """Cobertura de la tinta sobre el fondo (proyección del color sobre el segmento fondo-tinta)."""
    f, t = np.array(fondo, float), np.array(tinta, float)
    eje = f - t
    a = ((f - px) @ eje) / (eje @ eje)
    return np.clip(a, 0, 1)


def png_tinta(alfa: np.ndarray, color=(0, 0, 0)) -> Image.Image:
    h, w = alfa.shape
    out = np.zeros((h, w, 4), np.uint8)
    out[..., :3] = color
    out[..., 3] = np.round(alfa * 255).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def recortar(im: Image.Image) -> Image.Image:
    return im.crop(im.getbbox())


def grafico_gris(img, caja, fondo, umbral=0.06) -> Image.Image:
    """Elementos grises/negros (logo de sección, comillas, flecha): descarta las líneas celestes."""
    px = _arr(img, caja)
    tinta = px.reshape(-1, 3)[np.argmin(px.sum(2))]
    a = alfa_contra_fondo(px, fondo, tinta)
    azulado = (px[..., 2] - px[..., 0]) > 18
    a[azulado & (a < 0.6)] = 0
    a[a < umbral] = 0
    return recortar(png_tinta(a, (0, 0, 0)))


def trama(img, caja, fondo) -> Image.Image:
    """Solo las líneas celestes; lo gris (logos, foto) queda transparente."""
    px = _arr(img, caja)
    a = alfa_contra_fondo(px, fondo, LINEA_TRAMA)
    azulado = (px[..., 2] - px[..., 0]) > 10
    a[~azulado] = 0
    a[a < 0.05] = 0
    return png_tinta(a, LINEA_TRAMA)


def recolorear(ruta: Path, color) -> Image.Image:
    im = Image.open(ruta).convert("RGBA")
    a = np.asarray(im)[..., 3]
    return png_tinta(a / 255.0, color)


def main(piezas: Path, kit_logos: Path) -> None:
    DESTINO.mkdir(parents=True, exist_ok=True)
    p01 = Image.open(piezas / "HONDA-01.jpg")
    p03 = Image.open(piezas / "HONDA-03.jpg")
    his = Image.open(piezas / "historia-honda.jpg")
    yt = Image.open(piezas / "youtube.jpeg")

    salidas = {
        "seccion_apilado.png": grafico_gris(yt, (100, 78, 352, 205), BLANCO),
        "seccion_linea.png": grafico_gris(p03, (40, 1238, 300, 1305), CELESTE),
        "comilla_abre.png": grafico_gris(p03, (48, 98, 152, 188), CELESTE),
        "comilla_cierra.png": grafico_gris(p03, (918, 98, 1024, 188), CELESTE),
        "flecha.png": grafico_gris(p01, (936, 1110, 1008, 1186), GRIS_F4),
        "trama_4x5_arriba.png": trama(p01, (0, 0, 1080, 170), GRIS_F4),
        "trama_4x5_abajo.png": trama(p01, (0, 1190, 1080, 1350), GRIS_F4),
        "trama_9x16_arriba.png": trama(his, (0, 0, 1080, 230), BLANCO),
        "trama_9x16_abajo.png": trama(his, (0, 1520, 1080, 1920), BLANCO),
        "trama_16x9_arriba.png": trama(yt, (0, 0, 1920, 215), BLANCO),
        "trama_16x9_abajo.png": trama(yt, (0, 955, 1920, 1080), BLANCO),
        "logo_ambito_negro.png": recolorear(kit_logos / "logo_completo_azul.png", (0, 0, 0)),
        "icono_50_negro.png": recolorear(kit_logos / "icono_50_azul.png", (0, 0, 0)),
    }
    for nombre, im in salidas.items():
        im.save(DESTINO / nombre, optimize=True)
        print(f"{nombre:26s} {im.size}")
    # Sin fotos fijas: el cierre (y todas las placas) llevan la foto que se sube en cada entrega.


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
