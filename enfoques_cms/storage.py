"""Storage externo de medios para Enfoques: nunca se guardan binarios en Neon ni en el disco de Render (se borra en
cada deploy). Se configura con variables de entorno en Render:

Cloudflare R2 o cualquier S3 (recomendado):
    ENFOQUES_STORAGE=r2            (o s3)
    S3_ENDPOINT=https://<cuenta>.r2.cloudflarestorage.com   (en AWS: https://s3.<region>.amazonaws.com)
    S3_BUCKET=enfoques
    S3_ACCESS_KEY_ID=...  S3_SECRET_ACCESS_KEY=...
    S3_REGION=auto                 (R2) o la región de AWS
    S3_PUBLIC_URL=https://media.enfoques.ambito.com   (dominio público del bucket)
Cloudinary:
    ENFOQUES_STORAGE=cloudinary
    CLOUDINARY_URL=cloudinary://<api_key>:<api_secret>@<cloud_name>

Las fotos se optimizan antes de subir: lado mayor de 2000 px, WebP (calidad 82) y, al lado, la misma foto en JPEG
(para WhatsApp y redes, que no siempre leen WebP). El sitio público usa <picture> con las dos.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import os
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import quote, urlparse

import requests

MAX_IMAGEN = 15 * 1024 * 1024
MAX_VIDEO = 80 * 1024 * 1024  # el servidor tiene 512 MB: un video más grande conviene subirlo directo al bucket
LADO_MAX = 2000
TIPOS_VIDEO = {".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm"}


class ErrorStorage(Exception):
    pass


def proveedor() -> str | None:
    p = os.getenv("ENFOQUES_STORAGE", "").strip().lower()
    if p in ("r2", "s3") and all(os.getenv(k) for k in ("S3_ENDPOINT", "S3_BUCKET", "S3_ACCESS_KEY_ID",
                                                        "S3_SECRET_ACCESS_KEY", "S3_PUBLIC_URL")):
        return p
    if p == "cloudinary" and os.getenv("CLOUDINARY_URL", "").startswith("cloudinary://"):
        return p
    return None


def descripcion() -> str:
    p = proveedor()
    if p == "cloudinary":
        return "Cloudinary"
    if p:
        return ("Cloudflare R2" if p == "r2" else "S3") + f" · {os.getenv('S3_BUCKET')}"
    return ""


# ---------------------------------------------------------------- optimización
def optimizar_imagen(datos: bytes) -> tuple[bytes, bytes, int, int]:
    """(webp, jpg, ancho, alto). Respeta la orientación del celular y saca los metadatos (GPS incluido)."""
    from PIL import Image, ImageOps

    if len(datos) > MAX_IMAGEN:
        raise ErrorStorage("La foto pesa más de 15 MB: exportala más chica.")
    try:
        im = Image.open(io.BytesIO(datos))
        im = ImageOps.exif_transpose(im)
    except Exception as e:
        raise ErrorStorage(f"No pude leer la imagen ({type(e).__name__}).") from e
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    im.thumbnail((LADO_MAX, LADO_MAX), Image.LANCZOS)
    w, h = im.size
    webp = io.BytesIO()
    im.save(webp, "WEBP", quality=82, method=5)
    plano = im
    if im.mode == "RGBA":
        plano = Image.new("RGB", im.size, (255, 255, 255))
        plano.paste(im, mask=im.split()[-1])
    jpg = io.BytesIO()
    plano.save(jpg, "JPEG", quality=84, optimize=True, progressive=True)
    return webp.getvalue(), jpg.getvalue(), w, h


def _clave(nombre: str, ext: str, carpeta: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(nombre)[0].lower()).strip("-")[:40] or "archivo"
    hoy = datetime.now(timezone.utc)
    return f"enfoques/{carpeta}/{hoy:%Y/%m}/{base}-{uuid.uuid4().hex[:8]}{ext}"


def subir_imagen(datos: bytes, nombre: str) -> dict:
    """{"url": WebP, "jpg": JPEG, "ancho", "alto"}. La URL JPEG es la misma con .jpg."""
    p = proveedor()
    if not p:
        raise ErrorStorage("No hay storage configurado: pegá la URL de la foto o configurá R2 / Cloudinary en Render.")
    webp, jpg, w, h = optimizar_imagen(datos)
    clave = _clave(nombre, "", "img")
    if p == "cloudinary":
        url = _cloudinary(webp, clave, "image")
        return {"url": url, "jpg": url_jpg(url), "ancho": w, "alto": h}
    url = _s3_put(webp, clave + ".webp", "image/webp")
    _s3_put(jpg, clave + ".jpg", "image/jpeg")
    return {"url": url, "jpg": url_jpg(url), "ancho": w, "alto": h}


def subir_video(datos: bytes, nombre: str) -> str:
    p = proveedor()
    if not p:
        raise ErrorStorage("No hay storage configurado: pegá la URL del video o configurá R2 / Cloudinary en Render.")
    ext = os.path.splitext(nombre)[1].lower()
    if ext not in TIPOS_VIDEO:
        raise ErrorStorage("El video tiene que ser .mp4, .mov o .webm.")
    if len(datos) > MAX_VIDEO:
        raise ErrorStorage("El video pesa más de 80 MB: comprimilo (H.264, 1080 × 1920) antes de subirlo.")
    clave = _clave(nombre, ext, "video")
    if p == "cloudinary":
        return _cloudinary(datos, clave, "video")
    return _s3_put(datos, clave, TIPOS_VIDEO[ext])


def url_jpg(url: str) -> str:
    """La versión JPEG de una foto subida (misma ruta, .jpg). Para URLs ajenas devuelve la misma."""
    return re.sub(r"\.webp(\?.*)?$", r".jpg\1", url or "")


# ---------------------------------------------------------------- S3 / R2 (firma SigV4 sin dependencias extra)
def _firmar(clave: bytes, texto: str) -> bytes:
    return hmac.new(clave, texto.encode(), hashlib.sha256).digest()


def _s3_put(datos: bytes, clave: str, tipo: str) -> str:
    endpoint = os.environ["S3_ENDPOINT"].rstrip("/")
    bucket = os.environ["S3_BUCKET"]
    region = os.getenv("S3_REGION", "auto") or "auto"
    ak, sk = os.environ["S3_ACCESS_KEY_ID"], os.environ["S3_SECRET_ACCESS_KEY"]
    host = urlparse(endpoint).netloc
    ruta = "/" + quote(f"{bucket}/{clave}")
    t = datetime.now(timezone.utc)
    amz, dia = t.strftime("%Y%m%dT%H%M%SZ"), t.strftime("%Y%m%d")
    h_datos = hashlib.sha256(datos).hexdigest()
    cab = {"host": host, "x-amz-content-sha256": h_datos, "x-amz-date": amz, "content-type": tipo,
           "cache-control": "public, max-age=31536000, immutable"}
    firmadas = ";".join(sorted(cab))
    canon = "\n".join(["PUT", ruta, "", "".join(f"{k}:{cab[k]}\n" for k in sorted(cab)), firmadas, h_datos])
    alcance = f"{dia}/{region}/s3/aws4_request"
    a_firmar = "\n".join(["AWS4-HMAC-SHA256", amz, alcance, hashlib.sha256(canon.encode()).hexdigest()])
    k = _firmar(_firmar(_firmar(_firmar(("AWS4" + sk).encode(), dia), region), "s3"), "aws4_request")
    firma = hmac.new(k, a_firmar.encode(), hashlib.sha256).hexdigest()
    cab["Authorization"] = f"AWS4-HMAC-SHA256 Credential={ak}/{alcance}, SignedHeaders={firmadas}, Signature={firma}"
    try:
        r = requests.put(endpoint + ruta, data=datos, headers=cab, timeout=120)
    except requests.RequestException as e:
        raise ErrorStorage(f"No pude subir el archivo al storage ({type(e).__name__}).") from e
    if r.status_code >= 300:
        raise ErrorStorage(f"El storage rechazó el archivo (HTTP {r.status_code}). Revisá las claves y el bucket.")
    return os.environ["S3_PUBLIC_URL"].rstrip("/") + "/" + quote(clave)


# ---------------------------------------------------------------- Cloudinary (subida firmada por REST)
def _cloudinary(datos: bytes, clave: str, recurso: str) -> str:
    u = urlparse(os.environ["CLOUDINARY_URL"])
    nube, api_key, secreto = u.hostname, u.username, u.password
    params = {"public_id": clave, "timestamp": str(int(time.time()))}
    firma = hashlib.sha1(("&".join(f"{k}={v}" for k, v in sorted(params.items())) + secreto).encode()).hexdigest()
    try:
        r = requests.post(f"https://api.cloudinary.com/v1_1/{nube}/{recurso}/upload",
                          data={**params, "api_key": api_key, "signature": firma},
                          files={"file": ("archivo", datos)}, timeout=180)
    except requests.RequestException as e:
        raise ErrorStorage(f"No pude subir el archivo a Cloudinary ({type(e).__name__}).") from e
    if r.status_code >= 300:
        raise ErrorStorage(f"Cloudinary rechazó el archivo (HTTP {r.status_code}).")
    return r.json()["secure_url"]
