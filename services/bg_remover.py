"""
Quitar el fondo de un retrato (Contenidos · Jueves de CEOs): devuelve un PNG RGBA con la persona sola.

    png = quitar_fondo(bytes_de_la_imagen)

Usa el modelo liviano u2netp (el mismo de rembg, 4,6 MB) directo con onnxruntime: rembg arrastra numba, scipy y
scikit-image y solo importarlo ocupa ~465 MB, más que la memoria de Render. Así son ~80 MB y ~0,6 s por foto.

El modelo se descarga una sola vez (en el build de Render: `python -m services.bg_remover --descargar`; si no, en el
primer uso) y la sesión queda cargada en memoria. Liviano al importar: numpy, onnxruntime y PIL se cargan al usarlo.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import threading
from pathlib import Path

log = logging.getLogger("ambito.fondo")

MODELO_URL = "https://github.com/danielgatis/rembg/releases/download/v0.0.0/u2netp.onnx"
MODELO_SHA256 = "309c8469258dda742793dce0ebea8e6dd393174f89934733ecc8b14c76f4ddd8"
LADO = 320  # entrada del modelo
LADO_MAXIMO = 1600  # la foto que vuelve (igual que prepararFoto en jueves.html)
MEDIA = (0.485, 0.456, 0.406)
DESVIO = (0.229, 0.224, 0.225)

_sesion = None
_candado = threading.Lock()


class FondoNoDisponible(Exception):
    """No se pudo quitar el fondo (modelo no disponible o imagen ilegible)."""


def _ruta_modelo() -> Path:
    """Dónde está (o va a quedar) el modelo: U2NET_HOME, modelos/ del proyecto, ~/.u2net o el caché de rembg."""
    candidatas = []
    if os.getenv("U2NET_HOME"):
        candidatas.append(Path(os.environ["U2NET_HOME"]) / "u2netp.onnx")
    # en Render solo la carpeta del proyecto pasa del build a la ejecución: el modelo queda en modelos/ (no va a git)
    candidatas += [Path(__file__).resolve().parent.parent / "modelos" / "u2netp.onnx",
                   Path.home() / ".u2net" / "u2netp.onnx", Path.home() / ".rembg" / "models" / "u2netp" / "u2netp.onnx"]
    for ruta in candidatas:
        if ruta.is_file():
            return ruta
    return candidatas[0]


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def descargar_modelo() -> Path:
    """Baja u2netp.onnx si falta y verifica su huella (si no coincide, lo borra y falla)."""
    ruta = _ruta_modelo()
    if ruta.is_file() and _sha256(ruta) == MODELO_SHA256:
        return ruta
    import requests

    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_suffix(".descargando")
    log.info("descargando el modelo u2netp en %s", ruta)
    with requests.get(MODELO_URL, stream=True, timeout=(10, 120)) as r:
        r.raise_for_status()
        with temporal.open("wb") as f:
            for bloque in r.iter_content(1 << 20):
                f.write(bloque)
    if _sha256(temporal) != MODELO_SHA256:
        temporal.unlink(missing_ok=True)
        raise FondoNoDisponible("el modelo descargado no coincide con la huella esperada")
    temporal.replace(ruta)
    return ruta


def _cargar():
    """La sesión de onnxruntime, una sola vez por proceso (1 hilo: poca RAM y CPU en Render)."""
    global _sesion
    if _sesion is None:
        with _candado:
            if _sesion is None:
                import onnxruntime as ort

                ruta = descargar_modelo()
                opciones = ort.SessionOptions()
                opciones.intra_op_num_threads = 1
                opciones.inter_op_num_threads = 1
                opciones.enable_cpu_mem_arena = False
                _sesion = ort.InferenceSession(str(ruta), opciones, providers=["CPUExecutionProvider"])
    return _sesion


# Refinado del borde (lo que hace el «alpha matting» de rembg, sin pymatting ni scipy, que no entran en 512 MB):
# 1) umbrales: lo que el modelo da como casi fondo (< 10/255) pasa a 0 y lo casi figura (> 240/255) a opaco;
# 2) se come 1 px del contorno (erosión) para sacar el halo del fondo y se suaviza apenas;
# 3) descontaminación: en los píxeles semitransparentes del borde el color se reemplaza por el de la figura
#    vecina, así no queda el «aura» del color del fondo original.
UMBRAL_FONDO, UMBRAL_FIGURA = 10, 240
EROSION = 3  # tamaño del filtro de mínimo (3 = 1 px)


def refinar_bordes(im, alfa):
    """im RGB + alfa L (mismo tamaño) → imagen RGBA con el borde limpio."""
    import numpy as np
    from PIL import Image, ImageFilter

    a = np.asarray(alfa, dtype=np.float32)
    a = np.clip((a - UMBRAL_FONDO) / (UMBRAL_FIGURA - UMBRAL_FONDO), 0.0, 1.0)
    a_img = Image.fromarray((a * 255).astype("uint8"))
    a_img = a_img.filter(ImageFilter.MinFilter(EROSION)).filter(ImageFilter.GaussianBlur(0.7))
    a = np.asarray(a_img, dtype=np.float32) / 255.0
    a[a < 0.02] = 0.0

    rgb = np.asarray(im, dtype=np.float32)
    firme = (a > 0.95).astype(np.float32)
    radio = max(3, round(max(im.size) / 300))
    pre = Image.fromarray((rgb * firme[..., None]).astype("uint8")).filter(ImageFilter.BoxBlur(radio))
    peso = Image.fromarray((firme * 255).astype("uint8")).filter(ImageFilter.BoxBlur(radio))
    pre = np.asarray(pre, dtype=np.float32)
    peso = np.asarray(peso, dtype=np.float32)[..., None] / 255.0
    color_figura = np.where(peso > 0.01, pre / np.maximum(peso, 0.01), rgb)
    borde = ((a > 0) & (a < 0.95))[..., None]
    rgb = np.where(borde, color_figura, rgb)

    salida = Image.fromarray(np.clip(rgb, 0, 255).astype("uint8"), "RGB").convert("RGBA")
    salida.putalpha(Image.fromarray((a * 255).astype("uint8")))
    return salida


def quitar_fondo(datos: bytes) -> bytes:
    """Bytes de una imagen (JPEG, PNG, WebP…) → PNG RGBA con el fondo transparente."""
    import numpy as np
    from PIL import Image, ImageOps

    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(datos))).convert("RGB")
    except Exception as error:
        raise FondoNoDisponible("imagen ilegible") from error
    if max(im.size) > LADO_MAXIMO:
        im.thumbnail((LADO_MAXIMO, LADO_MAXIMO), Image.LANCZOS)
    try:
        sesion = _cargar()
    except FondoNoDisponible:
        raise
    except Exception as error:
        log.warning("modelo de recorte no disponible: %s", type(error).__name__)
        raise FondoNoDisponible("modelo no disponible") from error

    x = np.asarray(im.resize((LADO, LADO), Image.LANCZOS), dtype=np.float32) / 255.0
    x = (x - np.array(MEDIA, dtype=np.float32)) / np.array(DESVIO, dtype=np.float32)
    x = x.transpose(2, 0, 1)[None].astype(np.float32)
    with _candado:  # una inferencia por vez: la sesión es de un hilo
        mascara = sesion.run(None, {sesion.get_inputs()[0].name: x})[0][0, 0]
    mascara = (mascara - mascara.min()) / (mascara.max() - mascara.min() + 1e-8)
    alfa = Image.fromarray((mascara * 255).astype("uint8")).resize(im.size, Image.LANCZOS)
    salida = refinar_bordes(im, alfa)
    buffer = io.BytesIO()
    salida.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


if __name__ == "__main__":
    import sys

    if "--descargar" in sys.argv:
        print(f"Modelo listo: {descargar_modelo()}")
