"""
Servidor de la app (lo que corre Render): la app de Streamlit (app.py) más unas rutas livianas.

- GET /health        responde {"status": "ok"} al instante, sin base de datos ni librerías pesadas
                     (para el monitor de uptime que la mantiene despierta).
- GET /sw.js         Service Worker: guarda la pantalla de carga de Ámbito y la muestra si el
                     servidor está despertando, en vez de la pantalla genérica de Render.
- GET /ambito/...    pantalla de carga, logo e íconos, con caché larga en el navegador.
- GET/PUT /api/planilla  la planilla compartida del equipo (base de datos). Pide la clave que la
                     app pone en la planilla solo después de entrar con la contraseña.

Se arranca con:  streamlit run servidor.py --server.port $PORT --server.address 0.0.0.0
(Streamlit detecta el objeto `app` y lo sirve; app.py sigue funcionando solo con `streamlit run app.py`).
"""
from __future__ import annotations

import hmac
import json
from pathlib import Path

import streamlit as st
from starlette.middleware import Middleware
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

CARPETA = Path(__file__).resolve().parent
ESTATICOS = CARPETA / "estaticos"
UN_DIA = 86400
SEMANA = 7 * UN_DIA

# lo que la pantalla de carga puede pedir; nada más se sirve desde /ambito/
ARCHIVOS = {"cargando.html": 0, "logo.png": SEMANA, "favicon.png": SEMANA, "icono_192.png": SEMANA}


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
    return FileResponse(ESTATICOS / nombre, headers={"Cache-Control": cache})


MAXIMO_PLANILLA = 2_000_000  # bytes: la pauta entera pesa unos pocos KB


def _autorizado(request) -> bool:
    from planilla.datos import clave_planilla

    esperada = clave_planilla()
    return bool(esperada) and hmac.compare_digest(request.headers.get("x-clave", ""), esperada)


async def planilla(request):
    from planilla import datos  # recién cuando se usa

    sin_cache = {"Cache-Control": "no-store"}
    if not _autorizado(request):
        return JSONResponse({"error": "sin permiso"}, status_code=403, headers=sin_cache)
    try:
        if request.method == "GET":
            version, contenido = await run_in_threadpool(datos.leer)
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


app = st.App(
    "app.py",
    routes=[
        Route("/health", health, methods=["GET", "HEAD"]),
        Route("/sw.js", service_worker, methods=["GET"]),
        Route("/ambito/{nombre}", estatico, methods=["GET"]),
        Route("/api/planilla", planilla, methods=["GET", "PUT"]),
    ],
    middleware=[Middleware(MarcaAmbito)],
)
