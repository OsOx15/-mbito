"""
Servidor de la app (lo que corre Render): la app de Streamlit (app.py) más unas rutas livianas.

- GET /health        responde {"status": "ok"} al instante, sin base de datos ni librerías pesadas
                     (para el monitor de uptime que la mantiene despierta).
- GET /sw.js         Service Worker: guarda la pantalla de carga de Ámbito y la muestra si el
                     servidor está despertando, en vez de la pantalla genérica de Render.
- GET /ambito/...    pantalla de carga, logo e íconos, con caché larga en el navegador.
- POST /ambito/api/imagen  genera una imagen para una placa de Contenidos (services/image_generator.py).
- POST /ambito/api/quitar-fondo  recorta el fondo de un retrato (services/bg_remover.py) y devuelve un PNG.
- POST /api/sesion   guarda la sesión de 24 h (cookie firmada `ambito_auth`, ver sesion.py).
- POST /api/salir    cierra la sesión (borra la cookie).
- El HTML inicial de la app sale con lang="es" y la pantalla de carga de Ámbito (estaticos/portada.html)
  desde el primer instante, en vez de los rectángulos grises de Streamlit.
- GET /enfoques/...  sitio público de Enfoques (CMS propio, enfoques_cms/): portada, /nota/<slug>, feed,
                     sitemap y tarjetas para ámbito.com. En enfoques.ambito.com vive en la raíz.
- GET/PUT /api/planilla  la planilla compartida del equipo (base de datos). Pide la clave que la
                     app pone en la planilla solo después de entrar con la contraseña.

Se arranca con:  streamlit run servidor.py --server.port $PORT --server.address 0.0.0.0
(Streamlit detecta el objeto `app` y lo sirve; app.py sigue funcionando solo con `streamlit run app.py`).
"""
from __future__ import annotations

import hashlib
import hmac
import base64
import json
import logging
import mimetypes
import os
import re
import threading
import time
from pathlib import Path

import streamlit as st
from starlette.middleware import Middleware
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

CARPETA = Path(__file__).resolve().parent
ESTATICOS = CARPETA / "estaticos"
UN_DIA = 86400
SEMANA = 7 * UN_DIA

# lo que la pantalla de carga y los estilos pueden pedir; nada más se sirve desde /ambito/
ARCHIVOS = {"cargando.html": 0, "logo.png": SEMANA, "favicon.png": SEMANA, "icono_192.png": SEMANA,
            # Lato y Source Serif 4 (woff2, solo latín): livianas y con caché de un año
            "lato-400.woff2": 365 * UN_DIA, "lato-700.woff2": 365 * UN_DIA, "lato-900.woff2": 365 * UN_DIA,
            "serif-600.woff2": 365 * UN_DIA}


async def health(_request):
    return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})


async def service_worker(_request):
    # sin caché: si cambia el Service Worker, el navegador lo actualiza en la próxima visita
    return FileResponse(ESTATICOS / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


async def estatico(request):
    nombre = request.path_params["nombre"]
    if nombre not in ARCHIVOS:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    edad = ARCHIVOS[nombre]
    cache = f"public, max-age={edad}" if edad else "no-cache"
    tipo = "font/woff2" if nombre.endswith(".woff2") else None
    return FileResponse(ESTATICOS / nombre, media_type=tipo, headers={"Cache-Control": cache})


# ---------------------------------------------------------------- Landing pública de Enfoques 2027
# Se comparte por link con empresarios: no pide sesión. Sirve solo la página y la lista cerrada de archivos de abajo.
LANDING = CARPETA / "comercial" / "landing"
KIT = CARPETA / "brand_kit" / "assets"
ARCHIVOS_ENFOQUES = {
    "enfoques_2027.css": LANDING / "enfoques_2027.css",
    "enfoques_2027.js": LANDING / "enfoques_2027.js",
    "recorrido_debate.jpg": LANDING / "img" / "recorrido_debate.jpg",
    "experiencia_duotono.jpg": LANDING / "img" / "experiencia_duotono.jpg",
    "logo_ambito_azul.png": KIT / "logo_ambito_azul.png",
    "logo_enfoques_blanco.png": KIT / "logo_enfoques_blanco.png",
    "logo_enfoques_azul.png": KIT / "logo_enfoques_azul.png",
    # logo de Enfoques sin la barra interna (variante de la landing; el kit queda igual) y avatar del canal
    "enfoques_logo_azul.png": LANDING / "img" / "enfoques_logo_azul.png",
    "enfoques_logo_blanco.png": LANDING / "img" / "enfoques_logo_blanco.png",
    "logo_ambito_blanco.png": KIT / "logo_ambito_blanco.png",
    # foto completa de la sala para el visor panorámico del recorrido
    "recorrido_sala.jpg": LANDING / "img" / "recorrido_sala.jpg",
    # intro y outro oficiales de Enfoques, en loop liviano para los mockups de YouTube y Redes
    "enfoques_youtube.mp4": LANDING / "video" / "enfoques_youtube.mp4",
    "enfoques_youtube.jpg": LANDING / "video" / "enfoques_youtube.jpg",
    "enfoques_redes.mp4": LANDING / "video" / "enfoques_redes.mp4",
    "enfoques_redes.jpg": LANDING / "video" / "enfoques_redes.jpg",
    # el isotipo de la landing va dibujado en línea en el HTML, porque se anima con el scroll
}
TIPOS_ENFOQUES = {".css": "text/css", ".js": "application/javascript", ".svg": "image/svg+xml", ".mp4": "video/mp4"}


async def landing_enfoques(_request):
    return FileResponse(LANDING / "enfoques_2027.html", media_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex, nofollow"})


async def archivo_enfoques(request):
    ruta = ARCHIVOS_ENFOQUES.get(request.path_params["nombre"])
    if ruta is None or not ruta.is_file():
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    # css y js sin caché larga (cambian con la landing); imágenes y logos, un día
    cache = "no-cache" if ruta.suffix in (".css", ".js") else f"public, max-age={UN_DIA}"
    return FileResponse(ruta, media_type=TIPOS_ENFOQUES.get(ruta.suffix), headers={"Cache-Control": cache})


# ---------------------------------------------------------------- Piloto editorial de Enfoques (para Sistemas)
# Portada de la sub-sección armada desde un mock del CMS. Pública y sin sesión, como la landing; solo sirve
# archivos de comercial/piloto con extensiones conocidas (nada fuera de esa carpeta).
PILOTO = CARPETA / "comercial" / "piloto"
TIPOS_PILOTO = {".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "application/javascript",
                ".webp": "image/webp",
                ".json": "application/json; charset=utf-8", ".jpg": "image/jpeg", ".png": "image/png",
                ".svg": "image/svg+xml", ".mp4": "video/mp4"}


async def piloto_enfoques(request):
    if not request.url.path.endswith("/") and "ruta" not in request.path_params:
        # sin barra final los links relativos (img/, piloto.css) no resuelven
        return Response(status_code=308, headers={"Location": "/ambito/enfoques-piloto/"})
    nombre = request.path_params.get("ruta") or "index.html"
    raiz = PILOTO.resolve()
    ruta = (raiz / nombre).resolve()
    if raiz not in ruta.parents or ruta.suffix not in TIPOS_PILOTO or not ruta.is_file():
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    cache = f"public, max-age={UN_DIA}" if ruta.suffix in (".jpg", ".png", ".svg", ".mp4") else "no-cache"
    return FileResponse(ruta, media_type=TIPOS_PILOTO[ruta.suffix],
                        headers={"Cache-Control": cache, "X-Robots-Tag": "noindex, nofollow"})


# ---------------------------------------------------------------- Enfoques: sitio público del CMS propio
# Lectura pública separada de la escritura: estas rutas no piden sesión ni tocan Streamlit, y cada página se arma una
# sola vez por versión del sitio (enfoques_cms/publico.py). En su dominio (ENFOQUES_HOST, ej. enfoques.ambito.com)
# viven en la raíz; en la dirección de Render, en /enfoques/ (con canónica al dominio propio y noindex).
def _enf_contexto(request) -> tuple[str, bool]:
    from enfoques_cms import publico

    host = request.headers.get("host", "").split(":")[0].lower()
    propio = bool(publico.HOST) and host == publico.HOST
    return ("" if propio else publico.PREFIJO), propio


async def _enf_responder(request, clave, armar, tipo, cache=None, cors=False):
    from enfoques_cms import publico

    pref, propio = _enf_contexto(request)
    try:
        cuerpo, version = await run_in_threadpool(publico.en_cache, (pref, *clave), armar(pref, propio))
    except Exception as error:  # Neon caído: mejor un aviso corto que un 500 con traza
        print(f"enfoques: {clave[0]}: {type(error).__name__}: {error}")
        return PlainTextResponse("Enfoques no está disponible en este momento.", status_code=503,
                                 headers={"Retry-After": "30", "Cache-Control": "no-store"})
    if cuerpo is None:
        return PlainTextResponse("No encontramos esa nota.", status_code=404,
                                 headers={"Cache-Control": "public, max-age=60"})
    etiqueta = publico.etag(version, (pref, *clave))
    cab = {"Cache-Control": cache or publico.CACHE_HTML, "ETag": etiqueta, "Vary": "Host"}
    if not propio:
        cab["X-Robots-Tag"] = "noindex, nofollow"
    if cors:
        cab["Access-Control-Allow-Origin"] = "*"
    if request.headers.get("if-none-match") == etiqueta:
        return Response(status_code=304, headers=cab)
    return Response(b"" if request.method == "HEAD" else cuerpo, media_type=tipo, headers=cab)


async def enfoques_home(request):
    from enfoques_cms import publico

    if not request.url.path.endswith("/"):
        pref, _ = _enf_contexto(request)
        return Response(status_code=308, headers={"Location": f"{pref}/"})
    return await _enf_responder(request, ("home",), lambda p, i: lambda: publico.home(p, i), "text/html; charset=utf-8")


async def enfoques_feed(request):
    from enfoques_cms import publico

    return await _enf_responder(request, ("feed",), lambda p, i: lambda: publico.feed(p),
                                "application/json; charset=utf-8", "public, max-age=30, s-maxage=120, "
                                "stale-while-revalidate=86400")


async def enfoques_nota(request):
    from enfoques_cms import publico

    slug = request.path_params["slug"].strip("/").lower()
    if not re.fullmatch(r"[a-z0-9-]{1,120}", slug):
        return PlainTextResponse("No encontramos esa nota.", status_code=404)
    return await _enf_responder(request, ("nota", slug), lambda p, i: lambda: publico.nota(slug, p, i),
                                "text/html; charset=utf-8")


async def enfoques_evento(request):
    from enfoques_cms import publico

    slug = request.path_params["slug"].strip("/").lower()
    if not re.fullmatch(r"[a-z0-9-]{1,120}", slug):
        return PlainTextResponse("No encontramos ese evento.", status_code=404)
    return await _enf_responder(request, ("evento", slug), lambda p, i: lambda: publico.evento(slug, p, i),
                                "text/html; charset=utf-8")


async def enfoques_entrevistas(request):
    from enfoques_cms import publico

    return await _enf_responder(request, ("entrevistas",), lambda p, i: lambda: publico.entrevistas(p, i),
                                "text/html; charset=utf-8")


async def enfoques_sitemap(request):
    from enfoques_cms import publico

    return await _enf_responder(request, ("sitemap",), lambda p, i: publico.sitemap, "application/xml; charset=utf-8",
                                "public, max-age=300, s-maxage=900")


async def enfoques_robots(request):
    from enfoques_cms import publico

    return await _enf_responder(request, ("robots",), lambda p, i: lambda: publico.robots(i),
                                "text/plain; charset=utf-8", "public, max-age=3600")


async def enfoques_tarjeta(request):
    """Para la home de ámbito.com: título, volanta, foto y URL canónica (sin duplicar la nota)."""
    from enfoques_cms import publico

    slug = request.path_params.get("slug", "").lower()
    if slug:
        if not re.fullmatch(r"[a-z0-9-]{1,120}", slug):
            return JSONResponse({"error": "no encontrada"}, status_code=404)
        return await _enf_responder(request, ("tarjeta", slug), lambda p, i: lambda: publico.tarjeta(slug),
                                    "application/json; charset=utf-8", "public, max-age=60, s-maxage=300", cors=True)
    try:
        n = max(1, min(int(request.query_params.get("n", "6")), 20))
    except ValueError:
        n = 6
    return await _enf_responder(request, ("tarjetas", n), lambda p, i: lambda: publico.tarjetas(n),
                                "application/json; charset=utf-8", "public, max-age=60, s-maxage=300", cors=True)


async def enfoques_archivo(request):
    from enfoques_cms import publico

    nombre = request.path_params["ruta"]
    ruta = publico.archivo_estatico(nombre)
    if ruta is None or ruta.suffix not in TIPOS_PILOTO or ruta.name in ("index.html", "enfoques_cms_mock.json"):
        return PlainTextResponse("No encontrado.", status_code=404)
    cache = (f"public, max-age={UN_DIA}" if ruta.suffix in (".jpg", ".png", ".svg", ".mp4", ".webp")
             else "public, max-age=300")
    return FileResponse(ruta, media_type=TIPOS_PILOTO[ruta.suffix], headers={"Cache-Control": cache})


class DominioEnfoques:
    """En enfoques.ambito.com todo es el micrositio: / -> /enfoques/, /nota/x -> /enfoques/nota/x. La app interna
    no queda expuesta en ese dominio (solo /health, para el monitor)."""

    def __init__(self, app):
        self.app = app
        self.host = os.getenv("ENFOQUES_HOST", "enfoques.ambito.com").lower().encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self.host:
            host = dict(scope["headers"]).get(b"host", b"").split(b":")[0].lower()
            ruta = scope["path"]
            if host == self.host and ruta != "/health" and not ruta.startswith("/enfoques"):
                nueva = "/enfoques" + ruta
                scope = dict(scope, path=nueva, raw_path=nueva.encode())
        return await self.app(scope, receive, send)


MAXIMO_PLANILLA = 2_000_000  # bytes: la pauta entera pesa unos pocos KB


def _autorizado(request) -> bool:
    from planilla.datos import clave_planilla

    esperada = clave_planilla()
    return bool(esperada) and hmac.compare_digest(request.headers.get("x-clave", ""), esperada)


async def planilla(request):
    from planilla import datos  # recién cuando se usa

    sin_cache = {"Cache-Control": "no-store"}
    if not _autorizado(request) or not _sesion_valida(request, "planillas"):
        return JSONResponse({"error": "sin permiso"}, status_code=403, headers=sin_cache)
    try:
        if request.method == "GET":
            forzar = request.headers.get("x-fresco") == "1"  # botón ↻ de la planilla: sin la lectura en memoria
            version, contenido = await run_in_threadpool(datos.leer, forzar)
            return JSONResponse({"version": version, "datos": contenido}, headers=sin_cache)
        cuerpo = await request.body()
        if len(cuerpo) > MAXIMO_PLANILLA:
            return JSONResponse({"error": "demasiado grande"}, status_code=413, headers=sin_cache)
        pedido = json.loads(cuerpo)
        contenido = pedido.get("datos")
        if not (isinstance(contenido, dict) and isinstance(contenido.get("D"), list)
                and isinstance(contenido.get("eds"), list)):
            return JSONResponse({"error": "formato"}, status_code=400, headers=sin_cache)
        ok, version, actuales = await run_in_threadpool(datos.guardar, int(pedido.get("version", 0)), contenido)
        if ok:
            return JSONResponse({"version": version}, headers=sin_cache)
        return JSONResponse({"version": version, "datos": actuales}, status_code=409, headers=sin_cache)
    except Exception as error:  # la planilla sigue andando en el navegador y reintenta
        print(f"planilla compartida: {type(error).__name__}: {error}")
        return JSONResponse({"error": "no se pudo guardar"}, status_code=503, headers=sin_cache)


# ---------------------------------------------------------------- sesión de 24 horas

def _segura(request) -> bool:
    return request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "") == "https"


async def guardar_sesion(request):
    import sesion

    valor = request.headers.get("x-sesion", "")
    if not sesion.valida(valor):  # solo una sesión recién firmada por la app (después de la contraseña)
        return JSONResponse({"error": "sin permiso"}, status_code=403, headers={"Cache-Control": "no-store"})
    r = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    r.set_cookie(sesion.COOKIE, valor, max_age=sesion.DURACION, path="/", samesite="lax",
                 httponly=True, secure=_segura(request))
    return r


async def cerrar_sesion(request):
    import sesion

    email = sesion.usuario(request.cookies.get(sesion.COOKIE))
    if email:  # Panel Admin → «Conexión»: pasa a Desconectado al instante
        try:
            from starlette.concurrency import run_in_threadpool

            from services import auth_manager as am

            await run_in_threadpool(am.registrar_actividad_usuario, email, False)
        except Exception:
            logging.warning("salir: no se pudo marcar la desconexión", exc_info=True)
    r = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    r.delete_cookie(sesion.COOKIE, path="/", samesite="lax", httponly=True, secure=_segura(request))
    return r


# ---------------------------------------------------------------- herramientas embebidas (iframe) y sus assets

HERRAMIENTAS_HTML = {"redes.html": "contenidos", "jueves.html": "contenidos", "acasehace.html": "contenidos",
                     "planilla.html": "planilla",
                     "agenda.html": "planilla"}
_html_armado: dict[str, tuple[float, bytes, str]] = {}  # nombre -> (versión, cuerpo, etag)


def _usuario(request) -> dict | None:
    """El usuario aprobado de la cookie de sesión (None si no hay sesión o la cuenta ya no está habilitada)."""
    import sesion
    from services import auth_manager

    email = sesion.usuario(request.cookies.get(sesion.COOKIE))
    return auth_manager.usuario_activo(email) if email else None


def _sesion_valida(request, seccion: str = "") -> bool:
    """Sesión vigente de un usuario habilitado y, si se indica, con permiso para esa sección."""
    from services import auth_manager

    u = _usuario(request)
    return u is not None and (not seccion or auth_manager.puede(u, seccion))


def _armar_herramienta(nombre: str):
    """(cuerpo, etag) de una herramienta de contenidos; se rearma solo si cambió algún archivo."""
    from contenidos import pagina

    version = pagina.version_herramienta(nombre)
    guardado = _html_armado.get(nombre)
    if guardado and guardado[0] == version:
        return guardado[1], guardado[2]
    cuerpo = pagina.html_herramienta(nombre).encode("utf-8")
    etag = '"' + hashlib.sha256(cuerpo).hexdigest()[:20] + '"'
    _html_armado[nombre] = (version, cuerpo, etag)
    return cuerpo, etag


def _armar_planilla() -> bytes:
    from planilla import pagina

    return pagina.html_planilla(pagina.config_nube()).encode("utf-8")  # lleva la clave: nunca se guarda en caché


async def herramienta(request):
    nombre = request.path_params["nombre"]
    if nombre not in HERRAMIENTAS_HTML:
        return PlainTextResponse("no encontrado", status_code=404)
    if not _sesion_valida(request, "planillas" if nombre in ("planilla.html", "agenda.html") else "contenidos"):
        return PlainTextResponse("Sesión vencida o sin permiso: recargá la página", status_code=401,
                                 headers={"Cache-Control": "no-store"})
    tipo = "text/html; charset=utf-8"
    if nombre == "agenda.html":
        from planilla import pagina as pl

        return Response(pl.html_agenda().encode("utf-8"), media_type=tipo, headers={"Cache-Control": "no-store"})
    if nombre == "planilla.html":
        cuerpo = await run_in_threadpool(_armar_planilla)
        return Response(cuerpo, media_type=tipo, headers={"Cache-Control": "no-store"})
    cuerpo, etag = await run_in_threadpool(_armar_herramienta, nombre)
    # la URL ya lleva ?v=<fecha del archivo>: al volver a la pestaña el navegador no revalida contra el servidor
    cabeceras = {"ETag": etag, "Cache-Control": "private, max-age=86400"}
    if etag in [e.strip() for e in request.headers.get("if-none-match", "").split(",")]:
        return Response(status_code=304, headers=cabeceras)
    return Response(cuerpo, media_type=tipo, headers=cabeceras)


async def asset(request):
    from contenidos.pagina import CARPETAS_ASSETS

    carpeta = CARPETAS_ASSETS.get(request.path_params["tipo"])
    nombre = request.path_params["nombre"]
    if carpeta is None or not _sesion_valida(request):
        return PlainTextResponse("no encontrado", status_code=404)
    ruta = (carpeta / nombre).resolve()
    if ruta.parent != carpeta.resolve() or not ruta.is_file():  # sin subcarpetas ni ..
        return PlainTextResponse("no encontrado", status_code=404)
    tipos = {".ttf": "font/ttf", ".woff2": "font/woff2", ".otf": "font/otf"}
    tipo = tipos.get(ruta.suffix.lower()) or mimetypes.guess_type(ruta.name)[0] or "application/octet-stream"
    return FileResponse(ruta, media_type=tipo, headers={"Cache-Control": "public, max-age=604800, immutable"})


# ---------------------------------------------------------------- imagen generada para una placa (Contenidos)

CAMPOS_IMAGEN = ("plantilla", "tematica", "formato", "cintillo", "titular", "texto", "estetica", "detalle")
ESTETICAS_IMAGEN = ("editorial", "ilustracion", "collage")
MAXIMO_CAMPO_IMAGEN = 600
MAXIMO_CUERPO_IMAGEN = 20_000
MAX_IMAGENES_POR_HORA = 30
_imagenes_por_sesion: dict[str, list[float]] = {}  # firma de la cookie -> momentos de cada generación (en memoria)
_candado_imagenes = threading.Lock()


def _cupo_imagenes(request, tipo: str = "imagen", maximo: int = MAX_IMAGENES_POR_HORA) -> bool:
    """True si esta sesión todavía puede usar `tipo` (máx. `maximo` por hora); registra el intento."""
    import sesion

    clave = tipo + ":" + request.cookies.get(sesion.COOKIE, "")
    ahora = time.time()
    with _candado_imagenes:
        vigentes = [t for t in _imagenes_por_sesion.get(clave, []) if ahora - t < 3600]
        if len(vigentes) >= maximo:
            _imagenes_por_sesion[clave] = vigentes
            return False
        vigentes.append(ahora)
        _imagenes_por_sesion[clave] = vigentes
        if len(_imagenes_por_sesion) > 500:  # limpieza de sesiones viejas
            for k in [k for k, v in _imagenes_por_sesion.items() if not v or ahora - v[-1] >= 3600]:
                _imagenes_por_sesion.pop(k, None)
    return True


def _generar_imagen(ctx: dict) -> dict:
    from dotenv import load_dotenv

    load_dotenv(CARPETA / ".env")  # igual que app.py: en local las claves vienen del .env
    from services import image_generator

    return image_generator.generar_para_pieza(ctx)


async def imagen(request):
    sin_cache = {"Cache-Control": "no-store"}
    if not _sesion_valida(request, "contenidos"):
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    try:
        cuerpo = await request.body()
        if len(cuerpo) > MAXIMO_CUERPO_IMAGEN:
            return JSONResponse({"ok": False, "codigo": "rechazado"}, headers=sin_cache)
        ctx = json.loads(cuerpo)
        if not isinstance(ctx, dict):
            raise ValueError("formato")
        ctx = {k: ctx.get(k, "") for k in CAMPOS_IMAGEN}
        if any(not isinstance(v, str) or len(v) > MAXIMO_CAMPO_IMAGEN for v in ctx.values()):
            raise ValueError("campos")
        if ctx["estetica"] not in ESTETICAS_IMAGEN or not ctx["titular"].strip():
            raise ValueError("estetica o titular")
    except Exception:
        return JSONResponse({"ok": False, "codigo": "rechazado"}, headers=sin_cache)
    if not _cupo_imagenes(request):
        return JSONResponse({"ok": False, "codigo": "cupo"}, headers=sin_cache)
    try:
        r = await run_in_threadpool(_generar_imagen, ctx)  # fuera del event loop: tarda varios segundos
    except Exception as error:
        print(f"imagen: {type(error).__name__}")
        return JSONResponse({"ok": False, "codigo": "red"}, headers=sin_cache)
    if not r.get("ok"):
        return JSONResponse({"ok": False, "codigo": r.get("codigo", "red")}, headers=sin_cache)
    return JSONResponse({"ok": True, "imagen": r["data_url"], "proveedor": r["proveedor"], "prompt": r.get("prompt", ""),
                         "aviso": r.get("aviso", "")},
                        headers=sin_cache)


# ---------------------------------------------------------------- quitar el fondo de un retrato (Jueves de CEOs)

MAXIMO_CUERPO_FONDO = 12_000_000  # dataURL de una foto de hasta ~8 MB
MAX_RECORTES_POR_HORA = 60


def _quitar_fondo(datos: bytes) -> bytes:
    from services import bg_remover

    return bg_remover.quitar_fondo(datos)


async def reglas_imagen(request):
    """GET ?plantilla=&tematica= -> el perfil visual de esa temática. POST {plantilla, tematica, estilo, reglas}."""
    sin_cache = {"Cache-Control": "no-store"}
    if not _sesion_valida(request, "contenidos"):
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    from services import image_generator as ig

    try:
        if request.method == "GET":
            q = request.query_params
            tema = ig.tema_de(q.get("plantilla", ""), q.get("tematica", ""))
            perfil = await run_in_threadpool(lambda: ig.leer_perfiles().get(tema, {}))
            return JSONResponse({"ok": True, "tema": tema, **perfil}, headers=sin_cache)
        cuerpo = await request.body()
        if len(cuerpo) > 20000:
            return JSONResponse({"ok": False, "codigo": "grande"}, headers=sin_cache)
        d = json.loads(cuerpo)
        tema = ig.tema_de(str(d.get("plantilla", "")), str(d.get("tematica", "")))
        perfil = await run_in_threadpool(ig.guardar_perfil, tema, str(d.get("estilo", "")), str(d.get("reglas", "")))
        return JSONResponse({"ok": True, "tema": tema, **perfil}, headers=sin_cache)
    except Exception as error:
        logging.warning("reglas-imagen: %s", type(error).__name__)
        return JSONResponse({"ok": False, "codigo": "red"}, headers=sin_cache)


async def plantilla_config_api(request):
    """Plantilla oficial con candados. GET ?plantilla= -> {config, puede_editar} (cualquiera con Contenidos);
    POST {plantilla, config} -> solo admins y diseñadoras."""
    from services import auth_manager, plantillas_config as pc

    sin_cache = {"Cache-Control": "no-store"}
    if not _sesion_valida(request, "contenidos"):
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    u = _usuario(request) or {}
    puede = auth_manager.es_disenadora(u)
    try:
        if request.method == "POST":
            if not puede:
                return JSONResponse({"ok": False, "error": "Solo la diseñadora o un admin pueden cambiar la "
                                     "plantilla oficial."}, status_code=403, headers=sin_cache)
            cuerpo = await request.body()
            if len(cuerpo) > pc.MAXIMO_BYTES:
                return JSONResponse({"ok": False, "error": "Los recursos gráficos pesan demasiado (máx. 8 MB)."},
                                    status_code=413, headers=sin_cache)
            d = json.loads(cuerpo)
            if d.get("plantilla") not in pc.PLANTILLAS or not isinstance(d.get("config"), dict):
                return JSONResponse({"ok": False, "error": "formato"}, status_code=400, headers=sin_cache)
            await run_in_threadpool(pc.guardar, d["plantilla"], d["config"], str(u.get("nombre") or u.get("email") or ""))
            return JSONResponse({"ok": True}, headers=sin_cache)
        plantilla = request.query_params.get("plantilla", "")
        if plantilla not in pc.PLANTILLAS:
            return JSONResponse({"ok": False, "error": "plantilla"}, status_code=400, headers=sin_cache)
        fila = await run_in_threadpool(pc.leer, plantilla)
        return JSONResponse({"ok": True, "puede_editar": puede, **(fila or {"config": None})}, headers=sin_cache)
    except (ValueError, TypeError):
        return JSONResponse({"ok": False, "error": "formato"}, status_code=400, headers=sin_cache)
    except Exception as error:
        print(f"plantilla oficial: {type(error).__name__}: {error}")
        return JSONResponse({"ok": False, "error": "No se pudo guardar ahora. Probá de nuevo en un momento."},
                            status_code=503, headers=sin_cache)


def _puede_agenda(request) -> dict | None:
    """Usuario con Planillas y el área Audiovisual (la agenda es de Audiovisual)."""
    from services import auth_manager

    u = _usuario(request)
    if u and auth_manager.puede(u, "planillas") and "audiovisual" in auth_manager.areas_de(u):
        return u
    return None


async def agenda_api(request):
    """Reuniones y Eventos de Audiovisual. GET ?tipo= (lista + estado de Google Calendar) · GET ?tipo=&formato=ics ·
    POST {tipo, id?, item} · POST ?accion=enviar|traer {tipo} · DELETE ?tipo=&id="""
    from services import agenda, google_calendar as gc

    sin_cache = {"Cache-Control": "no-store"}
    u = _puede_agenda(request)
    if not u:
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    autor = str(u.get("nombre") or u.get("email") or "")
    try:
        if request.method == "GET":
            tipo = request.query_params.get("tipo", "")
            if tipo not in agenda.TIPOS:
                return JSONResponse({"ok": False, "error": "tipo"}, status_code=400, headers=sin_cache)
            if request.query_params.get("formato") == "ics":
                cuerpo = await run_in_threadpool(agenda.ics, tipo)
                return Response(cuerpo, media_type="text/calendar; charset=utf-8", headers={
                    **sin_cache, "Content-Disposition": f'attachment; filename="ambito-{tipo}s.ics"'})
            items = await run_in_threadpool(agenda.listar, tipo)
            return JSONResponse({"ok": True, "items": items, "gcal": gc.estado()["texto"],
                                 "gcal_ok": gc.estado()["conectado"] and bool(gc.calendario(tipo))}, headers=sin_cache)
        if request.method == "DELETE":
            tipo, id_item = request.query_params.get("tipo", ""), int(request.query_params.get("id", "0"))
            borrado = await run_in_threadpool(agenda.eliminar, tipo, id_item)
            if borrado and borrado.get("gcal_id"):
                await run_in_threadpool(gc.borrar, tipo, borrado["gcal_id"])
            return JSONResponse({"ok": bool(borrado)}, headers=sin_cache)
        d = json.loads(await request.body())
        tipo = d.get("tipo", "")
        if tipo not in agenda.TIPOS:
            return JSONResponse({"ok": False, "error": "tipo"}, status_code=400, headers=sin_cache)
        accion = request.query_params.get("accion", "")
        if accion == "traer":
            nuevos = await run_in_threadpool(gc.traer, tipo)
            ya = await run_in_threadpool(agenda.ids_gcal, tipo)
            n = 0
            for x in nuevos:
                if x["gcal_id"] not in ya:
                    await run_in_threadpool(agenda.guardar, tipo, x, "Google Calendar", None, x["gcal_id"])
                    n += 1
            return JSONResponse({"ok": True, "n": n}, headers=sin_cache)
        if accion == "enviar":
            n = 0
            for x in await run_in_threadpool(agenda.listar, tipo):
                gid = await run_in_threadpool(gc.enviar, tipo, x)
                if gid != x.get("gcal_id"):
                    await run_in_threadpool(agenda.marcar_gcal, x["id"], gid)
                n += 1
            return JSONResponse({"ok": True, "n": n}, headers=sin_cache)
        id_item = int(d["id"]) if d.get("id") else None
        nuevo_id = await run_in_threadpool(agenda.guardar, tipo, d.get("item") or {}, autor, id_item)
        aviso = ""
        if gc.estado()["conectado"] and gc.calendario(tipo):  # con Google conectado, cada cambio se manda solo
            try:
                x = next(i for i in await run_in_threadpool(agenda.listar, tipo) if i["id"] == nuevo_id)
                gid = await run_in_threadpool(gc.enviar, tipo, x)
                if gid != x.get("gcal_id"):
                    await run_in_threadpool(agenda.marcar_gcal, nuevo_id, gid)
                aviso = "También quedó en Google Calendar."
            except gc.ErrorCalendario as error:
                aviso = f"Se guardó en la app, pero no en Google Calendar: {error}"
        return JSONResponse({"ok": True, "id": nuevo_id, "aviso": aviso}, headers=sin_cache)
    except agenda.ErrorAgenda as error:
        return JSONResponse({"ok": False, "error": str(error)}, status_code=400, headers=sin_cache)
    except gc.ErrorCalendario as error:
        return JSONResponse({"ok": False, "error": str(error)}, status_code=502, headers=sin_cache)
    except (ValueError, TypeError, KeyError):
        return JSONResponse({"ok": False, "error": "formato"}, status_code=400, headers=sin_cache)
    except Exception as error:
        print(f"agenda: {type(error).__name__}: {error}")
        return JSONResponse({"ok": False, "error": "No se pudo guardar ahora. Probá de nuevo en un momento."},
                            status_code=503, headers=sin_cache)


PLANTILLAS_BORRADOR = {"jueves", "redes", "acasehace"}


async def agenda_ics(request):
    """Suscripción de Google Calendar / Apple / Outlook: /ambito/agenda/{calendario}.ics?k=<token>. El token sale del
    secreto del servidor (services.agenda_editorial.token_ics); sin token válido no se sirve nada."""
    from services import agenda_editorial as ae

    slug = request.path_params.get("calendario", "")
    nombre = ae.SLUGS.get(slug)
    if not nombre or not hmac.compare_digest(request.query_params.get("k", ""), ae.token_ics(slug)):
        return PlainTextResponse("no encontrado", status_code=404)
    try:
        cuerpo = await run_in_threadpool(ae.ics, nombre)
    except Exception as error:
        logging.error("agenda ics: %s", error)
        return PlainTextResponse("no disponible", status_code=503)
    cabeceras = {"Cache-Control": "no-cache, max-age=300", "Access-Control-Allow-Origin": "*",
                 "Content-Disposition": f'inline; filename="ambito-agenda-{slug}.ics"'}
    if request.method == "HEAD":  # Google suele preguntar con HEAD antes de bajar el calendario
        return Response(b"", media_type="text/calendar; charset=utf-8",
                        headers={**cabeceras, "Content-Length": str(len(cuerpo.encode("utf-8")))})
    return Response(cuerpo, media_type="text/calendar; charset=utf-8", headers=cabeceras)


async def agenda_cron(request):
    """Disparo externo del radar de Agenda (cron gratuito): GET o POST /ambito/api/agenda/cron?token=<AGENDA_CRON_TOKEN>.
    Corre el turno vigente (00:00, 07:00 o 12:00 ART) si todavía no corrió; nunca lo repite."""
    from services import agenda_editorial as ae

    if not ae.token_cron_valido(request.query_params.get("token", "")):
        return JSONResponse({"ok": False}, status_code=403)
    forzar = request.query_params.get("forzar") == "1"
    r = await run_in_threadpool(ae.actualizar_agenda_automatica, forzar)
    return JSONResponse({"ok": True, **r}, headers={"Cache-Control": "no-store"})


async def metricool_ingestar(request):
    """Ingesta semanal de Metricool (cron, Make o Zapier): POST /api/metricool/ingestar.

    Autenticación con METRICOOL_WEBHOOK_SECRET (variable de Render) en el header X-Metricool-Secret, en
    Authorization: Bearer <secreto> o en ?token=. Con cuerpo JSON o CSV guarda esas publicaciones; sin cuerpo
    sincroniza por la API de Metricool. Siempre sin duplicar y con el cruce contra el Oráculo."""
    from services import metricool

    if not os.getenv("METRICOOL_WEBHOOK_SECRET", "").strip():
        return JSONResponse({"ok": False, "error": "Falta METRICOOL_WEBHOOK_SECRET en Render."}, status_code=503)
    dado = (request.headers.get("x-metricool-secret") or request.query_params.get("token")
            or request.headers.get("authorization", "").removeprefix("Bearer ").strip())
    if not metricool.secreto_valido(dado):
        return JSONResponse({"ok": False}, status_code=403)
    cuerpo = await request.body()
    if len(cuerpo) > 5_000_000:
        return JSONResponse({"ok": False, "error": "El cuerpo supera 5 MB."}, status_code=413)
    try:
        r = await run_in_threadpool(metricool.ingestar_webhook, cuerpo, request.headers.get("content-type", ""))
    except metricool.ErrorMetricool as e:
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    except Exception as e:
        logging.exception("metricool: ingesta por webhook")
        return JSONResponse({"ok": False, "error": type(e).__name__}, status_code=500)
    return JSONResponse({"ok": True, **r}, headers={"Cache-Control": "no-store"})


async def borradores_api(request):
    """Borradores de Contenidos en el servidor. GET ?plantilla=  (lista) · GET ?plantilla=&id= (uno) ·
    POST {plantilla, titulo, placas, datos} · DELETE ?plantilla=&id="""
    from services import borradores

    sin_cache = {"Cache-Control": "no-store"}
    if not _sesion_valida(request, "contenidos"):
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    try:
        if request.method == "POST":
            cuerpo = await request.body()
            if len(cuerpo) > borradores.MAXIMO_BYTES:
                return JSONResponse({"ok": False, "error": "El borrador pesa demasiado (fotos muy grandes)."},
                                    status_code=413, headers=sin_cache)
            d = json.loads(cuerpo)
            plantilla = str(d.get("plantilla", ""))
            if plantilla not in PLANTILLAS_BORRADOR or not isinstance(d.get("datos"), dict):
                return JSONResponse({"ok": False, "error": "formato"}, status_code=400, headers=sin_cache)
            u = _usuario(request) or {}
            nuevo = await run_in_threadpool(borradores.guardar, plantilla, str(d.get("titulo", "")), d["datos"],
                                            int(d.get("placas") or 0), str(u.get("nombre") or u.get("email") or ""))
            return JSONResponse({"ok": True, "id": nuevo}, headers=sin_cache)
        plantilla = request.query_params.get("plantilla", "")
        if plantilla not in PLANTILLAS_BORRADOR:
            return JSONResponse({"ok": False, "error": "plantilla"}, status_code=400, headers=sin_cache)
        id_txt = request.query_params.get("id", "")
        if request.method == "DELETE":
            await run_in_threadpool(borradores.eliminar, plantilla, int(id_txt))
            return JSONResponse({"ok": True}, headers=sin_cache)
        if id_txt:
            datos = await run_in_threadpool(borradores.obtener, plantilla, int(id_txt))
            if datos is None:
                return JSONResponse({"ok": False, "error": "Ese borrador ya no existe."}, status_code=404,
                                    headers=sin_cache)
            return JSONResponse({"ok": True, "datos": datos}, headers=sin_cache)
        lista = await run_in_threadpool(borradores.listar, plantilla)
        return JSONResponse({"ok": True, "borradores": lista}, headers=sin_cache)
    except borradores.ErrorBorrador as error:
        return JSONResponse({"ok": False, "error": str(error)}, status_code=409, headers=sin_cache)
    except (ValueError, TypeError):
        return JSONResponse({"ok": False, "error": "formato"}, status_code=400, headers=sin_cache)
    except Exception as error:
        print(f"borradores: {type(error).__name__}: {error}")
        return JSONResponse({"ok": False, "error": "No se pudo guardar ahora. Probá de nuevo en un momento."},
                            status_code=503, headers=sin_cache)


async def armar_placas(request):
    """POST {plantilla, texto, pedido, historial, seccion} -> placas armadas por Gemini (mini-chat de Contenidos)."""
    sin_cache = {"Cache-Control": "no-store"}
    if not _sesion_valida(request, "contenidos"):
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    if not _cupo_imagenes(request, "armado", 60):
        return JSONResponse({"ok": False, "codigo": "cupo"}, headers=sin_cache)
    from services import armado_placas

    try:
        cuerpo = await request.body()
        if len(cuerpo) > 80000:
            return JSONResponse({"ok": False, "codigo": "grande"}, headers=sin_cache)
        d = json.loads(cuerpo)
        r = await run_in_threadpool(armado_placas.armar, str(d.get("plantilla", "")), str(d.get("texto", "")),
                                    str(d.get("pedido", "")), d.get("historial") if isinstance(d.get("historial"), list) else [],
                                    str(d.get("seccion", "")))
        return JSONResponse({"ok": True, **r}, headers=sin_cache)
    except ValueError:
        return JSONResponse({"ok": False, "codigo": "corto"}, headers=sin_cache)
    except Exception as error:
        logging.warning("armar-placas: %s", type(error).__name__)
        return JSONResponse({"ok": False, "codigo": "red"}, headers=sin_cache)


async def quitar_fondo(request):
    sin_cache = {"Cache-Control": "no-store"}
    if not _sesion_valida(request, "contenidos"):
        return JSONResponse({"ok": False, "codigo": "sesion"}, status_code=401, headers=sin_cache)
    try:
        cuerpo = await request.body()
        if len(cuerpo) > MAXIMO_CUERPO_FONDO:
            return JSONResponse({"ok": False, "codigo": "grande"}, headers=sin_cache)
        url = json.loads(cuerpo).get("imagen", "")
        if not isinstance(url, str) or not url.startswith("data:image/") or ";base64," not in url:
            raise ValueError("formato")
        datos = base64.b64decode(url.split(";base64,", 1)[1], validate=True)
    except Exception:
        return JSONResponse({"ok": False, "codigo": "rechazado"}, headers=sin_cache)
    if not _cupo_imagenes(request, "fondo", MAX_RECORTES_POR_HORA):
        return JSONResponse({"ok": False, "codigo": "cupo"}, headers=sin_cache)
    try:
        png = await run_in_threadpool(_quitar_fondo, datos)  # ~0,6 s; la primera vez carga el modelo
    except Exception as error:
        print(f"quitar_fondo: {type(error).__name__}: {error}")
        return JSONResponse({"ok": False, "codigo": "red"}, headers=sin_cache)
    return JSONResponse({"ok": True, "imagen": "data:image/png;base64," + base64.b64encode(png).decode("ascii")},
                        headers=sin_cache)


# ---------------------------------------------------------------- HTML inicial con la pantalla de Ámbito

RESERVADAS = ("/_stcore/", "/static/", "/media/", "/component/", "/ambito/", "/api/", "/health", "/sw.js", "/enfoques")


# Fondo de página (claro u oscuro según el tema guardado) antes de que llegue el CSS de la app: sin pantallazo blanco
FONDO_INICIAL = (b"<script>try{document.documentElement.dataset.modo=localStorage.getItem('ambito-tema')==='dark'"
                 b"?'dark':'light'}catch(e){}try{if(sessionStorage.getItem('ambito-mr')==='1')document.documentElement.dataset.mr='1'}catch(e){}</script><style>html,body{background:#F5F8FB}"
                 b"html[data-modo=dark],html[data-modo=dark] body,html[data-modo=dark] .stApp,"
                 b"html[data-modo=dark] [data-testid=stAppViewContainer],html[data-modo=dark] [data-testid=stHeader],"
                 b"html[data-modo=dark] [data-testid=stMain],html[data-modo=dark] [data-testid=stBottomBlockContainer]"
                 b"{background-color:#070C22!important;color-scheme:dark}</style>")


class PortadaAmbito:
    """En el HTML inicial de la app: lang="es" (Chrome no ofrece traducir) y la pantalla de carga de
    Ámbito pegada a <body>, visible desde el primer instante hasta que Streamlit termina de armar la app."""

    def __init__(self, app):
        self.app = app
        self.portada = (ESTATICOS / "portada.html").read_bytes()

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope["method"] != "GET" or scope["path"].startswith(RESERVADAS)
                or b"text/html" not in dict(scope["headers"]).get(b"accept", b"")):
            return await self.app(scope, receive, send)
        # se pide entera y sin comprimir para poder editarla (es una página chica)
        fuera = (b"accept-encoding", b"if-none-match", b"if-modified-since")
        scope = dict(scope, headers=[(k, v) for k, v in scope["headers"] if k not in fuera])
        inicio, partes = None, []

        async def juntar(mensaje):
            nonlocal inicio
            if mensaje["type"] == "http.response.start":
                inicio = mensaje
                return
            partes.append(mensaje.get("body", b""))
            if mensaje.get("more_body"):
                return
            cuerpo = b"".join(partes)
            encabezados = [(k, v) for k, v in inicio.get("headers", [])]
            tipo = dict(encabezados).get(b"content-type", b"")
            codificada = dict(encabezados).get(b"content-encoding")
            if b"text/html" in tipo and not codificada and b"<body" in cuerpo:
                cuerpo = re.sub(rb"<html(?![^>]*\blang=)", b'<html lang="es"', cuerpo, count=1)
                cuerpo = re.sub(rb'(<html[^>]*\blang=)"[^"]*"', rb'\1"es"', cuerpo, count=1)
                cuerpo = re.sub(rb"(<head[^>]*>)", lambda m: m.group(1) + FONDO_INICIAL, cuerpo, count=1)
                cuerpo = re.sub(rb"(<body[^>]*>)", lambda m: m.group(1) + self.portada, cuerpo, count=1)
                encabezados = [(k, v) for k, v in encabezados if k != b"content-length"]
                encabezados.append((b"content-length", str(len(cuerpo)).encode()))
            await send(dict(inicio, headers=encabezados))
            await send({"type": "http.response.body", "body": cuerpo, "more_body": False})

        return await self.app(scope, receive, juntar)


class MarcaAmbito:
    """Agrega X-Ambito: 1 a cada respuesta. El Service Worker la usa para distinguir
    una respuesta de la app de la pantalla de espera que muestra Render mientras despierta."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.start":
                mensaje.setdefault("headers", [])
                mensaje["headers"] = list(mensaje["headers"]) + [(b"x-ambito", b"1")]
            await send(mensaje)

        return await self.app(scope, receive, enviar)


def _calentar() -> None:
    """Precalienta (en segundo plano) las lecturas de Neon más usadas: no demora /health ni el arranque."""
    try:
        from dotenv import load_dotenv

        load_dotenv(CARPETA / ".env")  # app.py todavía no corrió: se carga igual que allá
        import momentos_entrevista as me

        if not me.usa_base_de_datos():
            return
        me.leer_reglas()
        try:  # reglas de los analistas (Audio y Editorial); no se importa google-genai
            import memoria_ia

            memoria_ia.leer_reglas("audio")
            memoria_ia.leer_reglas("editorial")
        except Exception as error:
            print(f"precalentado de reglas: {type(error).__name__}: {error}")
        from planilla import datos

        datos.leer()
    except Exception as error:
        print(f"precalentado: {type(error).__name__}: {error}")


threading.Thread(target=_calentar, daemon=True, name="calentar").start()


def _agenda_programada() -> None:
    try:
        from services import agenda_editorial

        agenda_editorial.iniciar_programador()  # 00:00, 07:00 y 12:00 ART, más el turno que haya quedado pendiente
    except Exception as error:
        print(f"agenda: no arrancó el programador: {type(error).__name__}: {error}")


_agenda_programada()

app = st.App(
    "app.py",
    routes=[
        Route("/health", health, methods=["GET", "HEAD"]),
        Route("/sw.js", service_worker, methods=["GET"]),
        Route("/ambito/h/{nombre}", herramienta, methods=["GET"]),
        Route("/ambito/a/{tipo}/{nombre}", asset, methods=["GET"]),
        Route("/ambito/agenda/{calendario}.ics", agenda_ics, methods=["GET", "HEAD"]),
        Route("/ambito/api/agenda/cron", agenda_cron, methods=["GET", "POST"]),
        Route("/ambito/enfoques-2027", landing_enfoques, methods=["GET", "HEAD"]),
        Route("/ambito/enfoques-2027/{nombre}", archivo_enfoques, methods=["GET", "HEAD"]),
        Route("/ambito/enfoques-piloto", piloto_enfoques, methods=["GET", "HEAD"]),
        Route("/ambito/enfoques-piloto/", piloto_enfoques, methods=["GET", "HEAD"]),
        Route("/ambito/enfoques-piloto/{ruta:path}", piloto_enfoques, methods=["GET", "HEAD"]),
        Route("/enfoques", enfoques_home, methods=["GET", "HEAD"]),
        Route("/enfoques/", enfoques_home, methods=["GET", "HEAD"]),
        Route("/enfoques/feed.json", enfoques_feed, methods=["GET", "HEAD"]),
        Route("/enfoques/nota/{slug}", enfoques_nota, methods=["GET", "HEAD"]),
        Route("/enfoques/evento/{slug}", enfoques_evento, methods=["GET", "HEAD"]),
        Route("/enfoques/entrevistas", enfoques_entrevistas, methods=["GET", "HEAD"]),
        Route("/enfoques/sitemap.xml", enfoques_sitemap, methods=["GET", "HEAD"]),
        Route("/enfoques/robots.txt", enfoques_robots, methods=["GET", "HEAD"]),
        Route("/enfoques/api/tarjetas", enfoques_tarjeta, methods=["GET"]),
        Route("/enfoques/api/tarjeta/{slug}", enfoques_tarjeta, methods=["GET"]),
        Route("/enfoques/{ruta:path}", enfoques_archivo, methods=["GET", "HEAD"]),
        Route("/ambito/{nombre}", estatico, methods=["GET"]),
        Route("/ambito/api/imagen", imagen, methods=["POST"]),
        Route("/ambito/api/quitar-fondo", quitar_fondo, methods=["POST"]),
        Route("/ambito/api/reglas-imagen", reglas_imagen, methods=["GET", "POST"]),
        Route("/ambito/api/armar-placas", armar_placas, methods=["POST"]),
        Route("/ambito/api/borradores", borradores_api, methods=["GET", "POST", "DELETE"]),
        Route("/ambito/api/plantilla-config", plantilla_config_api, methods=["GET", "POST"]),
        Route("/ambito/api/agenda", agenda_api, methods=["GET", "POST", "DELETE"]),
        Route("/api/metricool/ingestar", metricool_ingestar, methods=["POST"]),
        Route("/api/planilla", planilla, methods=["GET", "PUT"]),
        Route("/api/sesion", guardar_sesion, methods=["POST"]),
        Route("/api/salir", cerrar_sesion, methods=["POST"]),
    ],
    middleware=[Middleware(DominioEnfoques), Middleware(MarcaAmbito), Middleware(PortadaAmbito)],
)
