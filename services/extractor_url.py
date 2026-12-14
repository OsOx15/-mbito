"""Extrae una nota publicada desde su link, para el Oráculo: título, volanta, bajada, cuerpo, imagen principal
(og:image) y metadatos. ámbito.com usa su lector propio (sabe de notas restringidas); cualquier otro medio pasa por
un lector genérico (JSON-LD de NewsArticle, etiquetas og y párrafos de <article>).

Seguridad: solo http/https, y el host (y cada redirección) tiene que resolver a direcciones públicas, así nadie
puede usar el servidor para pedir direcciones internas. Timeout de 12 s y tope de 3 MB por página (6 MB la imagen).
"""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
from urllib.parse import urljoin, urlsplit

log = logging.getLogger(__name__)

TIMEOUT = 12
MAX_HTML = 3_000_000
MAX_IMAGEN = 6_000_000
MAX_REDIRECCIONES = 4
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")


class ErrorExtraccion(Exception):
    """Mensaje listo para mostrar."""


def _es_publica(url: str) -> bool:
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        direcciones = {i[4][0] for i in socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))}
    except socket.gaierror:
        return False
    return bool(direcciones) and all(ipaddress.ip_address(d.split("%")[0]).is_global for d in direcciones)


UA_VISTA_PREVIA = "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)"


def _get(url: str, tope: int, ua: str = UA) -> tuple[int, bytes, str, str]:
    """GET con redirecciones validadas de a una. Devuelve (estado, cuerpo, content-type, url final)."""
    import requests

    actual = url
    for _ in range(MAX_REDIRECCIONES + 1):
        if not _es_publica(actual):
            raise ErrorExtraccion("Ese link no apunta a un sitio público.")
        try:
            r = requests.get(actual, headers={"User-Agent": ua, "Accept-Language": "es-AR,es;q=0.9,en;q=0.6"},
                             timeout=TIMEOUT, allow_redirects=False, stream=True)
        except requests.RequestException as e:
            raise ErrorExtraccion("No se pudo abrir el link (el sitio no respondió a tiempo).") from e
        try:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                actual = urljoin(actual, r.headers["Location"])
                continue
            cuerpo = b""
            for trozo in r.iter_content(65536):
                cuerpo += trozo
                if len(cuerpo) > tope:
                    raise ErrorExtraccion("La página es demasiado grande para analizarla.")
            return r.status_code, cuerpo, r.headers.get("Content-Type", ""), actual
        except requests.RequestException as e:
            raise ErrorExtraccion("Se cortó la descarga del link.") from e
        finally:
            r.close()
    raise ErrorExtraccion("El link redirige demasiadas veces.")


def _generica(pagina: str, url: str) -> dict:
    from services import ambito_fetcher as af

    nota = {"titulo": "", "volanta": "", "bajada": "", "cuerpo": "", "seccion": "", "fecha": "", "medio": ""}
    art = af._articulo_jsonld(pagina)
    if art:
        nota["titulo"] = af._limpiar(str(art.get("headline") or art.get("name") or ""))
        nota["bajada"] = af._limpiar(str(art.get("description") or ""))
        nota["cuerpo"] = af._limpiar(str(art.get("articleBody") or ""), parrafos=True)
        seccion = art.get("articleSection") or ""
        nota["seccion"] = af._limpiar(", ".join(seccion) if isinstance(seccion, list) else str(seccion))
        nota["fecha"] = str(art.get("datePublished") or "").strip()
    nota["titulo"] = nota["titulo"] or af._meta(pagina, "og:title") or af._limpiar(
        (re.search(r"<title[^>]*>(.*?)</title>", pagina, re.I | re.S) or [None, ""])[1])
    nota["bajada"] = nota["bajada"] or af._meta(pagina, "og:description") or af._meta(pagina, "description")
    nota["seccion"] = nota["seccion"] or af._meta(pagina, "article:section")
    nota["fecha"] = nota["fecha"] or af._meta(pagina, "article:published_time")
    nota["medio"] = af._meta(pagina, "og:site_name") or (urlsplit(url).hostname or "").removeprefix("www.")
    if len(nota["cuerpo"]) < 400:  # sin articleBody: párrafos de <article> (o de toda la página)
        sin_ruido = re.sub(r"<(script|style|nav|header|footer|aside|form)\b.*?</\1>", " ", pagina, flags=re.I | re.S)
        bloques = re.findall(r"<article\b[^>]*>(.*?)</article>", sin_ruido, re.I | re.S) or [sin_ruido]
        parrafos = []
        for b in bloques:
            for p in re.findall(r"<p\b[^>]*>(.*?)</p>", b, re.I | re.S):
                t = af._limpiar(p)
                if len(t) >= 40 and t not in parrafos:
                    parrafos.append(t)
        if sum(map(len, parrafos)) > len(nota["cuerpo"]):
            nota["cuerpo"] = "\n\n".join(parrafos)
    return nota


# ---------------------------------------------------------------- redes sociales

REDES = {  # host -> (nombre, patrón de ruta que es una publicación)
    "instagram.com": ("Instagram", r"^/(?:[^/]+/)?(?:p|reel|reels|tv)/[\w-]+"),
    "tiktok.com": ("TikTok", r"^/@[^/]+/(?:video|photo)/\d+|^/t/\w+|^/v/\d+"),
    "vm.tiktok.com": ("TikTok", r"^/\w+"),
    "x.com": ("X", r"^/[^/]+/status/\d+"),
    "twitter.com": ("X", r"^/[^/]+/status/\d+"),
    "youtube.com": ("YouTube", r"^/(?:watch|shorts/|live/)"),
    "youtu.be": ("YouTube", r"^/[\w-]{6,}"),
}
OEMBED = {
    "YouTube": "https://www.youtube.com/oembed?format=json&url={}",
    "TikTok": "https://www.tiktok.com/oembed?url={}",
    "X": "https://publish.twitter.com/oembed?omit_script=1&dnt=1&url={}",
}


def red_social(url: str) -> str:
    """Nombre de la red si el link es una publicación de Instagram, TikTok, X o YouTube; si no, «»."""
    p = urlsplit(url if re.match(r"^https?://", url or "", re.I) else "https://" + (url or ""))
    host = (p.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    for dominio, (nombre, ruta) in REDES.items():
        if (host == dominio or host.endswith("." + dominio)) and re.search(ruta, p.path or "/"):
            return nombre
    return ""


def _json(url: str) -> dict:
    import json

    estado, cuerpo, _, _ = _get(url, 400_000)
    if estado >= 400:
        return {}
    try:
        datos = json.loads(cuerpo.decode("utf-8", errors="replace"))
        return datos if isinstance(datos, dict) else {}
    except ValueError:
        return {}


def _extraer_red(url: str, red: str) -> dict:
    """Copy e imagen de portada de una publicación: primero el oEmbed público de la red, después las etiquetas
    og/twitter de la página pedida como vista previa social. Sin datos públicos (muro de login) -> ErrorExtraccion."""
    from services import ambito_fetcher as af
    from urllib.parse import quote

    titulo = copy = autor = imagen_url = ""
    if red in OEMBED:
        try:
            o = _json(OEMBED[red].format(quote(url, safe="")))
        except ErrorExtraccion:
            o = {}
        autor = af._limpiar(str(o.get("author_name") or ""))
        imagen_url = str(o.get("thumbnail_url") or "")
        if red == "X" and o.get("html"):  # el texto del posteo viene en el <p> del blockquote
            m = re.search(r"<p\b[^>]*>(.*?)</p>", o["html"], re.I | re.S)
            copy = af._limpiar(re.sub(r"<br\s*/?>", "\n", m.group(1))) if m else ""
        else:
            copy = af._limpiar(str(o.get("title") or ""))
    try:
        estado, cuerpo, tipo, final = _get(url, MAX_HTML, ua=UA_VISTA_PREVIA)
        pagina = cuerpo.decode("utf-8", errors="replace") if estado < 400 and "html" in tipo.lower() else ""
    except ErrorExtraccion:
        pagina = ""
    if pagina:
        titulo = af._meta(pagina, "og:title") or af._meta(pagina, "twitter:title")
        desc = af._meta(pagina, "og:description") or af._meta(pagina, "twitter:description") or af._meta(pagina, "description")
        if len(desc) > len(copy):
            copy = desc
        imagen_url = imagen_url or af._meta(pagina, "og:image") or af._meta(pagina, "twitter:image")
    if red == "Instagram" and copy:  # «123 likes, 4 comments - cuenta on 1 de enero: "copy"» -> solo el copy
        m = re.search(r':\s*["“](.+)["”]\s*\.?\s*$', copy, re.S)
        copy = m.group(1).strip() if m else copy
    genericos = {"instagram", "tiktok - make your day", "x", "youtube", "login • instagram", ""}
    relleno = ("¡entra a tiktok", "entra a tiktok", "mira, sigue y descubre", "mirá, seguí y descubrí", "mira el vídeo completo", "mirá el video", "watch the full video",
               "tiktok - make your day", "log in", "iniciá sesión", "inicia sesión")
    if copy.lower().startswith(relleno):
        copy = ""
    if titulo.lower().startswith(relleno):
        titulo = ""
    if not copy and (red != "YouTube" or not imagen_url):
        raise ErrorExtraccion(f"{red} no muestra esta publicación sin iniciar sesión.")
    if re.search(r"\b(?:en|on) (?:Instagram|TikTok)\s*:", titulo or ""):  # el og:title trae el copy entero
        titulo = ""
    if not titulo or titulo.lower() in genericos:
        primera = re.split(r"(?<=[.!?])\s|\n", copy, maxsplit=1)[0] if copy else ""
        titulo = primera[:110] + ("…" if len(primera) > 110 else "") if primera else f"Publicación de {red}"
    titulo = titulo if len(titulo) <= 140 else titulo[:139] + "…"
    return {"titulo": titulo, "volanta": "", "bajada": "", "cuerpo": copy, "seccion": "", "fecha": "",
            "medio": f"{red}{' · ' + autor if autor else ''}", "url": url,
            "imagen_url": urljoin(url, imagen_url) if imagen_url else "", "restringida": False, "red": red}


def extraer(url: str) -> dict:
    """{titulo, volanta, bajada, cuerpo, seccion, fecha, medio, url, imagen_url, restringida}. Levanta
    ErrorExtraccion con un mensaje para mostrar si no se puede leer."""
    from services import ambito_fetcher as af

    url = (url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    if not urlsplit(url).hostname or "." not in urlsplit(url).hostname:
        raise ErrorExtraccion("Pegá un link completo, por ejemplo https://www.ambito.com/…")
    if red := red_social(url):
        return _extraer_red(url, red)
    estado, cuerpo, tipo, final = _get(url, MAX_HTML)
    if estado in (401, 403, 429, 451):
        raise ErrorExtraccion("El sitio bloquea la lectura automática.")
    if estado >= 400:
        raise ErrorExtraccion(f"El link no abrió (el sitio respondió {estado}).")
    if "html" not in tipo.lower() and not cuerpo.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
        raise ErrorExtraccion("Ese link no es una página web (puede ser un PDF o una imagen).")
    pagina = cuerpo.decode("utf-8", errors="replace")
    restringida = False
    if af.es_url_ambito(final):
        a = af._parsear_nota(pagina, final)
        nota = {k: a.get(k, "") for k in ("titulo", "volanta", "bajada", "cuerpo")}
        nota.update(seccion=a.get("seccion_ambito", ""), fecha=a.get("fecha", ""), medio="Ámbito")
        restringida = a.get("motivo") == "restringida"
    else:
        nota = _generica(pagina, final)
    nota.update(url=final, imagen_url=urljoin(final, af._meta(pagina, "og:image")) if af._meta(pagina, "og:image")
                else "", restringida=restringida or len(nota["cuerpo"]) < 400)
    if not nota["titulo"] or (len(nota["cuerpo"]) < 200 and not restringida):
        raise ErrorExtraccion("No encontré una nota en ese link (parece una portada o una sección).")
    return nota


def imagen(url: str) -> bytes | None:
    """La imagen principal, si se puede bajar; None si no (el análisis sigue sin ella)."""
    if not url:
        return None
    try:
        estado, cuerpo, tipo, _ = _get(url, MAX_IMAGEN, ua=UA_VISTA_PREVIA if "cdn" in url or "fbcdn" in url else UA)
        if estado < 400 and tipo.lower().startswith("image/"):
            return cuerpo
    except ErrorExtraccion as e:
        log.info("extractor_url: sin imagen principal (%s)", e)
    except Exception:  # noqa: BLE001
        log.exception("extractor_url: imagen principal")
    return None
