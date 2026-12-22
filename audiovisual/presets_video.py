"""Kit de marca de video por sección (intro, outro, versiones 9:16 y mosca), para Recorte rápido y Media Kits.

Los archivos viven en assets/presets_video/<seccion>/ y se versionan en Git, así que están igual en Render y en
cada compu con la carpeta del proyecto. Las rutas y los datos técnicos salen de herramientas/editor_secciones/presets.json.
Las descargas son diferidas (el archivo se lee recién al tocar el botón) para no cargar videos en cada recarga.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

import streamlit as st

from herramientas.editor_secciones import editor as ed

FORMATOS_KIT = (("h", "16:9"), ("v", "9:16"))


def _nombre(rol: str, p: Path, lado: str) -> str:
    if rol == "mosca":
        animada = p.suffix.lower() in ed.EXT_MARCA_VIDEO
        return f"Mosca animada {lado}" if animada else (f"Mosca {lado} (PNG)" if ed.orientacion_pieza(p) else "Mosca (logo PNG)")
    return f"{rol.capitalize()} {lado}"


def piezas(pre: dict) -> list[tuple[str, str, Path]]:
    """[(clave, nombre, archivo)]: intro, outro y mosca de cada formato, elegidos con el mismo buscador que el XML y
    el Render Master (la mosca animada antes que la PNG)."""
    out, vistos = [], set()
    for fmt, lado in FORMATOS_KIT:
        r = ed.piezas_marca(pre, fmt, io=True, mosca=True)
        for rol in ("intro", "outro", "mosca"):
            p = r[rol]
            if p and p not in vistos:
                vistos.add(p)
                out.append((f"{rol}_{fmt}", _nombre(rol, p, lado), p))
    return out


def mosca_animada(pre: dict) -> bool:
    return any(k.startswith("mosca") and p.suffix.lower() in ed.EXT_MARCA_VIDEO for k, _, p in piezas(pre))


def tiene_kit(pre: dict) -> bool:
    return bool(piezas(pre))


def _mb(p: Path) -> str:
    t = p.stat().st_size
    return (f"{t / 1e6:.1f} MB" if t >= 1e6 else f"{t / 1e3:.0f} KB").replace(".", ",")


def _lector(p: Path):
    return lambda: p.read_bytes()


def _zip(lista: list[tuple[str, str, Path]]):
    def armar() -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:  # los mp4 ya vienen comprimidos
            for _, _, p in lista:
                z.write(p, p.name)
        return buf.getvalue()
    return armar


def kit_formato(pre: dict, fmt: str, io: bool, mosca: bool) -> tuple[list[Path], str]:
    """Solo las piezas que usa el XML de ese formato (intro, outro y mosca: animada si hay, si no la PNG) y su peso."""
    r = ed.piezas_marca(pre, fmt, io=io, mosca=mosca)
    lista = [p for p in (r["intro"], r["outro"], r["mosca"]) if p and p.is_file()]
    total = sum(p.stat().st_size for p in lista)
    peso = (f"{total / 1e6:.1f} MB" if total >= 1e6 else f"{total / 1e3:.0f} KB").replace(".", ",")
    return lista, peso


def zip_archivos(lista: list[Path]):
    """El .zip se arma recién al tocar el botón; los archivos van sueltos, sin carpeta, para que queden al lado del .xml."""
    return _zip([("", "", p) for p in lista])


def _dur(p: Path) -> str:
    m = ed.info_pieza(p)
    if not m:
        return ""
    if not m.get("duracion"):
        return f"{m['ancho']}×{m['alto']}"
    return f"{m['duracion']:.1f} s · {m['ancho']}×{m['alto']}".replace(".", ",", 1)


def _mime(p: Path) -> str:
    return {".png": "image/png", ".mov": "video/quicktime", ".webm": "video/webm"}.get(p.suffix.lower(), "video/mp4")


def kit(seccion: str, pre: dict, clave: str, mostrar_vacio: bool = True) -> None:
    """Lista las piezas del kit con descarga individual y el kit completo en .zip."""
    lista = piezas(pre)
    if not lista:
        if mostrar_vacio:
            st.caption(f"{pre.get('nombre', seccion)} todavía no tiene intro, outro ni mosca cargadas: se suman en "
                       f"assets/presets_video/{seccion}/ y en presets.json.")
        return
    filas = "".join(
        f'<tr><td>{n}</td><td><code>{p.name}</code></td><td>{_dur(p)}</td><td>{_mb(p)}</td></tr>' for k, n, p in lista)
    st.html('<div class="amb-tabla-w"><table class="amb-tabla"><thead><tr><th>Pieza</th><th>Archivo</th><th>Duración</th>'
            f'<th>Peso</th></tr></thead><tbody>{filas}</tbody></table></div>')
    cols = st.columns(min(len(lista), 3) + 1, gap="small")
    for i, (k, nombre, p) in enumerate(lista):
        cols[i % (len(cols) - 1)].download_button(
            nombre, _lector(p), file_name=p.name, mime=_mime(p),
            icon=":material/download:", key=f"{clave}_dl_{seccion}_{k}", width="stretch", on_click="ignore")
    cols[-1].download_button("Kit completo (.zip)", _zip(lista), file_name=f"kit_{seccion}.zip", mime="application/zip",
                             icon=":material/folder_zip:", key=f"{clave}_zip_{seccion}", type="primary", width="stretch",
                             on_click="ignore")
    if not mosca_animada(pre):
        st.caption(f"{pre.get('nombre', seccion)} no tiene mosca animada cargada: se entrega la PNG (en cuadro completo "
                   f"para Premiere). Si se suma un archivo `*mosca*.mov` o `*mosca*.mp4` en assets/presets_video/{seccion}/, "
                   "el kit, el XML y el master usan ese.")
    m = ed.ruta(pre.get("mosca"))
    if m and m.is_file() and m.suffix.lower() == ".png":
        st.html(f'<div class="amb-kit-mosca"><img src="data:image/png;base64,{_b64(m)}" alt="Mosca de '
                f'{pre.get("nombre", seccion)}"><span>Mosca: va arriba a la derecha, solo sobre el contenido (no sobre '
                f'la intro ni el outro). {"Se suma por defecto" if pre.get("mosca_por_defecto") else "Apagada por defecto"}'
                f' en esta sección.</span></div>')


def _b64(p: Path) -> str:
    import base64

    return base64.b64encode(p.read_bytes()).decode()
