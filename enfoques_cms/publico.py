"""Sitio público de Enfoques (enfoques.ambito.com): portada, notas, feed, sitemap y tarjetas para ámbito.com.

Resistencia a picos de tráfico:
- Cada respuesta se arma una sola vez por versión del sitio y queda en memoria: los lectores nunca consultan Neon
  (solo se lee la versión, como mucho cada VIGENCIA_S segundos, con una consulta mínima).
- Publicar, despublicar o armar la portada sube la versión: la caché se regenera en la próxima visita.
- Headers HTTP para un CDN delante (Cloudflare): s-maxage + stale-while-revalidate, y ETag por versión (304).

No duplicación: cada nota tiene una sola URL canónica (https://enfoques.ambito.com/nota/<slug>). Si se entra por la
dirección de Render, la página lleva la misma canónica y «noindex», así Google indexa solo el dominio propio.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

from enfoques_cms import datos
from enfoques_cms.storage import url_jpg

PILOTO = datos.RAIZ / "comercial" / "piloto"
BASE = os.getenv("ENFOQUES_BASE_URL", "https://enfoques.ambito.com").rstrip("/")
HOST = os.getenv("ENFOQUES_HOST", "enfoques.ambito.com").lower()
PREFIJO = "/enfoques"  # en la dirección de Render el sitio vive en /enfoques/; en su dominio, en /
VIGENCIA_S = 15
CACHE_HTML = "public, max-age=60, s-maxage=300, stale-while-revalidate=86400"
ZONA = ZoneInfo("America/Argentina/Buenos_Aires")
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]

_cache: dict[tuple, tuple[int, bytes]] = {}
_ver = {"valor": -1, "leida": 0.0}
_candado = threading.Lock()


# ---------------------------------------------------------------- versión y caché
def version_actual() -> int:
    if time.monotonic() - _ver["leida"] > VIGENCIA_S:
        try:
            _ver["valor"] = datos.version()
        except Exception:
            pass  # si Neon no responde, se sigue sirviendo lo último que había en memoria
        _ver["leida"] = time.monotonic()
    return _ver["valor"]


def invalidar() -> None:
    """Para llamar al publicar desde el panel (mismo proceso): la próxima visita ya ve el cambio."""
    _ver["leida"] = 0.0


def en_cache(clave: tuple, armar) -> tuple[bytes | None, int]:
    v = version_actual()
    with _candado:
        hit = _cache.get(clave)
        if hit and hit[0] == v:
            return hit[1], v
    cuerpo = armar()
    if cuerpo is not None:
        with _candado:
            if len(_cache) > 500:  # notas viejas o slugs inexistentes no llenan la memoria
                _cache.clear()
            _cache[clave] = (v, cuerpo)
    return cuerpo, v


def etag(v: int, clave: tuple) -> str:
    return f'W/"enf-{v}-{abs(hash(clave)) % 10**8}"'


# ---------------------------------------------------------------- utilidades
def url_nota(slug: str) -> str:
    return f"{BASE}/nota/{slug}"


def _fecha_larga(iso: str) -> str:
    try:
        d = datetime.fromisoformat(iso).astimezone(ZONA)
        return f"{d.day} de {MESES[d.month - 1]} de {d.year}"
    except (TypeError, ValueError):
        return ""


def _abs(src: str, pref: str) -> str:
    """Las fotos propias del sitio (/enfoques/img/...) se ajustan al prefijo; las del storage van tal cual."""
    if src.startswith(PREFIJO + "/"):
        return pref + src[len(PREFIJO):]
    return src


def _abs_total(src: str) -> str:
    """URL absoluta (Open Graph, sitemap, tarjeta)."""
    if src.startswith(PREFIJO + "/"):
        return BASE + src[len(PREFIJO):]
    return src


def _picture(src: str, alt: str, pref: str, cls: str = "", ancho: int = 1200, alto: int = 675,
             carga: str = "lazy") -> str:
    s = escape(_abs(src, pref))
    alt = escape(alt or "")
    if src.endswith(".webp"):
        return (f'<picture class="{cls}"><source srcset="{s}" type="image/webp">'
                f'<img src="{escape(_abs(url_jpg(src), pref))}" alt="{alt}" loading="{carga}" decoding="async" '
                f'width="{ancho}" height="{alto}"></picture>')
    return (f'<picture class="{cls}"><img src="{s}" alt="{alt}" loading="{carga}" decoding="async" width="{ancho}" '
            f'height="{alto}"></picture>')


def _parrafos(texto: str) -> str:
    """Texto plano: se escapa todo; doble salto = párrafo nuevo, salto simple = <br>."""
    partes = [p.strip() for p in re.split(r"\n\s*\n", texto or "") if p.strip()]
    return "".join(f"<p>{escape(p).replace(chr(10), '<br>')}</p>" for p in partes)


# ---------------------------------------------------------------- videos: YouTube o archivo directo
_YT = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/|v/)|youtu\.be/)([A-Za-z0-9_-]{11})")


def youtube_id(url: str) -> str:
    """El id de 11 caracteres si la URL es de YouTube (watch, youtu.be, shorts, embed o live); si no, ''."""
    m = _YT.search((url or "").strip())
    return m.group(1) if m else ""


def es_short(url: str) -> bool:
    return "/shorts/" in (url or "")


def formato_video(url: str, vertical_por_defecto: bool = True) -> str:
    """9:16 para Shorts y archivos verticales; 16:9 para un video común de YouTube."""
    if youtube_id(url):
        return "9:16" if es_short(url) else "16:9"
    return "9:16" if vertical_por_defecto else "16:9"


def miniatura_youtube(url: str) -> str:
    vid = youtube_id(url)
    return f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg" if vid else ""


def video_html(src: str, poster: str = "", titulo: str = "", pref: str = "", vertical: bool = True) -> str:
    """El único reproductor de Enfoques: iframe de YouTube o <video> para .mp4/.webm/.mov."""
    if not src:
        return ""
    vid = youtube_id(src)
    fmt = formato_video(src, vertical)
    clase = "n-video v916" if fmt == "9:16" else "n-video v169"
    if vid:
        return (f'<div class="{clase}"><iframe src="https://www.youtube.com/embed/{vid}?rel=0&amp;playsinline=1" '
                f'title="{escape(titulo or "Video")}" loading="lazy" referrerpolicy="strict-origin-when-cross-origin" '
                'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
                "allowfullscreen></iframe></div>")
    pst = f' poster="{escape(_abs(poster, pref))}"' if poster else ""
    return (f'<div class="{clase}"><video src="{escape(_abs(src, pref))}" controls playsinline preload="metadata"{pst}>'
            "</video></div>")


# ---------------------------------------------------------------- feed de la portada (lo lee piloto.js)
def _item(n: dict) -> dict:
    fotos = [{"src": n["cover_image_url"], "epigrafe": ""}] + [
        {"src": b["src"], "epigrafe": b.get("epigrafe", "")} for b in n["body_blocks"]
        if b.get("tipo") == "imagen" and b.get("src")]
    it = {"id": f"a{n['id']}", "titulo": n["title"], "volanta": n["kicker"], "bajada": n["subtitle"],
          "fecha": n["published_at"], "imagen_url": n["cover_image_url"], "categoria": n["category"],
          "tipo": n["kind"], "es_destacada": n["featured_slot"] == "destacada", "url": f"nota/{n['slug']}",
          "video_url": n["vertical_video_url"] if n["kind"] == "video" else "",
          "formato": formato_video(n["vertical_video_url"]) if n["kind"] == "video" and n["vertical_video_url"] else "16:9"}
    if not it["imagen_url"] and it["video_url"]:  # un video de YouTube sin foto usa su miniatura
        it["imagen_url"] = miniatura_youtube(it["video_url"])
    if n["featured_slot"] in ("destacada", "carrusel") and len(fotos) > 1:
        it["galeria"] = fotos
    return it


def _capsula(n: dict) -> dict:
    fotos = [{"src": b["src"], "epigrafe": b.get("epigrafe", "")} for b in n["body_blocks"]
             if b.get("tipo") == "imagen" and b.get("src")][:2]
    video = n["vertical_video_url"] or next((b["src"] for b in n["body_blocks"] if b.get("tipo") == "video_vertical"
                                             and b.get("src")), "")
    texto = next((b.get("texto", "") for b in n["body_blocks"] if b.get("tipo") == "parrafo"), "")
    return {"id": f"a{n['id']}", "volanta": n["kicker"], "titulo": n["title"], "bajada": n["subtitle"],
            "texto": texto[:400], "fotos": fotos or [{"src": n["cover_image_url"], "epigrafe": ""}],
            "video": {"src": video, "poster": n["cover_image_url"] or miniatura_youtube(video), "titulo": n["title"],
                      "etiqueta": "Cápsula", "formato": formato_video(video)}}


def feed(pref: str) -> bytes:
    notas = datos.publicadas()
    p = datos.portada()
    por_id = {n["id"]: n for n in notas}
    items = [_item(n) for n in notas]
    for it in items:  # rutas de fotos propias, según el dominio
        it["imagen_url"] = _abs(it["imagen_url"], pref)
        for f in it.get("galeria", []):
            f["src"] = _abs(f["src"], pref)

    def ids(lista):
        return [f"a{i}" for i in (lista or []) if i in por_id]

    destacada = p.get("destacada") if p.get("destacada") in por_id else next(
        (n["id"] for n in notas if n["featured_slot"] == "destacada"), None)
    cap = por_id.get(p.get("capsula"))
    capsula = _capsula(cap) if cap else None
    if capsula:
        capsula["video"]["poster"] = _abs(capsula["video"]["poster"], pref)
        for f in capsula["fotos"]:
            f["src"] = _abs(f["src"], pref)
    try:
        mock = json.loads(datos.MOCK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        mock = {}
    salida = {
        "fuente": {"modo": "cms", "actualizado": datos.ahora(), "version": version_actual()},
        "notas": items,
        "portada": {"destacada": f"a{destacada}" if destacada else None, "laterales": ids(p.get("laterales")),
                    "secundarias": ids(p.get("secundarias")), "videos": ids(p.get("videos")),
                    "ejes": {e: ids((p.get("ejes") or {}).get(e)) for e in datos.EJES}},
        "destacado_vertical": capsula,
        # la agenda 2027 todavía sale de los datos del ciclo; se reemplaza desde la portada cuando se cargue
        "encuentros": p.get("encuentros") or [
            {**e, "relacionadas": []} for e in mock.get("encuentros", [])],
    }
    return json.dumps(salida, ensure_ascii=False, separators=(",", ":")).encode()


# ---------------------------------------------------------------- portada (HTML del piloto, con SEO)
def home(pref: str, indexable: bool) -> bytes:
    html = (PILOTO / "index.html").read_text(encoding="utf-8")
    desc = "Encuentros, entrevistas y coberturas del ciclo Enfoques 2027, una sección de ámbito."
    cab = (f'<link rel="canonical" href="{BASE}/">\n'
           f'<meta property="og:type" content="website">\n<meta property="og:site_name" content="Enfoques · ámbito">\n'
           f'<meta property="og:title" content="Enfoques · ámbito">\n<meta property="og:description" content="{desc}">\n'
           f'<meta property="og:url" content="{BASE}/">\n<meta name="twitter:card" content="summary_large_image">\n'
           f'<link rel="alternate" type="application/json" href="{pref}/feed.json">\n')
    try:
        primera = datos.publicadas()[:1]
    except Exception:
        primera = []
    if primera and primera[0]["cover_image_url"]:
        img = escape(_abs_total(url_jpg(primera[0]["cover_image_url"])))
        cab += f'<meta property="og:image" content="{img}">\n<meta name="twitter:image" content="{img}">\n'
    robots = "index, follow" if indexable else "noindex, nofollow"
    html = html.replace('<meta name="robots" content="noindex, nofollow">', f'<meta name="robots" content="{robots}">')
    html = html.replace("</head>", cab + "</head>", 1)
    html = html.replace('<script src="piloto.js" defer></script>',
                        "<script>window.ENFOQUES_FEED='feed.json';</script>\n"
                        '<script src="piloto.js" defer></script>')
    return html.encode()


# ---------------------------------------------------------------- nota
def _bloque(b: dict, pref: str) -> str:
    t = b.get("tipo")
    if t == "parrafo":
        return _parrafos(b.get("texto", ""))
    if t == "subtitulo":
        return f'<h2 class="n-sub">{escape(b.get("texto", ""))}</h2>' if b.get("texto") else ""
    if t == "imagen" and b.get("src"):
        ep = escape(b.get("epigrafe", ""))
        return (f'<figure class="n-img">{_picture(b["src"], b.get("epigrafe", ""), pref)}'
                + (f"<figcaption>{ep}</figcaption>" if ep else "") + "</figure>")
    if t == "cita" and b.get("texto"):
        autor = escape(b.get("autor", ""))
        return (f'<blockquote class="n-cita"><p>{escape(b["texto"])}</p>'
                + (f"<cite>{autor}</cite>" if autor else "") + "</blockquote>")
    if t == "video_vertical" and b.get("src"):
        ep = escape(b.get("epigrafe", ""))
        return (f'<figure class="n-vertical{" n-ancho" if formato_video(b["src"]) == "16:9" else ""}">'
                + video_html(b["src"], b.get("poster", ""), b.get("epigrafe", ""), pref)
                + (f"<figcaption>{ep}</figcaption>" if ep else "") + "</figure>")
    return ""


def nota(slug: str, pref: str, indexable: bool) -> bytes | None:
    n = datos.por_slug(slug)
    if not n:
        return None
    return nota_html(n, pref, indexable)


def nota_html(n: dict, pref: str, indexable: bool) -> bytes:
    """La página de una nota (publicada o, desde el editor, la vista previa de cómo va a quedar)."""
    canon = url_nota(n["slug"])
    titulo_seo = n["seo_title"] or n["title"]
    desc = n["seo_description"] or n["subtitle"]
    img = _abs_total(url_jpg(n["cover_image_url"] or miniatura_youtube(n["vertical_video_url"])))
    fecha = n["published_at"]
    ld = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": n["title"][:110],
          "description": desc, "image": [img], "datePublished": fecha, "dateModified": n["updated_at"] or fecha,
          "mainEntityOfPage": canon, "articleSection": n["category"],
          "publisher": {"@type": "Organization", "name": "Ámbito", "url": "https://www.ambito.com/"}}
    if n.get("author_name"):
        ld["author"] = {"@type": "Person", "name": n["author_name"]}
    cuerpo = "".join(_bloque(b, pref) for b in n["body_blocks"])
    if n["kind"] == "video" and n["vertical_video_url"]:
        cuerpo = _bloque({"tipo": "video_vertical", "src": n["vertical_video_url"], "poster": n["cover_image_url"]},
                         pref) + cuerpo
    firma = ""
    if n.get("author_name"):
        rol = f' · {escape(n["author_role"])}' if n.get("author_role") else ""
        firma = f'<p class="n-firma">{escape(n["author_name"])}{rol}</p>'
    robots = "index, follow, max-image-preview:large" if indexable else "noindex, nofollow"
    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="{robots}">
<meta name="theme-color" content="#022AAA">
<title>{escape(titulo_seo)} · Enfoques</title>
<meta name="description" content="{escape(desc)}">
<link rel="canonical" href="{escape(canon)}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Enfoques · ámbito">
<meta property="og:title" content="{escape(titulo_seo)}">
<meta property="og:description" content="{escape(desc)}">
<meta property="og:url" content="{escape(canon)}">
<meta property="og:image" content="{escape(img)}">
<meta property="og:image:width" content="1200">
<meta property="og:locale" content="es_AR">
<meta property="article:published_time" content="{escape(fecha)}">
<meta property="article:section" content="{escape(n['category'])}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{escape(titulo_seo)}">
<meta name="twitter:description" content="{escape(desc)}">
<meta name="twitter:image" content="{escape(img)}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Lato:wght@400;700;900&family=Source+Serif+4:ital,wght@0,600;0,700;1,600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{pref}/piloto.css">
<link rel="stylesheet" href="{pref}/nota.css">
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")}</script>
</head>
<body class="pagina-nota">
<a class="saltar" href="#nota">Ir al contenido</a>
<header class="cab">
  <div class="cab-barra">
    <a class="cab-logo" href="{pref}/" aria-label="Enfoques, portada"><img src="{pref}/img/enfoques_blanco.svg" alt="Enfoques" width="243" height="28"></a>
    <a class="ir-ambito" href="https://www.ambito.com/" target="_blank" rel="noopener">Ir a <span class="marca" role="img" aria-label="ámbito"></span></a>
  </div>
</header>
<main id="nota" class="n-envase">
  <article>
    <header class="n-cab">
      <p class="n-ruta"><a href="{pref}/">Enfoques</a>{f' · <span>{escape(n["category"])}</span>' if n["category"] else ""}</p>
      {f'<span class="volanta">{escape(n["kicker"])}</span>' if n["kicker"] else ""}
      <h1 class="tit">{escape(n["title"])}</h1>
      {f'<p class="bajada">{escape(n["subtitle"])}</p>' if n["subtitle"] else ""}
      <p class="n-meta"><time datetime="{escape(fecha)}">{_fecha_larga(fecha)}</time></p>
      {firma}
    </header>
    {"" if n["kind"] == "video" else f'<figure class="n-portada">{_picture(n["cover_image_url"], n["title"], pref, carga="eager")}</figure>'}
    <div class="n-cuerpo">{cuerpo}</div>
    <footer class="n-pie">
      <a class="btn-volver" href="{pref}/">Volver a Enfoques</a>
      <button type="button" class="btn-sec" id="n-compartir" data-url="{escape(canon)}">Compartir</button>
    </footer>
  </article>
</main>
<footer class="pie">
  <div class="envase">
    <img src="{pref}/img/enfoques_azul.png" alt="Enfoques" width="166" height="20" loading="lazy">
    <span>Una sección de <b>ámbito</b> · El valor de la información</span>
  </div>
</footer>
<script>
document.getElementById('n-compartir').addEventListener('click', function () {{
  var u = this.getAttribute('data-url'), t = document.title, b = this;
  if (navigator.share) {{ navigator.share({{ title: t, url: u }}).catch(function () {{}}); return; }}
  if (navigator.clipboard) navigator.clipboard.writeText(u).then(function () {{ b.textContent = 'Enlace copiado'; }});
}});
</script>
</body>
</html>
"""
    return html.encode()


# ---------------------------------------------------------------- sitemap, robots y tarjetas
def sitemap() -> bytes:
    filas = [f"<url><loc>{BASE}/</loc><changefreq>hourly</changefreq><priority>1.0</priority></url>"]
    for n in datos.publicadas():
        mod = n["updated_at"] or n["published_at"]
        img = escape(_abs_total(url_jpg(n["cover_image_url"])))
        filas.append(f"<url><loc>{escape(url_nota(n['slug']))}</loc><lastmod>{escape(mod)}</lastmod>"
                     f"<image:image><image:loc>{img}</image:loc></image:image></url>")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">' + "".join(filas) + "</urlset>\n").encode()


def robots(indexable: bool) -> bytes:
    if not indexable:
        return b"User-agent: *\nDisallow: /\n"
    return f"User-agent: *\nAllow: /\nSitemap: {BASE}/sitemap.xml\n".encode()


def tarjeta_de(n: dict) -> dict:
    return {"titulo": n["title"], "volanta": n["kicker"], "bajada": n["subtitle"],
            "foto": _abs_total(url_jpg(n["cover_image_url"])), "foto_webp": _abs_total(n["cover_image_url"]),
            "url": url_nota(n["slug"]), "categoria": n["category"], "fecha": n["published_at"]}


def tarjeta(slug: str) -> bytes | None:
    n = datos.por_slug(slug)
    return json.dumps(tarjeta_de(n), ensure_ascii=False).encode() if n else None


def tarjetas(cantidad: int = 6) -> bytes:
    return json.dumps({"notas": [tarjeta_de(n) for n in datos.publicadas()[:max(1, min(cantidad, 20))]]},
                      ensure_ascii=False).encode()


def archivo_estatico(nombre: str) -> Path | None:
    """Archivos del piloto (css, js, imágenes): nunca fuera de esa carpeta."""
    raiz = PILOTO.resolve()
    ruta = (raiz / nombre).resolve()
    if raiz not in ruta.parents or not ruta.is_file():
        return None
    return ruta
