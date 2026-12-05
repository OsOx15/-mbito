"""
Sesión de 24 horas para no pedir la contraseña cada vez.

La cookie `ambito_auth` vale "<momento>.<firma>": la firma es HMAC-SHA256 del momento con APP_PASSWORD,
así que no se puede inventar sin la contraseña y vence sola a las 24 horas. Si cambia APP_PASSWORD,
todas las sesiones abiertas dejan de valer.

La escribe servidor.py (POST /api/sesion, cookie HttpOnly: el código de la página no la puede leer)
y la lee app.py al abrir (st.context.cookies).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import time

COOKIE = "ambito_auth"
DURACION = 24 * 60 * 60  # segundos


def _firma(momento: str) -> str:
    secreto = os.getenv("APP_PASSWORD", "")
    return hmac.new(secreto.encode(), f"sesion:{momento}".encode(), hashlib.sha256).hexdigest()


def crear() -> str:
    momento = str(int(time.time()))
    return f"{momento}.{_firma(momento)}"


def valida(valor: str | None) -> bool:
    """True si la cookie la firmó esta app hace menos de 24 horas."""
    if not valor or not os.getenv("APP_PASSWORD") or "." not in valor:
        return False
    momento, firma = valor.split(".", 1)
    if not momento.isdigit() or not hmac.compare_digest(firma, _firma(momento)):
        return False
    edad = time.time() - int(momento)
    return -60 <= edad < DURACION
