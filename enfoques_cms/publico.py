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

import base64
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


# ---------------------------------------------------------------- piezas comunes: menú, zócalo, breadcrumbs, tarjeta
AMBITO = "https://www.ambito.com/"
CICLO = "Enfoques 2027"  # el botón principal dice siempre esto
_FLECHA = ('<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.4" '
           'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>')


def _rec(nombre: str) -> str:
    """?v= con la fecha del archivo: al publicar un cambio de diseño, nadie queda con la hoja de estilos vieja."""
    try:
        return f"{nombre}?v={int((PILOTO / nombre).stat().st_mtime)}"
    except OSError:
        return nombre


def _destino(url: str, pref: str) -> tuple[str, str]:
    """(href, atributos): lo de afuera abre en otra pestaña; /evento/x y /nota/x, dentro del sitio."""
    if url.startswith("/") and not url.startswith("//"):
        return escape(pref + (url[len(PREFIJO):] if url.startswith(PREFIJO + "/") else url)), ""
    return escape(url), ' target="_blank" rel="noopener"'


def con_evento(notas: list[dict], eventos: list[dict]) -> list[dict]:
    """Las notas con su evento resuelto. Una clasificación vieja (Energía, Finanzas…) no es un evento: queda vacía."""
    for n in notas:
        ev = datos.evento_por_nombre(n.get("category", ""), eventos)
        n["evento"], n["evento_slug"] = (ev["nombre"], ev["slug"]) if ev else ("", "")
    return notas


def _grupos_menu(sitio: dict, notas: list[dict], pref: str) -> str:
    vivos = {n["evento_slug"] for n in notas if n.get("evento_slug")}
    propios = "".join(f'<li><a href="{escape(pref)}/evento/{escape(x["slug"])}">{escape(x["nombre"])}</a></li>'
                      for x in sitio["eventos"] if x.get("menu", True) and x["slug"] in vivos)
    previos = ""
    for a in sitio["anteriores"]:
        href, extra = _destino(a["url"], pref)
        previos += f'<li><a href="{href}"{extra}>{escape(a["nombre"])}</a></li>'
    return ((f'<div class="ciclo-grupo"><p>Eventos de Enfoques</p><ul>{propios}</ul></div>' if propios else "")
            + (f'<div class="ciclo-grupo"><p>Ediciones anteriores</p><ul>{previos}</ul></div>' if previos else ""))


def menu_ciclo(sitio: dict, notas: list[dict], pref: str) -> str:
    """El botón «Enfoques 2027» y su desplegable. Sin nada para listar, es un link a la portada."""
    grupos = _grupos_menu(sitio, notas, pref)
    if not grupos:
        return f'<div class="ciclo"><a class="ciclo-btn" href="{pref}/">{CICLO}</a></div>'
    return (f'<div class="ciclo" data-ciclo><button type="button" class="ciclo-btn" aria-expanded="false" '
            f'aria-controls="ciclo-menu">{CICLO}{_FLECHA}</button>'
            f'<div class="ciclo-menu" id="ciclo-menu">{grupos}</div></div>')


def _secciones(sitio: dict, notas: list[dict], pref: str, actual: str = "") -> str:
    """La barra de las páginas internas (la portada tiene la suya en index.html, con los mismos accesos)."""
    links = "".join(
        f'<li><a href="{pref}/{h}"{" aria-current=" + chr(34) + "page" + chr(34) if h and h == actual else ""}>{t}</a></li>'
        for h, t in (("", "Inicio"), ("#capsulas", "Cápsulas"), ("entrevistas", "Entrevistas"), ("#agenda", "Agenda 2027")))
    return (f'<nav class="secciones" aria-label="Secciones de Enfoques"><div class="envase sec-fila">'
            f'{menu_ciclo(sitio, notas, pref)}<ul>{links}</ul></div></nav>')


def _luz(color: str) -> float:
    c = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c]
    return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]


def zocalo_html(z: dict, pref: str, siempre: bool = False) -> str:
    """La banda del evento en curso. El color del texto se elige solo para que siempre se lea."""
    if not (z.get("activo") or siempre) or not z.get("nombre"):
        return ""
    color = z["color"] if datos.COLOR_OK.match(z.get("color") or "") else "#022AAA"
    luz = _luz(color)
    claro = z.get("estilo") == "claro"
    sobre = "#FFFFFF" if 1.05 / (luz + .05) >= 4.5 else "#121212"
    acento = color if 1.05 / (luz + .05) >= 4.5 else "#121212"  # sobre blanco, un color muy claro no se lee
    boton = ""
    if z.get("url"):
        href, extra = _destino(z["url"], pref)
        boton = (f'<a class="zoc-btn" href="{href}"{extra}>{escape(z.get("boton") or "Ver el especial")}'
                 '<span aria-hidden="true">→</span></a>')
    baj = f'<span class="zoc-baj">{escape(z["bajada"])}</span>' if z.get("bajada") else ""
    return (f'<aside class="zoc{" zoc-claro" if claro else ""}" aria-label="Evento en curso" '
            f'style="--zc:{color};--zt:{sobre};--za:{acento}"><div class="envase zoc-fila">'
            f'<span class="zoc-etq"><i class="zoc-pulso" aria-hidden="true"></i>{escape(z.get("etiqueta") or "En curso")}</span>'
            f'<p class="zoc-txt"><strong>{escape(z["nombre"])}</strong>{baj}</p>{boton}</div></aside>')


def migas(n: dict, pref: str, actual: str = "") -> str:
    """ámbito · Enfoques · [Evento]. En la página del evento, el último tramo es donde ya estás (sin link)."""
    ev = f'<li><span aria-current="page">{actual}</span></li>' if actual else (f'<li><a href="{pref}/evento/{escape(n["evento_slug"])}">{escape(n["evento"])}</a></li>'
          if n.get("evento_slug") else "")
    return (f'<nav class="migas" aria-label="Estás en"><ol><li><a class="mig-amb" href="{AMBITO}">ámbito</a></li>'
            f'<li><a href="{pref}/">Enfoques</a></li>{ev}</ol></nav>')


def tarjeta_html(n: dict, pref: str) -> str:
    """Tarjeta de los listados: foto, volanta y título. Nada más."""
    foto = n["cover_image_url"] or miniatura_youtube(n["vertical_video_url"])
    video = '<span class="media-play" aria-hidden="true"></span>' if n["kind"] == "video" else ""
    return (f'<article class="tarjeta"><a class="pieza" href="{pref}/nota/{escape(n["slug"])}">'
            f'<figure class="media">{_picture(foto, "", pref) if foto else ""}{video}</figure>'
            f'<span class="volanta">{escape(n["kicker"])}</span>'
            f'<h2 class="tit" title="{escape(n["title"])}">{escape(n["title"])}</h2></a></article>')


def reparto(notas: list[dict], p: dict) -> dict:
    """Qué nota va en cada lugar de arriba de la portada. Lo elegido en «Armado de portada» manda; el resto se completa
    con lo más nuevo, sin repetir y siempre parejo: con menos de 4 notas, la destacada ocupa toda la columna."""
    por = {n["id"]: n for n in notas}
    dest = p.get("destacada")
    if dest not in por:  # automática: la marcada como destacada o la más nueva, salvo las que tienen otra zona elegida
        ubicadas = set((p.get("laterales") or []) + (p.get("secundarias") or []))
        sueltas = [n for n in notas if n["id"] not in ubicadas] or notas
        dest = next((n["id"] for n in sueltas if n["featured_slot"] == "destacada"), sueltas[0]["id"] if notas else None)
    comunes = [n["id"] for n in notas if n["kind"] != "video" and n["id"] != dest]
    lat = [i for i in dict.fromkeys(p.get("laterales") or []) if i in por and i != dest][:4]
    sec = [i for i in dict.fromkeys(p.get("secundarias") or []) if i in por and i != dest and i not in lat][:2]
    libres = [i for i in comunes if i not in lat + sec]
    if not lat:
        if not sec and len(libres) < 4:
            lat, libres = libres, []
        else:
            hueco = 0 if len(sec) == 2 else 2 - len(sec)
            cuantas = max(1, min(4, len(libres) - hueco))
            lat, libres = libres[:cuantas], libres[cuantas:]
    if len(sec) == 1 or not sec and len(libres) >= 2:
        sec = (sec + libres)[:2]
    if len(sec) == 1:  # una sola debajo de la destacada queda despareja: pasa a la columna
        lat, sec = (lat + sec)[:4], []
    return {"destacada": dest, "laterales": lat, "secundarias": sec}


ZONAS = {"auto": "Automática", "hero": "Hero principal", "lat": "Columna derecha", "sec": "Grilla inferior"}
CLAVE_ZONA = {"lat": "laterales", "sec": "secundarias"}


def zona_de(p: dict, nid: int | None) -> tuple[str, int]:
    """La zona elegida para una nota: la pedida para cuando se publique o la fijada en la portada."""
    ped = (p.get("pedidos") or {}).get(str(nid))
    if ped and ped.get("zona") in ZONAS:
        return ped["zona"], int(ped.get("pos") or 0)
    if nid and p.get("destacada") == nid:
        return "hero", 0
    for z, k in CLAVE_ZONA.items():
        if nid in (p.get(k) or []):
            return z, p[k].index(nid)
    return "auto", 0


def colocar(p: dict, hoy: list[dict], nid: int, zona: str, pos: int = 0) -> dict:
    """El armado de portada con la nota `nid` en su zona. `hoy` son las publicadas ahora. Cada zona conserva su cantidad
    de notas: la que se corre pasa al lugar que deja libre `nid` o vuelve a ser automática."""
    q = {**p, "laterales": list(p.get("laterales") or []), "secundarias": list(p.get("secundarias") or [])}
    arriba, clave, fila, sale = reparto(hoy, p), CLAVE_ZONA.get(zona), [], None
    if zona == "hero":
        sale = arriba["destacada"] if arriba["destacada"] != nid else None
    elif clave:
        cuantas = 2 if zona == "sec" else max(1, len(arriba["laterales"]))
        if zona == "lat" and not q["laterales"]:  # con pocas notas, que ninguna quede afuera
            total = len([n for n in hoy if n["id"] != nid]) + 1
            cuantas = max(1, total - 1) if total <= 4 else min(cuantas, 2) if total == 5 else cuantas
        fila = [i for i in arriba[clave] if i != nid]
        fila.insert(max(0, min(pos, cuantas - 1)), nid)
        sale, fila = (fila[cuantas] if len(fila) > cuantas else None), fila[:cuantas]
    for k in CLAVE_ZONA.values():
        if nid in q[k]:
            j = q[k].index(nid)
            q[k].pop(j)
            if zona == "auto":  # el lugar que deja lo toma la más nueva que no esté arriba
                usadas = {nid, arriba["destacada"], *arriba["laterales"], *arriba["secundarias"]}
                sale = next((n["id"] for n in hoy if n["kind"] != "video" and n["id"] not in usadas), None)
            if k != clave and sale and sale not in q[k]:
                q[k].insert(j, sale)
    if zona == "hero":
        q["destacada"] = nid
    elif q.get("destacada") == nid:
        q["destacada"] = None
    if clave:
        otra = "secundarias" if clave == "laterales" else "laterales"
        q[clave], q[otra] = fila, [i for i in q[otra] if i not in fila]
        if q.get("destacada") in fila:
            q["destacada"] = None
    return q


def pedir_zona(nid: int, zona: str, pos: int, autor: str) -> None:
    """Un borrador recuerda la zona elegida; la portada publicada no cambia hasta que se publique."""
    p = datos.portada()
    ped = {k: v for k, v in (p.get("pedidos") or {}).items() if k != str(nid)}
    if zona != "auto":
        ped[str(nid)] = {"zona": zona, "pos": pos}
    if ped != (p.get("pedidos") or {}):
        datos.guardar_portada({**p, "pedidos": ped}, autor)


def ubicar(nid: int, zona: str, pos: int, autor: str) -> bool:
    """Mueve una nota ya publicada. Devuelve si hubo algo para cambiar."""
    p = datos.portada()
    q = colocar(p, datos.publicadas(), nid, zona, pos)
    q["pedidos"] = {k: v for k, v in (p.get("pedidos") or {}).items() if k != str(nid)}
    if q == p:
        return False
    datos.guardar_portada(q, autor)
    return True


def publicar(nid: int, autor: str) -> list[str]:
    """Publica y, si la nota tenía una zona elegida, la pone ahí. Devuelve lo que falta si no se pudo."""
    p = datos.portada()
    hoy = datos.publicadas()
    err = datos.publicar(nid, autor)
    ped = (p.get("pedidos") or {}).get(str(nid))
    if err or not ped:
        return err
    q = colocar(p, hoy, nid, ped.get("zona", "auto"), int(ped.get("pos") or 0))
    q["pedidos"] = {k: v for k, v in p["pedidos"].items() if k != str(nid)}
    datos.guardar_portada(q, autor)
    return []


# ---------------------------------------------------------------- feed de la portada (lo lee piloto.js)
def _item(n: dict) -> dict:
    fotos = [{"src": n["cover_image_url"], "epigrafe": ""}] + [
        {"src": b["src"], "epigrafe": b.get("epigrafe", "")} for b in n["body_blocks"]
        if b.get("tipo") == "imagen" and b.get("src")]
    it = {"id": f"a{n['id']}", "titulo": n["title"], "volanta": n["kicker"], "bajada": n["subtitle"],
          "fecha": n["published_at"], "imagen_url": n["cover_image_url"], "categoria": n.get("evento", ""),
          "evento": n.get("evento_slug", ""),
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
    sitio = datos.sitio()
    salida = _feed(sitio, con_evento(datos.publicadas(), sitio["eventos"]), datos.portada(), pref)
    salida["fuente"] = {"modo": "cms", "actualizado": datos.ahora(), "version": version_actual()}
    return json.dumps(salida, ensure_ascii=False, separators=(",", ":")).encode()


def _feed(sitio: dict, notas: list[dict], p: dict, pref: str) -> dict:
    por_id = {n["id"]: n for n in notas}
    items = [_item(n) for n in notas]
    for it in items:  # rutas de fotos propias, según el dominio
        it["imagen_url"] = _abs(it["imagen_url"], pref)
        for f in it.get("galeria", []):
            f["src"] = _abs(f["src"], pref)

    def ids(lista):
        return [f"a{i}" for i in (lista or []) if i in por_id]

    arriba = reparto(notas, p)
    vivos = {n["evento_slug"] for n in notas}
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
    return {
        "fuente": {"modo": "cms"},
        "notas": items,
        "portada": {"destacada": f"a{arriba['destacada']}" if arriba["destacada"] else None,
                    "laterales": ids(arriba["laterales"]), "secundarias": ids(arriba["secundarias"]),
                    "videos": ids(p.get("videos")), "armada": True},
        "eventos": [{"slug": x["slug"], "nombre": x["nombre"]} for x in sitio["eventos"] if x["slug"] in vivos],
        "destacado_vertical": capsula,
        # la agenda 2027 todavía sale de los datos del ciclo; se reemplaza desde la portada cuando se cargue
        "encuentros": p.get("encuentros") or [
            {**e, "relacionadas": []} for e in mock.get("encuentros", [])],
    }


# ---------------------------------------------------------------- portada (HTML del piloto, con SEO)
def home(pref: str, indexable: bool, sitio: dict | None = None, notas: list[dict] | None = None) -> bytes:
    html = (PILOTO / "index.html").read_text(encoding="utf-8")
    desc = "Encuentros, entrevistas y coberturas del ciclo Enfoques 2027, una sección de ámbito."
    cab = (f'<link rel="canonical" href="{BASE}/">\n'
           f'<meta property="og:type" content="website">\n<meta property="og:site_name" content="Enfoques · ámbito">\n'
           f'<meta property="og:title" content="Enfoques · ámbito">\n<meta property="og:description" content="{desc}">\n'
           f'<meta property="og:url" content="{BASE}/">\n<meta name="twitter:card" content="summary_large_image">\n'
           f'<link rel="alternate" type="application/json" href="{pref}/feed.json">\n')
    sitio = sitio or datos.sitio()
    primera = con_evento(datos.publicadas(), sitio["eventos"]) if notas is None else notas
    if primera and primera[0]["cover_image_url"]:
        img = escape(_abs_total(url_jpg(primera[0]["cover_image_url"])))
        cab += f'<meta property="og:image" content="{img}">\n<meta name="twitter:image" content="{img}">\n'
    robots = "index, follow" if indexable else "noindex, nofollow"
    html = html.replace('<meta name="robots" content="noindex, nofollow">', f'<meta name="robots" content="{robots}">')
    html = html.replace("</head>", cab + "</head>", 1)
    html = re.sub(r"<!--CICLO-->.*?<!--/CICLO-->", lambda _: menu_ciclo(sitio, primera, pref), html, flags=re.S)
    html = re.sub(r"<!--CICLO-LATERAL-->.*?<!--/CICLO-LATERAL-->", lambda _: _grupos_menu(sitio, primera, pref), html,
                  flags=re.S)
    html = html.replace("<!--ZOCALO-->", zocalo_html(sitio["zocalo"], pref))
    for x in ("piloto.css", "menu.js"):
        html = html.replace(f'"{x}"', f'"{_rec(x)}"')
    html = html.replace('<script src="piloto.js" defer></script>',
                        "<script>window.ENFOQUES_FEED='feed.json';</script>\n"
                        f'<script src="{_rec("piloto.js")}" defer></script>')
    return html.encode()


SIN_FOTO = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1200 675'%3E%3Crect width='1200' "
            "height='675' fill='%23EEF2F8'/%3E%3Ctext x='600' y='350' text-anchor='middle' font-family='Lato,sans-serif' "
            "font-size='34' font-weight='700' fill='%235A6478'%3ESin foto de portada%3C/text%3E%3C/svg%3E")


def vista_portada(sitio: dict, notas: list[dict], p: dict, nid: int) -> str:
    """La portada real (mismo HTML, estilos y piloto.js) con las notas y el armado que se le pasen y una nota resaltada.
    La usa el editor: no lee ni cambia lo publicado."""
    datos_feed = _feed(sitio, notas, p, PREFIJO)
    for it in datos_feed["notas"]:
        it["imagen_url"] = it["imagen_url"] or SIN_FOTO
    b64 = base64.b64encode(json.dumps(datos_feed, ensure_ascii=False).encode()).decode()
    html = home(PREFIJO, False, sitio, notas).decode()
    html = html.replace("window.ENFOQUES_FEED='feed.json'",
                        f"window.ENFOQUES_FEED='data:application/json;charset=utf-8;base64,{b64}'")
    html = html.replace("<head>", f'<head><base href="{PREFIJO}/">', 1)
    extra = """<style>
html{scroll-behavior:auto}.cab{position:static}.aparece{opacity:1;transform:none}
.es-mia{position:relative;outline:4px solid #0088CD;outline-offset:8px}
.es-mia::before{content:"Esta nota";position:absolute;z-index:5;right:-12px;top:-38px;padding:7px 12px;background:#0088CD;color:#fff;font:700 13px/1 Lato,sans-serif}
</style><script>
(function(){
  // es una vista previa: se reproduce el video, se pasan fotos y filtros, pero ningún link sale de acá
  document.addEventListener('click',function(e){if(e.target.closest('a,.cab,.agenda,.proximo')){e.preventDefault();e.stopImmediatePropagation();}},true);
  var n=0,t=setInterval(function(){
    if(document.body.classList.contains('cargando')&&n++<200)return;
    clearInterval(t);
    var m=document.querySelector('main article[data-id="aNID"]');
    if(!m)return;
    m.classList.add('es-mia');
    window.scrollTo(0,Math.max(0,m.getBoundingClientRect().top+scrollY-(m.classList.contains('principal')||m.closest('.lead')?150:120)));
  },50);
})();
</script></body>""".replace("NID", str(int(nid)))
    return html.replace("</body>", extra, 1)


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


def _cabecera(sitio: dict, notas: list[dict], pref: str, actual: str = "") -> str:
    return f"""<header class="cab">
  <div class="cab-barra">
    <a class="cab-logo" href="{pref}/" aria-label="Enfoques, portada"><img src="{pref}/img/enfoques_blanco.svg" alt="Enfoques" width="243" height="28"></a>
    <a class="ir-ambito" href="{AMBITO}" target="_blank" rel="noopener">Ir a <span class="marca" role="img" aria-label="ámbito"></span></a>
  </div>
  {_secciones(sitio, notas, pref, actual)}
</header>"""


def _pie(pref: str) -> str:
    return f"""<footer class="pie">
  <div class="envase">
    <img src="{pref}/img/enfoques_azul.png" alt="Enfoques" width="166" height="20" loading="lazy">
    <span>Una sección de <b>ámbito</b> · El valor de la información</span>
  </div>
</footer>"""


def evento(slug: str, pref: str, indexable: bool) -> bytes | None:
    """El listado de un evento: /evento/canna-b2b"""
    sitio = datos.sitio()
    ev = next((x for x in sitio["eventos"] if x["slug"] == slug), None)
    todas = con_evento(datos.publicadas(), sitio["eventos"])
    notas = [n for n in todas if ev and n["evento_slug"] == slug]
    if not notas:
        return None
    return _listado(sitio, todas, notas, f"evento/{slug}", ev["nombre"],
                    f"Notas, entrevistas y videos de {ev['nombre']}, en Enfoques, una sección de ámbito.", pref, indexable)


def es_entrevista(n: dict) -> bool:
    """Una nota es entrevista si lo dice su volanta o su título."""
    return bool(re.search(r"\bentrevistas?\b", f"{n['kicker']} {n['title']}", re.I))


def entrevistas(pref: str, indexable: bool) -> bytes:
    """El listado del menú: /entrevistas. Sin ninguna publicada, responde igual con un aviso y no se indexa."""
    sitio = datos.sitio()
    todas = con_evento(datos.publicadas(), sitio["eventos"])
    notas = [n for n in todas if es_entrevista(n)]
    return _listado(sitio, todas, notas, "entrevistas", "Entrevistas",
                    "Las entrevistas de Enfoques, una sección de ámbito.", pref, indexable and bool(notas))


def _listado(sitio: dict, todas: list[dict], notas: list[dict], ruta: str, nombre: str, desc: str, pref: str,
             indexable: bool) -> bytes:
    canon = f"{BASE}/{ruta}"
    nombre, desc = escape(nombre), escape(desc)
    img = escape(_abs_total(url_jpg(notas[0]["cover_image_url"] or miniatura_youtube(notas[0]["vertical_video_url"])))
                 ) if notas else ""
    og = f'<meta property="og:image" content="{img}">\n' if img else ""
    lista = (f'<div class="rejilla">{"".join(tarjeta_html(n, pref) for n in notas)}</div>' if notas
             else '<p class="ev-vacio">Muy pronto, las primeras entrevistas de Enfoques.</p>')
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="{'index, follow' if indexable else 'noindex, nofollow'}">
<meta name="theme-color" content="#022AAA">
<title>{nombre} · Enfoques</title>
<meta name="description" content="{desc}">
<link rel="canonical" href="{canon}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Enfoques · ámbito">
<meta property="og:title" content="{nombre} · Enfoques">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{canon}">
{og}<meta name="twitter:card" content="summary_large_image">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Lato:wght@400;700;900&family=Source+Serif+4:ital,wght@0,600;0,700;1,600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{pref}/{_rec('piloto.css')}">
</head>
<body class="pagina-evento">
<a class="saltar" href="#evento">Ir al contenido</a>
{_cabecera(sitio, todas, pref, ruta)}
{zocalo_html(sitio["zocalo"], pref)}
<main id="evento" class="envase">
  {migas({}, pref, nombre)}
  <h1 class="ev-tit">{nombre}</h1>
  {lista}
</main>
{_pie(pref)}
<script src="{pref}/{_rec('menu.js')}" defer></script>
</body>
</html>
""".encode()


def nota_html(n: dict, pref: str, indexable: bool) -> bytes:
    """La página de una nota (publicada o, desde el editor, la vista previa de cómo va a quedar)."""
    sitio = datos.sitio()
    todas = con_evento(datos.publicadas(), sitio["eventos"])
    con_evento([n], sitio["eventos"])
    canon = url_nota(n["slug"])
    titulo_seo = n["seo_title"] or n["title"]
    desc = n["seo_description"] or n["subtitle"]
    img = _abs_total(url_jpg(n["cover_image_url"] or miniatura_youtube(n["vertical_video_url"])))
    fecha = n["published_at"]
    ld = {"@context": "https://schema.org", "@type": "NewsArticle", "headline": n["title"][:110],
          "description": desc, "image": [img], "datePublished": fecha, "dateModified": n["updated_at"] or fecha,
          "mainEntityOfPage": canon, "articleSection": n["evento"] or "Enfoques",
          "publisher": {"@type": "Organization", "name": "Ámbito", "url": "https://www.ambito.com/"}}
    ruta = [("ámbito", AMBITO), ("Enfoques", f"{BASE}/")] + (
        [(n["evento"], f"{BASE}/evento/{n['evento_slug']}")] if n["evento_slug"] else [])
    ld = [ld, {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": t, "item": u} for i, (t, u) in enumerate(ruta, 1)]}]
    cuerpo = "".join(_bloque(b, pref) for b in n["body_blocks"])
    if n["kind"] == "video" and n["vertical_video_url"]:
        cuerpo = _bloque({"tipo": "video_vertical", "src": n["vertical_video_url"], "poster": n["cover_image_url"]},
                         pref) + cuerpo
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
<meta property="article:section" content="{escape(n['evento'] or 'Enfoques')}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{escape(titulo_seo)}">
<meta name="twitter:description" content="{escape(desc)}">
<meta name="twitter:image" content="{escape(img)}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Lato:wght@400;700;900&family=Source+Serif+4:ital,wght@0,600;0,700;1,600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{pref}/{_rec('piloto.css')}">
<link rel="stylesheet" href="{pref}/{_rec('nota.css')}">
<script type="application/ld+json">{json.dumps(ld, ensure_ascii=False).replace("</", "<\\/")}</script>
</head>
<body class="pagina-nota">
<a class="saltar" href="#nota">Ir al contenido</a>
{_cabecera(sitio, todas, pref)}
<main id="nota" class="n-envase">
  {migas(n, pref)}
  <article>
    <header class="n-cab">
      {f'<span class="volanta">{escape(n["kicker"])}</span>' if n["kicker"] else ""}
      <h1 class="tit">{escape(n["title"])}</h1>
      {f'<p class="bajada">{escape(n["subtitle"])}</p>' if n["subtitle"] else ""}
      <p class="n-meta"><time datetime="{escape(fecha)}">{_fecha_larga(fecha)}</time></p>
    </header>
    {"" if n["kind"] == "video" else f'<figure class="n-portada">{_picture(n["cover_image_url"], n["title"], pref, carga="eager")}</figure>'}
    <div class="n-cuerpo">{cuerpo}</div>
    <footer class="n-pie">
      <a class="btn-volver" href="{pref}/">Volver a Enfoques</a>
      <button type="button" class="btn-sec" id="n-compartir" data-url="{escape(canon)}">Compartir</button>
    </footer>
  </article>
</main>
{_pie(pref)}
<script src="{pref}/{_rec('menu.js')}" defer></script>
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
    notas = con_evento(datos.publicadas(), datos.sitio()["eventos"])
    for s in dict.fromkeys(n["evento_slug"] for n in notas if n["evento_slug"]):
        filas.append(f"<url><loc>{BASE}/evento/{escape(s)}</loc><changefreq>daily</changefreq></url>")
    for n in notas:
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
            "url": url_nota(n["slug"]), "categoria": n.get("evento", ""), "fecha": n["published_at"]}


def tarjeta(slug: str) -> bytes | None:
    n = datos.por_slug(slug)
    if n:
        con_evento([n], datos.sitio()["eventos"])
    return json.dumps(tarjeta_de(n), ensure_ascii=False).encode() if n else None


def tarjetas(cantidad: int = 6) -> bytes:
    notas = con_evento(datos.publicadas()[:max(1, min(cantidad, 20))], datos.sitio()["eventos"])
    return json.dumps({"notas": [tarjeta_de(n) for n in notas]},
                      ensure_ascii=False).encode()


def archivo_estatico(nombre: str) -> Path | None:
    """Archivos del piloto (css, js, imágenes): nunca fuera de esa carpeta."""
    raiz = PILOTO.resolve()
    ruta = (raiz / nombre).resolve()
    if raiz not in ruta.parents or not ruta.is_file():
        return None
    return ruta
