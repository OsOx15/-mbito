"""Usuarios, aprobación y permisos por sección.

- Con DATABASE_URL (Render): tabla `usuarios_app` en Neon, así los usuarios sobreviven a cada despliegue.
- Sin DATABASE_URL (pruebas locales): archivo resultados/usuarios_local.json (no se sube al repo).

Contraseñas con PBKDF2-SHA256 (240.000 vueltas, sal propia por usuario): nunca se guardan en claro.
Estados: pending (pidió acceso), approved, rejected, suspended. Roles: admin, user.

Administradores iniciales:
- ADMIN_ACCOUNTS="email1:clave1,email2:clave2": cada admin con su propia contraseña. Al arrancar se crean (o se
  vuelven admin aprobados con todos los permisos). La contraseña se aplica cuando la cuenta es nueva o cuando cambia
  la de la variable; si después se cambia desde el Panel Admin, un reinicio no la pisa (se guarda una huella,
  con hash, de la última contraseña de la variable que se aplicó).
- Si ADMIN_ACCOUNTS no está: ADMIN_EMAILS (separados por coma) con ADMIN_DEFAULT_PASSWORD, como antes (solo crea
  las cuentas que faltan; no toca contraseñas existentes). Mientras no haya ningún admin aprobado, el acceso viejo con la contraseña del equipo (APP_PASSWORD) sigue
andando para no dejar a nadie afuera.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

ARCHIVO_LOCAL = Path(__file__).resolve().parent.parent / "resultados" / "usuarios_local.json"
_candado = threading.Lock()

SECCIONES = {  # clave -> nombre visible
    "audio": "Audiovisual (análisis de audio, recorte, proyectos, media kits)",
    "editorial": "Analista Editorial",
    "contenidos": "Contenidos",
    "presentaciones": "Presentaciones",
    "planillas": "Planillas",
    "cerebro": "Cerebro Editorial",
    "agenda": "Agenda",
    "cms": "CMS · Enfoques",
}
# secciones habilitadas para toda persona aprobada salvo que un admin la apague (permisos["apagadas"])
POR_DEFECTO = ("agenda",)
AREAS = {"audiovisual": "Audiovisual", "redes": "Redes", "redaccion": "Redacción"}
AREAS_REGISTRO = ["Audiovisual", "Redes", "Redacción", "Comercial", "Otra"]
ESTADOS = ("pending", "approved", "rejected", "suspended")
CUENTA_EQUIPO = "equipo"  # sesión del acceso viejo con APP_PASSWORD (solo mientras no hay admins)

_ITERACIONES = 240_000
_EMAIL = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")  # sin comillas ni espacios pegados
_BORDES = " \t\r\n\"'`´“”‘’"  # lo que suele colarse al copiar la variable (comillas, backticks, saltos)

TABLA = """
CREATE TABLE IF NOT EXISTS usuarios_app (
    email       TEXT PRIMARY KEY,
    nombre      TEXT NOT NULL,
    area        TEXT NOT NULL DEFAULT '',
    hash        TEXT NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'pending',
    rol         TEXT NOT NULL DEFAULT 'user',
    permisos    JSONB NOT NULL DEFAULT '{}'::jsonb,
    semilla     TEXT NOT NULL DEFAULT '',
    creado      TIMESTAMPTZ NOT NULL DEFAULT now(),
    actualizado TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""


# ---------------------------------------------------------------- contraseñas

def hashear(clave: str) -> str:
    sal = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), bytes.fromhex(sal), _ITERACIONES)
    return f"pbkdf2_sha256${_ITERACIONES}${sal}${dk.hex()}"


def verificar(clave: str, guardado: str) -> bool:
    try:
        _, vueltas, sal, dk = guardado.split("$")
        prueba = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), bytes.fromhex(sal), int(vueltas))
        return hmac.compare_digest(prueba.hex(), dk)
    except (ValueError, AttributeError):
        return False


def normalizar(email: str) -> str:
    return (email or "").strip(_BORDES).lower()


def permisos_completos() -> dict:
    return {"secciones": list(SECCIONES), "areas": ["todas"]}


def permisos_iniciales(area: str) -> dict:
    """Lo que se propone al aprobar: Contenidos y Planillas, con la sub-área de quien pidió acceso."""
    clave = {"Audiovisual": "audiovisual", "Redes": "redes", "Redacción": "redaccion"}.get(area)
    return {"secciones": ["contenidos", "planillas"], "areas": [clave] if clave else ["todas"]}


# ---------------------------------------------------------------- almacenamiento

def _base():
    import momentos_entrevista as me

    return me if me.usa_base_de_datos() else None


_tabla_ok = False


def _con_tabla(trabajo):
    me = _base()

    def _hacer(con):
        global _tabla_ok
        with con.cursor() as cur:
            if not _tabla_ok:
                cur.execute(TABLA)
                cur.execute("ALTER TABLE usuarios_app ADD COLUMN IF NOT EXISTS semilla TEXT NOT NULL DEFAULT ''")
                # presencia (Panel Admin → «Conexión»): columnas nuevas, retrocompatibles; no tocan lo que ya hay
                cur.execute("ALTER TABLE usuarios_app ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMP WITH TIME ZONE")
                cur.execute("ALTER TABLE usuarios_app ADD COLUMN IF NOT EXISTS is_online BOOLEAN DEFAULT FALSE")
                _tabla_ok = True
            return trabajo(cur)

    return me.con_reintento(_hacer)


def _local_leer() -> dict:
    if not ARCHIVO_LOCAL.exists():
        return {}
    return json.loads(ARCHIVO_LOCAL.read_text(encoding="utf-8"))


def _local_escribir(d: dict) -> None:
    ARCHIVO_LOCAL.parent.mkdir(exist_ok=True)
    tmp = ARCHIVO_LOCAL.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(ARCHIVO_LOCAL)


_COLS = ("email", "nombre", "area", "hash", "estado", "rol", "permisos", "creado", "semilla")


def _fila(f) -> dict:
    u = dict(zip(_COLS, f))
    u["creado"] = str(u["creado"])[:16]
    if not isinstance(u["permisos"], dict):
        u["permisos"] = {}
    u["semilla"] = u.get("semilla") or ""
    return u


def listar() -> list[dict]:
    """Todos los usuarios (sin el hash), los pendientes primero."""
    if _base() is None:
        with _candado:
            usuarios = list(_local_leer().values())
    else:
        usuarios = _con_tabla(lambda cur: (cur.execute(f"SELECT {', '.join(_COLS)} FROM usuarios_app"),
                                           [_fila(f) for f in cur.fetchall()])[1])
    orden = {"pending": 0, "approved": 1, "suspended": 2, "rejected": 3}
    usuarios.sort(key=lambda u: (orden.get(u["estado"], 9), u["nombre"].lower()))
    return [{k: v for k, v in u.items() if k not in ("hash", "semilla")} for u in usuarios]


def obtener(email: str) -> dict | None:
    email = normalizar(email)
    if _base() is None:
        with _candado:
            u = _local_leer().get(email)
            return dict(u) if u else None

    def _leer(cur):
        cur.execute(f"SELECT {', '.join(_COLS)} FROM usuarios_app WHERE email = %s", (email,))
        f = cur.fetchone()
        return _fila(f) if f else None

    return _con_tabla(_leer)


def _guardar(u: dict, solo_si_nuevo: bool = False) -> bool:
    """Crea o actualiza. Con solo_si_nuevo devuelve False si el email ya existía."""
    if _base() is None:
        with _candado:
            d = _local_leer()
            if solo_si_nuevo and u["email"] in d:
                return False
            d[u["email"]] = u
            _local_escribir(d)
            _cache_borrar(u["email"])
            return True
    from psycopg2.extras import Json

    def _escribir(cur):
        if solo_si_nuevo:
            cur.execute("INSERT INTO usuarios_app (email, nombre, area, hash, estado, rol, permisos, semilla) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (email) DO NOTHING",
                        (u["email"], u["nombre"], u["area"], u["hash"], u["estado"], u["rol"], Json(u["permisos"]),
                         u.get("semilla", "")))
            return cur.rowcount == 1
        cur.execute("INSERT INTO usuarios_app (email, nombre, area, hash, estado, rol, permisos, semilla) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (email) DO UPDATE SET nombre = EXCLUDED.nombre, "
                    "area = EXCLUDED.area, hash = EXCLUDED.hash, estado = EXCLUDED.estado, rol = EXCLUDED.rol, "
                    "permisos = EXCLUDED.permisos, semilla = EXCLUDED.semilla, actualizado = now()",
                    (u["email"], u["nombre"], u["area"], u["hash"], u["estado"], u["rol"], Json(u["permisos"]),
                     u.get("semilla", "")))
        return True

    ok = _con_tabla(_escribir)
    _cache_borrar(u["email"])
    return ok


# ---------------------------------------------------------------- caché corta (el servidor consulta en cada pedido)

_cache: dict[str, tuple[float, dict | None]] = {}
_TTL = 30.0


def _cache_borrar(email: str) -> None:
    _cache.pop(email, None)


def usuario_activo(email: str) -> dict | None:
    """El usuario si está aprobado (con caché de 30 s). La cuenta del equipo vale solo mientras no hay admins."""
    email = normalizar(email)
    if email == CUENTA_EQUIPO:
        return cuenta_equipo() if modo_equipo() else None
    ahora = time.monotonic()
    guardado = _cache.get(email)
    if guardado and ahora < guardado[0]:
        u = guardado[1]
    else:
        try:
            u = obtener(email)
        except Exception:  # sin base un momento: no se deja entrar
            return None
        _cache[email] = (ahora + _TTL, u)
    return u if u and u["estado"] == "approved" else None


def cuenta_equipo() -> dict:
    return {"email": CUENTA_EQUIPO, "nombre": "Equipo", "area": "", "estado": "approved", "rol": "admin",
            "permisos": permisos_completos(), "creado": ""}


# ---------------------------------------------------------------- administradores iniciales

def cuentas_admin() -> list[tuple[str, str]]:
    """(email, contraseña) de cada admin inicial: ADMIN_ACCOUNTS o, si no está, ADMIN_EMAILS + ADMIN_DEFAULT_PASSWORD.

    ADMIN_ACCOUNTS = "email1:clave1,email2:clave2" (la contraseña va después del primer «:», así puede tener «:»;
    no puede tener comas). Las entradas mal escritas se ignoran (y se avisa en el registro, sin mostrar claves).
    """
    crudo = _variable("ADMIN_ACCOUNTS")
    if not crudo:
        clave = _variable("ADMIN_DEFAULT_PASSWORD")
        return [(normalizar(e), clave) for e in re.split(r"[,;\n]", _variable("ADMIN_EMAILS"))
                if _EMAIL.match(normalizar(e))]
    cuentas = {}
    for i, par in enumerate(p for p in re.split(r"[,;\n]", crudo) if p.strip(_BORDES)):
        email, sep, clave = par.strip(_BORDES).partition(":")
        email, clave = normalizar(email), clave.strip(_BORDES)
        motivo = ("falta el «:» entre email y clave" if not sep else "el email no es válido" if not _EMAIL.match(email)
                  else "la clave tiene menos de 8 caracteres" if len(clave) < 8 else "")
        if motivo:
            print(f"usuarios: ADMIN_ACCOUNTS, entrada {i + 1} ignorada: {motivo}")
            DIAGNOSTICO["ignoradas"] = DIAGNOSTICO.get("ignoradas", 0) + 1
            continue
        cuentas[email] = clave
    return list(cuentas.items())


def _variable(nombre: str) -> str:
    """Variable de entorno sin espacios, saltos ni comillas pegadas en los bordes (ni «NOMBRE=» copiado de más)."""
    v = os.getenv(nombre, "").strip(_BORDES)
    if v.upper().startswith(nombre + "="):
        v = v[len(nombre) + 1:].strip(_BORDES)
    return v


def donde_se_guarda() -> str:
    if _base() is not None:
        return "base Neon (DATABASE_URL), tabla usuarios_app"
    return f"archivo {ARCHIVO_LOCAL}"


def admins_configurados() -> list[str]:
    return [e for e, _ in cuentas_admin()]


_admins_listos = {"hecho": False, "hay": False, "hasta": 0.0}
DIAGNOSTICO = {"variable": "", "leidas": 0, "ignoradas": 0, "guardadas": 0, "error": ""}  # sin claves: para la pantalla


def diagnostico() -> str:
    """Una línea para la pantalla de acceso cuando todavía no hay admins (nunca muestra claves ni emails)."""
    d = DIAGNOSTICO
    if not d["variable"]:
        return ("El servidor no ve ADMIN_ACCOUNTS ni ADMIN_EMAILS: revisá que la variable esté en este servicio de "
                "Render (Environment) y que se haya vuelto a desplegar después de guardarla.")
    if d["error"]:
        return (f"El servidor leyó {d['leidas']} cuenta(s) de {d['variable']}, pero no las pudo guardar "
                f"({d['error']}). Revisá DATABASE_URL.")
    if not d["leidas"]:
        return (f"{d['variable']} está cargada pero ninguna entrada es válida ({d['ignoradas']} ignorada(s)). "
                "Formato: email:clave,email2:clave2 (clave de 8 o más).")
    return f"El servidor leyó {d['leidas']} cuenta(s) de {d['variable']} y guardó {d['guardadas']}."


def asegurar_admins() -> None:
    """Crea o actualiza los admins iniciales (aprobados, rol admin, todo habilitado). Corre una vez por proceso."""
    if _admins_listos["hecho"]:
        return
    individuales = bool(_variable("ADMIN_ACCOUNTS"))
    DIAGNOSTICO.update(ignoradas=0, guardadas=0, error="")
    cuentas = cuentas_admin()
    origen = "ADMIN_ACCOUNTS" if individuales else "ADMIN_EMAILS + ADMIN_DEFAULT_PASSWORD"
    DIAGNOSTICO.update(variable=origen if (individuales or _variable("ADMIN_EMAILS")) else "", leidas=len(cuentas))
    print(f"usuarios: {len(cuentas)} admin(s) leídos de {origen}; se guardan en {donde_se_guarda()}", flush=True)
    if _base() is None and os.getenv("RENDER"):
        print("usuarios: AVISO: falta DATABASE_URL en Render; las cuentas se borran en cada despliegue", flush=True)
    try:
        for email, clave in cuentas:
            _asegurar_uno(email, clave, individuales)
    except Exception as error:
        DIAGNOSTICO["error"] = type(error).__name__
        print(f"usuarios: no se pudieron guardar los admins ({type(error).__name__}: {error})", flush=True)
        raise
    _admins_listos["hecho"] = True


def _asegurar_uno(email: str, clave: str, individuales: bool) -> None:
    if True:
        u = obtener(email)
        if u is None:
            if len(clave) < 8:
                print(f"usuarios: {email}: sin contraseña inicial válida, no se creó", flush=True)
                return  # sin contraseña inicial válida no se puede crear la cuenta
            u = {"email": email, "nombre": email.split("@")[0], "area": "", "hash": hashear(clave),
                 "semilla": hashear(clave), "creado": time.strftime("%Y-%m-%d %H:%M")}
            accion = "creado"
        elif individuales and len(clave) >= 8 and not verificar(clave, u.get("semilla", "")):
            u["hash"] = hashear(clave)  # la contraseña de la variable cambió (o nunca se había aplicado)
            u["semilla"] = hashear(clave)
            accion = "actualizado con la clave de la variable"
        else:
            accion = "ya existía (se mantiene su clave)"
        u.update(estado="approved", rol="admin", permisos=permisos_completos())
        _guardar(u)
        DIAGNOSTICO["guardadas"] += 1
        _admins_listos["hasta"] = 0.0  # modo_equipo vuelve a mirar ya
        print(f"usuarios: {email}: {accion}, admin aprobado", flush=True)


def modo_equipo() -> bool:
    """True mientras no hay ningún admin aprobado: se puede entrar con la contraseña del equipo."""
    ahora = time.monotonic()
    if ahora >= _admins_listos["hasta"]:
        try:
            hay = any(u["rol"] == "admin" and u["estado"] == "approved" for u in listar())
        except Exception:
            hay = False
        _admins_listos.update(hay=hay, hasta=ahora + _TTL)
    return not _admins_listos["hay"] and bool(os.getenv("APP_PASSWORD"))


# ---------------------------------------------------------------- acciones

class ErrorAcceso(Exception):
    """Mensaje para mostrar tal cual en la pantalla de acceso."""


_intentos: dict[str, list[float]] = {}


def _frenar(email: str) -> None:
    ahora = time.time()
    lista = [t for t in _intentos.get(email, []) if ahora - t < 600]
    _intentos[email] = lista
    if len(lista) >= 6:
        raise ErrorAcceso("Demasiados intentos con este email. Esperá 10 minutos y probá de nuevo.")


def registrar(nombre: str, email: str, area: str, clave: str) -> None:
    nombre, email = " ".join((nombre or "").split()), normalizar(email)
    if len(nombre) < 2:
        raise ErrorAcceso("Escribí tu nombre y apellido.")
    if not _EMAIL.match(email) or len(email) > 120:
        raise ErrorAcceso("Revisá el email: no parece válido.")
    if area not in AREAS_REGISTRO:
        raise ErrorAcceso("Elegí tu área.")
    if len(clave) < 8:
        raise ErrorAcceso("La contraseña tiene que tener al menos 8 caracteres.")
    u = {"email": email, "nombre": nombre[:80], "area": area, "hash": hashear(clave), "estado": "pending",
         "rol": "user", "permisos": permisos_iniciales(area), "creado": time.strftime("%Y-%m-%d %H:%M")}
    if not _guardar(u, solo_si_nuevo=True):
        raise ErrorAcceso("Ya hay una cuenta o un pedido con ese email. Si no te acordás la contraseña, "
                          "pedile al administrador que te asigne una nueva.")


def ingresar(email: str, clave: str) -> dict:
    """Devuelve el usuario aprobado o levanta ErrorAcceso con el motivo."""
    email = normalizar(email)
    _frenar(email)
    u = obtener(email) if email else None
    if not u or not (verificar(clave, u.get("hash", "")) or
                     (clave.strip() != clave and verificar(clave.strip(), u.get("hash", "")))):
        _intentos.setdefault(email, []).append(time.time())
        raise ErrorAcceso("El email o la contraseña no son correctos.")
    if u["estado"] == "pending":
        raise ErrorAcceso("Tu cuenta está esperando la aprobación del administrador. Te va a avisar cuando "
                          "esté habilitada.")
    if u["estado"] == "rejected":
        raise ErrorAcceso("El administrador no aprobó este pedido de acceso.")
    if u["estado"] == "suspended":
        raise ErrorAcceso("Tu cuenta está suspendida. Consultá con el administrador.")
    _intentos.pop(email, None)
    return {k: v for k, v in u.items() if k not in ("hash", "semilla")}


def actualizar(email: str, **cambios) -> None:
    """Cambios del Panel Admin: estado, rol, permisos, nombre o nueva contraseña (clave)."""
    u = obtener(email)
    if u is None:
        raise KeyError(email)
    if "clave" in cambios:
        clave = cambios.pop("clave")
        if len(clave) < 8:
            raise ErrorAcceso("La contraseña nueva tiene que tener al menos 8 caracteres.")
        u["hash"] = hashear(clave)
    if "estado" in cambios and cambios["estado"] not in ESTADOS:
        raise ValueError("estado")
    if "rol" in cambios and cambios["rol"] not in ("admin", "user"):
        raise ValueError("rol")
    if "permisos" in cambios:
        p = cambios["permisos"]
        cambios["permisos"] = {"secciones": [s for s in p.get("secciones", []) if s in SECCIONES],
                               "areas": [a for a in p.get("areas", []) if a in AREAS or a == "todas"],
                               "disenadora": bool(p.get("disenadora")),
                               "agenda_manager": bool(p.get("agenda_manager"))}
        if cambios["permisos"]["disenadora"] and "contenidos" not in cambios["permisos"]["secciones"]:
            cambios["permisos"]["secciones"].append("contenidos")  # el Estudio de Plantillas vive en Contenidos
    u.update({k: v for k, v in cambios.items() if k in ("estado", "rol", "permisos", "nombre")})
    _guardar(u)
    _admins_listos["hasta"] = 0.0  # recalcular si hay admins


# ---------------------------------------------------------------- consultas de permisos

def es_disenadora(u: dict | None) -> bool:
    """Puede editar las plantillas oficiales y sus candados: admins y quien tenga el permiso de Diseñadora."""
    if not u:
        return False
    return u.get("rol") == "admin" or bool((u.get("permisos") or {}).get("disenadora"))


def es_agenda_manager(u: dict | None) -> bool:
    """Puede editar, mover, reordenar y eliminar cualquier evento de Agenda: admins y quien tenga el permiso."""
    if not u:
        return False
    return u.get("rol") == "admin" or bool((u.get("permisos") or {}).get("agenda_manager"))


def puede(u: dict | None, seccion: str) -> bool:
    if not u:
        return False
    if u.get("rol") == "admin":
        return True
    if seccion == "admin":
        return False
    p = u.get("permisos") or {}
    if seccion in POR_DEFECTO:
        return seccion not in p.get("apagadas", [])
    return seccion in p.get("secciones", [])


def areas_de(u: dict | None) -> list[str]:
    """Sub-áreas de Planillas habilitadas, en orden fijo."""
    if not u:
        return []
    a = (u.get("permisos") or {}).get("areas", [])
    if u.get("rol") == "admin" or "todas" in a:
        return list(AREAS)
    return [x for x in AREAS if x in a]


# ---------------------------------------------------------------- presencia («En línea / Desconectado»)
PRESENCIA_LOCAL = ARCHIVO_LOCAL.with_name("presencia_local.json")
EN_LINEA_SEG = 5 * 60  # «En línea» si la última actividad fue hace menos de esto


def registrar_actividad_usuario(email: str, online: bool = True) -> None:
    """Marca la actividad de la persona: last_seen_at = ahora e is_online = TRUE. Con online=False (al cerrar
    sesión) solo pone is_online = FALSE y deja la última vez activo. Actualiza únicamente esas dos columnas de su
    propia fila. La cuenta compartida del equipo no se registra."""
    email = normalizar(email)
    if not email or "@" not in email:
        return
    if _base() is None:
        with _candado:
            d = json.loads(PRESENCIA_LOCAL.read_text(encoding="utf-8")) if PRESENCIA_LOCAL.exists() else {}
            r = d.get(email, {})
            if online:
                r["last_seen_at"] = time.time()
            r["is_online"] = online
            d[email] = r
            PRESENCIA_LOCAL.parent.mkdir(exist_ok=True)
            tmp = PRESENCIA_LOCAL.with_suffix(".tmp")
            tmp.write_text(json.dumps(d), encoding="utf-8")
            tmp.replace(PRESENCIA_LOCAL)
        return
    _con_tabla(lambda cur: cur.execute(
        "UPDATE usuarios_app SET last_seen_at = CASE WHEN %s THEN now() ELSE last_seen_at END, is_online = %s "
        "WHERE email = %s", (online, online, email)))


def presencias() -> dict[str, tuple[float | None, bool]]:
    """{email: (última actividad en segundos epoch o None, is_online)} de todos los usuarios."""
    if _base() is None:
        with _candado:
            d = json.loads(PRESENCIA_LOCAL.read_text(encoding="utf-8")) if PRESENCIA_LOCAL.exists() else {}
        return {e: (r.get("last_seen_at"), bool(r.get("is_online"))) for e, r in d.items()}

    def _leer(cur):
        cur.execute("SELECT email, EXTRACT(EPOCH FROM last_seen_at), COALESCE(is_online, FALSE) FROM usuarios_app")
        return {e: (float(t) if t is not None else None, bool(o)) for e, t, o in cur.fetchall()}

    return _con_tabla(_leer)


def conexion(ultima: float | None, online: bool, ahora: float | None = None) -> tuple[bool, str]:
    """(está en línea, texto): «En línea» si is_online y la actividad fue hace < 5 min; si no, «hace 14 min»,
    «hoy 09:30», «ayer 18:05», «12/11 10:20» o «sin registro» (hora de Argentina)."""
    from datetime import datetime, timedelta, timezone

    ahora = ahora or time.time()
    if ultima is None:
        return False, "sin registro"
    if online and ahora - ultima < EN_LINEA_SEG:
        return True, "En línea"
    minutos = int((ahora - ultima) // 60)
    if minutos < 60:
        return False, "hace un momento" if minutos < 1 else f"hace {minutos} min"
    ar = timezone(timedelta(hours=-3))  # Argentina no tiene horario de verano
    t, hoy = datetime.fromtimestamp(ultima, ar), datetime.fromtimestamp(ahora, ar).date()
    if t.date() == hoy:
        return False, f"hoy {t:%H:%M}"
    if t.date() == hoy - timedelta(days=1):
        return False, f"ayer {t:%H:%M}"
    return False, f"{t:%d/%m} {t:%H:%M}"
