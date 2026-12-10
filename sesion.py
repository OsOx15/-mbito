"""
Sesión de 24 horas para no pedir la contraseña cada vez.

La cookie `ambito_auth` vale "<email en base64>.<momento>.<firma>": la firma es HMAC-SHA256 de los dos con
SESSION_SECRET (o APP_PASSWORD si no está), así que no se puede inventar sin el secreto y vence sola a las 24 horas. Si cambia APP_PASSWORD,
todas las sesiones abiertas dejan de valer.

La escribe servidor.py (POST /api/sesion, cookie HttpOnly: el código de la página no la puede leer)
y la lee app.py al abrir (st.context.cookies).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time

COOKIE = "ambito_auth"
DURACION = 24 * 60 * 60  # segundos


def _secreto() -> str:
    return os.getenv("SESSION_SECRET", "") or os.getenv("APP_PASSWORD", "")


def _firma(momento: str, quien: str = "") -> str:
    texto = f"sesion:{quien}:{momento}" if quien else f"sesion:{momento}"
    return hmac.new(_secreto().encode(), texto.encode(), hashlib.sha256).hexdigest()


def _cod(email: str) -> str:
    return base64.urlsafe_b64encode(email.encode()).decode().rstrip("=")


def _decod(cod: str) -> str:
    return base64.urlsafe_b64decode(cod + "=" * (-len(cod) % 4)).decode()


def crear(email: str) -> str:
    """Cookie firmada para `email`: "<email en base64>.<momento>.<firma>"."""
    momento, quien = str(int(time.time())), _cod(email)
    return f"{quien}.{momento}.{_firma(momento, quien)}"


def usuario(valor: str | None) -> str | None:
    """El email de la sesión si la firmó esta app hace menos de 24 horas (si no, None)."""
    if not valor or not _secreto() or valor.count(".") != 2:
        return None
    quien, momento, firma = valor.split(".")
    if not momento.isdigit() or not hmac.compare_digest(firma, _firma(momento, quien)):
        return None
    if not -60 <= time.time() - int(momento) < DURACION:
        return None
    try:
        return _decod(quien)
    except (ValueError, UnicodeDecodeError):
        return None


def valida(valor: str | None) -> bool:
    """True si la cookie es una sesión firmada vigente (el permiso del usuario se mira aparte)."""
    return usuario(valor) is not None
