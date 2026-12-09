"""
Trae notas de ámbito.com para el Analista Editorial: las últimas del RSS de portada y el texto de una nota por su link.

- Solo habla con ambito.com (y sus subdominios): cualquier otro host se rechaza antes de pedir nada.
- Las redirecciones se siguen a mano (máximo 3) y cada destino se valida de nuevo.
- Cachés livianas: el feed 10 minutos y las notas 1 hora, con pocas entradas. Los fallos de red no se cachean.
- Nada de lo técnico llega a la pantalla: el motivo del fallo es un código corto y el detalle va al registro.

`requests` se importa dentro de las funciones (arranque liviano).
"""
from __future__ import annotations

import html as _html
import ipaddress
import json
import logging
import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit, urlunsplit

import streamlit as st

log = logging.getLogger("ambito.fetcher")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0.0.0 Safari/537.36")
TIMEOUT = 6
MAX_REDIRECCIONES = 3
MAX_BYTES = 3_000_000  # una nota pesa ~130 KB: más que esto no es una nota
RSS_HOME = "https://www.ambito.com/rss/pages/home.xml"
MIN_CUERPO = 600  # menos caracteres que esto = nota incompleta (restringida o cortada)

MOTIVOS = {None, "no_ambito", "no_es_nota", "restringida", "sin_conexion"}


class ErrorDeRed(Exception):
    """No se pudo hablar con ámbito.com (cortes, tiempo agotado, error del servidor)."""


# ---------------------------------------------------------------- URLs

def _normalizar(url: str) -> str:
    """Recorta espacios y, si falta el esquema en un link de ámbito, lo suma. No valida el host."""
    url = (url or "").strip().strip("<>\"'")
    if url and "://" not in url and re.match(r"(?i)^(www\.)?([a-z0-9-]+\.)*ambito\.com(/|$)", url):
        url = "https://" + url
    return url


def es_url_ambito(url: str) -> bool:
    """True solo para http(s)://ambito.com o *.ambito.com: sin credenciales, sin IPs y sin puertos raros."""
    try:
        partes = urlsplit((url or "").strip())
        host = (partes.hostname or "").lower().rstrip(".")
        puerto = partes.port  # puede levantar ValueError
    except ValueError:
        return False
    if partes.scheme not in ("http", "https") or not host:
        return False
    if partes.username is not None or partes.password is not None:
        return False
    if puerto not in (None, 80, 443):
        return False
    try:
        ipaddress.ip_address(host)
        return False  # una IP nunca es ámbito
    except ValueError:
        pass
    if not re.fullmatch(r"[a-z0-9.-]+", host):
        return False
    return host == "ambito.com" or host.endswith(".ambito.com")


def _pedir(url: str) -> tuple[int, bytes]:
    """GET con redirecciones manuales validadas. Devuelve (estado, cuerpo). Levanta ErrorDeRed si la red falla
    o si una redirección sale de ámbito.com."""
    import requests

    actual = url
    for _ in range(MAX_REDIRECCIONES + 1):
        if not es_url_ambito(actual):
            raise ErrorDeRed(f"destino fuera de ámbito.com: {actual[:80]}")
        try:
            r = requests.get(actual, headers={"User-Agent": UA, "Accept-Language": "es-AR,es;q=0.9"},
                                         timeout=TIMEOUT, allow_redirects=False, stream=True)
        except requests.RequestException as e:
            raise ErrorDeRed(str(e)) from e
        try:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                actual = urljoin(actual, r.headers["Location"])
                continue
            cuerpo = b""
            for trozo in r.iter_content(65536):
                cuerpo += trozo
                if len(cuerpo) > MAX_BYTES:
                    raise ErrorDeRed("respuesta demasiado grande")
            return r.status_code, cuerpo
        except requests.RequestException as e:
            raise ErrorDeRed(str(e)) from e
        finally:
            r.close()
    raise ErrorDeRed("demasiadas redirecciones")


# ---------------------------------------------------------------- texto

def _limpiar(texto: str, parrafos: bool = False) -> str:
    """Saca etiquetas y entidades; con parrafos=True conserva los saltos de línea entre párrafos."""
    texto = re.sub(r"(?i)<br\s*/?>|</p\s*>", "\n", texto or "")
    texto = re.sub(r"<[^>]+>", "", texto)
    texto = _html.unescape(texto).replace("\xa0", " ")
    if parrafos:
        lineas = [" ".join(l.split()) for l in texto.splitlines()]
        return re.sub(r"\n{3,}", "\n\n", "\n".join(lineas)).strip()
    return " ".join(texto.split())


def _meta(pagina: str, propiedad: str) -> str:
    for m in re.finditer(r"<meta\b[^>]*>", pagina, re.I):
        tag = m.group(0)
        if re.search(rf'(?:property|name)\s*=\s*["\']{re.escape(propiedad)}["\']', tag, re.I):
            c = re.search(r'content\s*=\s*"([^"]*)"|content\s*=\s*\'([^\']*)\'', tag, re.I)
            if c:
                return _limpiar(c.group(1) if c.group(1) is not None else c.group(2))
    return ""


def _articulo_jsonld(pagina: str) -> dict | None:
    """El objeto NewsArticle de los <script type="application/ld+json"> (suelto, en lista o en @graph)."""
    for m in re.finditer(r'<script[^>]+type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>', pagina,
                         re.I | re.S):
        try:
            datos = json.loads(m.group(1).strip(), strict=False)
        except ValueError:
            continue
        pila = [datos]
        while pila:
            o = pila.pop(0)
            if isinstance(o, list):
                pila.extend(o)
            elif isinstance(o, dict):
                tipo = o.get("@type")
                tipos = tipo if isinstance(tipo, list) else [tipo]
                if any(isinstance(t, str) and t.endswith("Article") for t in tipos):
                    return o
                if isinstance(o.get("@graph"), list):
                    pila.extend(o["@graph"])
    return None


def _volanta(pagina: str, seccion: str) -> str:
    """El primer tema de la nota que no sea la marca ni la sección (ej.: «Javier Milei»). Vacío si no aparece."""
    marca = {"ambito", "ámbito", "ambito.com", "ámbito.com"}
    for m in re.finditer(r'class\s*=\s*"[^"]*news-headline__topic-link[^"]*"[^>]*>(.*?)</a>', pagina, re.I | re.S):
        tema = _limpiar(m.group(1))
        if tema and tema.lower() not in marca and tema.lower() != (seccion or "").lower():
            return tema
    return ""


def _parsear_nota(pagina: str, url: str) -> dict:
    """Arma el dict de la nota desde el HTML. motivo: None, «no_es_nota» o «restringida»."""
    nota = {"ok": False, "motivo": "no_es_nota", "titulo": "", "volanta": "", "bajada": "", "cuerpo": "",
            "seccion": "", "seccion_ambito": "", "fecha": "", "url": url, "completa": False}
    art = _articulo_jsonld(pagina)
    libre = True
    if art:
        nota["titulo"] = _limpiar(str(art.get("headline") or art.get("name") or ""))
        nota["bajada"] = _limpiar(str(art.get("description") or ""))
        nota["cuerpo"] = _limpiar(str(art.get("articleBody") or ""), parrafos=True)
        nota["seccion_ambito"] = _limpiar(str(art.get("articleSection") or ""))
        nota["fecha"] = str(art.get("datePublished") or "").strip()
        gratis = art.get("isAccessibleForFree")
        libre = not (gratis is False or str(gratis).strip().lower() == "false")
    if not nota["titulo"]:  # respaldo: etiquetas og y párrafos del cuerpo
        nota["titulo"] = _meta(pagina, "og:title")
        nota["bajada"] = nota["bajada"] or _meta(pagina, "og:description")
    if not nota["cuerpo"]:
        parrafos = []
        for bloque in re.findall(r'<article\b[^>]*class\s*=\s*"[^"]*article-body[^"]*"[^>]*>(.*?)</article>',
                                 pagina, re.I | re.S):
            for p in re.findall(r"<p\b[^>]*>(.*?)</p>", bloque, re.I | re.S):
                t = _limpiar(p)
                if t:
                    parrafos.append(t)
        nota["cuerpo"] = "\n\n".join(parrafos)
    if not nota["bajada"]:
        r = re.search(r'class\s*=\s*"[^"]*news-headline__article-summary[^"]*"[^>]*>(.*?)</h2>', pagina, re.I | re.S)
        nota["bajada"] = _limpiar(r.group(1)) if r else ""
    if not nota["titulo"] or not (art or nota["cuerpo"]):
        return nota  # ni NewsArticle ni cuerpo de nota: es una portada, una sección o una página de error
    nota["seccion"] = nota["seccion_ambito"]
    nota["volanta"] = _volanta(pagina, nota["seccion_ambito"])
    nota["completa"] = libre and len(nota["cuerpo"]) >= MIN_CUERPO
    nota["ok"] = nota["completa"]
    nota["motivo"] = None if nota["completa"] else "restringida"
    return nota


# ---------------------------------------------------------------- nota

@st.cache_data(ttl=3600, show_spinner=False, max_entries=24)
def _nota_cacheada(url: str) -> dict:
    """Pide y parsea la nota. Si la red falla levanta ErrorDeRed: Streamlit no cachea las excepciones."""
    estado, cuerpo = _pedir(url)
    if estado in (404, 410):
        return _parsear_vacia(url)
    if estado >= 400:
        raise ErrorDeRed(f"estado {estado}")
    return _parsear_nota(cuerpo.decode("utf-8", errors="replace"), url)


def _parsear_vacia(url: str) -> dict:
    return {"ok": False, "motivo": "no_es_nota", "titulo": "", "volanta": "", "bajada": "", "cuerpo": "",
            "seccion": "", "seccion_ambito": "", "fecha": "", "url": url, "completa": False}


def fetch_nota_ambito(url: str) -> dict:
    """La nota de un link de ámbito.com: {ok, motivo, titulo, volanta, bajada, cuerpo, seccion, seccion_ambito,
    fecha (ISO), url, completa}. motivo: None, «no_ambito», «no_es_nota», «restringida» o «sin_conexion».
    Con «restringida» vienen igual los campos que se pudieron extraer."""
    url = _normalizar(url)
    if not es_url_ambito(url):
        return {**_parsear_vacia(url), "motivo": "no_ambito"}
    partes = urlsplit(url)
    url = urlunsplit((partes.scheme, partes.netloc, partes.path, partes.query, ""))  # sin #ancla: misma clave de caché
    try:
        return dict(_nota_cacheada(url))
    except ErrorDeRed as e:
        log.warning("fetch_nota_ambito: sin conexión (%s)", e)
        return {**_parsear_vacia(url), "motivo": "sin_conexion"}
    except Exception:
        log.exception("fetch_nota_ambito: error inesperado")
        return {**_parsear_vacia(url), "motivo": "no_es_nota"}


# ---------------------------------------------------------------- feed

def _fecha_y_hora(texto: str) -> tuple[str, str]:
    """pubDate RFC 822 -> (fecha ISO con zona, «hh:mm»). Vacíos si no se puede leer."""
    try:
        dt = parsedate_to_datetime((texto or "").strip())
    except (TypeError, ValueError):
        return "", ""
    return dt.isoformat(), dt.strftime("%H:%M")


def _parsear_rss(contenido: bytes, n: int) -> list[dict]:
    raiz = ET.fromstring(contenido)
    salida = []
    for item in raiz.iter("item"):
        url = (item.findtext("link") or "").strip()
        titulo = _limpiar(item.findtext("title") or "")
        if not titulo or not es_url_ambito(url):
            continue
        seccion = _limpiar(item.findtext("category") or "")
        fecha, hora = _fecha_y_hora(item.findtext("pubDate") or "")
        salida.append({"titulo": titulo, "url": url, "seccion_ambito": seccion, "seccion": seccion, "fecha": fecha,
                       "hora": hora, "bajada": _limpiar(item.findtext("description") or "")})
    # La portada viene en orden editorial: para «últimas notas» ordenamos por publicación, la más nueva primero.
    salida.sort(key=lambda x: x["fecha"] or "", reverse=True)
    return salida[:n]


@st.cache_data(ttl=600, show_spinner=False, max_entries=2)
def _feed_cacheado(n: int) -> list[dict]:
    estado, cuerpo = _pedir(RSS_HOME)
    if estado >= 400:
        raise ErrorDeRed(f"estado {estado}")
    return _parsear_rss(cuerpo, n)


def fetch_ultimas_ambito(n: int = 20) -> list[dict]:
    """Las últimas notas de la portada de ámbito.com: [{titulo, url, seccion_ambito, seccion, fecha, hora, bajada}].
    Si falla (red, XML roto) devuelve [] y lo deja en el registro; ese fallo no se cachea."""
    try:
        return list(_feed_cacheado(n))
    except Exception as e:
        log.warning("fetch_ultimas_ambito: no se pudo traer el feed (%s)", e)
        return []


def limpiar_cache_feed() -> None:
    _feed_cacheado.clear()


# ---------------------------------------------------------------- sección de ámbito -> temática de General redes

def _clave(texto: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFD", (texto or "").strip().lower())
    return " ".join("".join(c for c in t if unicodedata.category(c) != "Mn").split())


SECCION_A_REDES = {
    "economia": "Economía", "finanzas": "Economía", "negocios": "Economía", "agro": "Economía",
    "politica": "Política", "mundo": "Mundo",
    "tu bolsillo": "Tu bolsillo", "mis finanzas": "Tu bolsillo", "tecnologia del consumo": "Tu bolsillo",
    "espectaculos": "Cultura", "cultura": "Cultura", "lifestyle": "Cultura", "deportes": "Cultura",
    "nacional": None, "informacion general": None, "opiniones": None,
}


def tema_redes(seccion_ambito: str) -> str | None:
    """La temática de General redes que le corresponde a una sección de ámbito.com (None = sin preselección)."""
    return SECCION_A_REDES.get(_clave(seccion_ambito))
