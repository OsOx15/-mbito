"""
Servidor de la app (lo que corre Render): la app de Streamlit (app.py) más unas rutas livianas.

- GET /health        responde {"status": "ok"} al instante, sin base de datos ni librerías pesadas
                     (para el monitor de uptime que la mantiene despierta).
- GET /sw.js         Service Worker: guarda la pantalla de carga de Ámbito y la muestra si el
                     servidor está despertando, en vez de la pantalla genérica de Render.
- GET /ambito/...    pantalla de carga, logo e íconos, con caché larga en el navegador.

Se arranca con:  streamlit run servidor.py --server.port $PORT --server.address 0.0.0.0
(Streamlit detecta el objeto `app` y lo sirve; app.py sigue funcionando solo con `streamlit run app.py`).
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st
from starlette.middleware import Middleware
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
    ],
    middleware=[Middleware(MarcaAmbito)],
)
