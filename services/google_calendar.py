"""Conexión con Google Calendar para la agenda de Audiovisual (Reuniones y Eventos).

Queda apagada hasta que se carguen estas variables en Render (nunca se guardan en el repo):
- GOOGLE_CALENDAR_ID_REUNIONES: id del calendario de reuniones (ej. abc123@group.calendar.google.com o el email del medio).
- GOOGLE_CALENDAR_ID_EVENTOS: id del calendario de eventos.
- GOOGLE_CALENDAR_CREDENCIALES: el JSON de una cuenta de servicio de Google Cloud (el archivo entero, o en base64).
  Cada calendario tiene que estar compartido con el email de esa cuenta de servicio con permiso
  «Hacer cambios en eventos».

Con eso:
- «Enviar a Google Calendar»: cada reunión o evento cargado en la app se crea (o se actualiza) en su calendario.
- «Traer de Google Calendar»: los eventos del calendario (por ejemplo, invitaciones que llegaron al Gmail del medio y
  se aceptaron en ese calendario) se suman a la agenda de la app. No se duplican: se reconocen por su id.
Sin credenciales, todo esto se saltea y la agenda funciona igual (con exportación .ics).
"""
from __future__ import annotations

import base64
import json
import os
import time

import requests

API = "https://www.googleapis.com/calendar/v3"
ALCANCE = ["https://www.googleapis.com/auth/calendar.events"]
VARIABLES = {"reunion": "GOOGLE_CALENDAR_ID_REUNIONES", "evento": "GOOGLE_CALENDAR_ID_EVENTOS"}
VAR_CREDENCIALES = "GOOGLE_CALENDAR_CREDENCIALES"
ZONA = "America/Argentina/Buenos_Aires"
_token = {"valor": "", "hasta": 0.0}


class ErrorCalendario(RuntimeError):
    """Falla de Google Calendar: el mensaje se puede mostrar tal cual (nunca incluye claves)."""


def _credenciales() -> dict | None:
    crudo = os.getenv(VAR_CREDENCIALES, "").strip()
    if not crudo:
        return None
    try:
        return json.loads(crudo)
    except ValueError:
        pass
    try:
        return json.loads(base64.b64decode(crudo).decode("utf-8"))
    except Exception:
        return {"_invalidas": True}


def calendario(tipo: str) -> str:
    return os.getenv(VARIABLES.get(tipo, ""), "").strip()


def estado() -> dict:
    """{'conectado': bool, 'texto': str, 'faltan': [...], 'cuenta': email de la cuenta de servicio o ''}."""
    faltan = [v for v in (*VARIABLES.values(), VAR_CREDENCIALES) if not os.getenv(v, "").strip()]
    cred = _credenciales()
    if cred and cred.get("_invalidas"):
        return {"conectado": False, "texto": "🟡 Las credenciales cargadas no son un JSON válido de cuenta de servicio.",
                "faltan": faltan, "cuenta": ""}
    if cred and not (cred.get("client_email") and cred.get("private_key")):
        return {"conectado": False, "texto": "🟡 El JSON cargado no es de una cuenta de servicio (falta client_email o "
                "private_key).", "faltan": faltan, "cuenta": ""}
    if faltan:
        return {"conectado": False, "texto": "🟡 Pendiente de credenciales", "faltan": faltan,
                "cuenta": (cred or {}).get("client_email", "")}
    return {"conectado": True, "texto": "🟢 Conectado", "faltan": [], "cuenta": cred.get("client_email", "")}


def _acceso() -> str:
    if _token["valor"] and time.time() < _token["hasta"] - 60:
        return _token["valor"]
    cred = _credenciales()
    if not cred or cred.get("_invalidas"):
        raise ErrorCalendario("Falta configurar las credenciales de Google Calendar.")
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    try:
        c = service_account.Credentials.from_service_account_info(cred, scopes=ALCANCE)
        c.refresh(Request())
    except Exception as error:
        print(f"google calendar: token: {type(error).__name__}")
        raise ErrorCalendario("Google no aceptó las credenciales de la cuenta de servicio.") from None
    _token.update(valor=c.token, hasta=time.time() + 3000)
    return c.token


def _pedir(metodo: str, ruta: str, **kw):
    r = requests.request(metodo, API + ruta, headers={"Authorization": f"Bearer {_acceso()}"}, timeout=20, **kw)
    if r.status_code == 404:
        raise ErrorCalendario("Google Calendar no encuentra el calendario o el evento: revisá el id y que esté "
                              "compartido con la cuenta de servicio.")
    if r.status_code == 403:
        raise ErrorCalendario("La cuenta de servicio no tiene permiso en ese calendario: compartilo con "
                              "«Hacer cambios en eventos».")
    if r.status_code >= 400:
        print(f"google calendar: {metodo} {r.status_code}")
        raise ErrorCalendario(f"Google Calendar respondió con un error ({r.status_code}).")
    return r.json() if r.content else {}


def _evento(x: dict) -> dict:
    cuerpo = {"summary": x["titulo"], "location": x.get("lugar", ""),
              "description": "\n".join(t for t in (f"Participantes: {x['participantes']}" if x.get("participantes")
                                                   else "", x.get("notas", "")) if t)}
    if x.get("hora"):
        fin = x.get("hora_fin") or ""
        if not fin or fin <= x["hora"]:
            h, m = map(int, x["hora"].split(":"))
            fin = f"{min(h + 1, 23):02d}:{m:02d}"
        cuerpo["start"] = {"dateTime": f"{x['fecha']}T{x['hora']}:00", "timeZone": ZONA}
        cuerpo["end"] = {"dateTime": f"{x['fecha']}T{fin}:00", "timeZone": ZONA}
    else:
        import datetime as dt

        cuerpo["start"] = {"date": x["fecha"]}  # todo el día: Google toma el fin como día siguiente (exclusivo)
        cuerpo["end"] = {"date": (dt.date.fromisoformat(x["fecha"]) + dt.timedelta(days=1)).isoformat()}
    return cuerpo


def enviar(tipo: str, x: dict) -> str:
    """Crea o actualiza el evento en Google Calendar. Devuelve su id."""
    cal = calendario(tipo)
    if not estado()["conectado"] or not cal:
        raise ErrorCalendario("Google Calendar todavía no está conectado.")
    ruta = f"/calendars/{requests.utils.quote(cal, safe='')}/events"
    if x.get("gcal_id"):
        try:
            return _pedir("PUT", f"{ruta}/{requests.utils.quote(x['gcal_id'], safe='')}", json=_evento(x))["id"]
        except ErrorCalendario:
            pass  # se borró del calendario: se vuelve a crear
    return _pedir("POST", ruta, json=_evento(x))["id"]


def borrar(tipo: str, gcal_id: str) -> None:
    cal = calendario(tipo)
    if not gcal_id or not cal or not estado()["conectado"]:
        return
    try:
        _pedir("DELETE", f"/calendars/{requests.utils.quote(cal, safe='')}/events/{requests.utils.quote(gcal_id, safe='')}")
    except ErrorCalendario:
        pass  # ya no estaba


def traer(tipo: str, dias: int = 120) -> list[dict]:
    """Eventos del calendario desde hoy (−7 días) hasta `dias` adelante, en el formato de la agenda."""
    cal = calendario(tipo)
    if not estado()["conectado"] or not cal:
        raise ErrorCalendario("Google Calendar todavía no está conectado.")
    desde = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() - 7 * 86400))
    hasta = time.strftime("%Y-%m-%dT00:00:00Z", time.gmtime(time.time() + dias * 86400))
    d = _pedir("GET", f"/calendars/{requests.utils.quote(cal, safe='')}/events",
               params={"timeMin": desde, "timeMax": hasta, "singleEvents": "true", "orderBy": "startTime",
                       "maxResults": 250, "timeZone": ZONA})
    salida = []
    for e in d.get("items", []):
        if e.get("status") == "cancelled":
            continue
        ini, fin = e.get("start", {}), e.get("end", {})
        fecha = (ini.get("dateTime") or ini.get("date") or "")[:10]
        if not fecha:
            continue
        hora = ini.get("dateTime", "")[11:16]
        hora_fin = fin.get("dateTime", "")[11:16]
        part = ", ".join(a.get("displayName") or a.get("email", "") for a in e.get("attendees", [])[:20])
        salida.append({"gcal_id": e["id"], "titulo": (e.get("summary") or "(sin título)")[:120], "fecha": fecha,
                       "hora": hora, "hora_fin": hora_fin, "lugar": (e.get("location") or e.get("hangoutLink") or "")[:300],
                       "participantes": part[:400], "notas": (e.get("description") or "")[:2000]})
    return salida
