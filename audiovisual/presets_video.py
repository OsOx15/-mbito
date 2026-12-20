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

PIEZAS = [("intro", "Intro 16:9"), ("outro", "Outro 16:9"), ("intro_vertical", "Intro 9:16"),
          ("outro_vertical", "Outro 9:16"), ("mosca", "Mosca (PNG)")]


def piezas(pre: dict) -> list[tuple[str, str, Path]]:
    """[(clave, nombre, archivo)] de las piezas definidas y presentes en este equipo."""
    out = []
    for k, nombre in PIEZAS:
        r = ed.ruta(pre.get(k))
        if r and r.is_file():
            out.append((k, nombre, r))
    return out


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


def _dur(pre: dict, k: str) -> str:
    m = ed.meta_pieza(pre.get(k)) if k != "mosca" else None
    if not m:
        return ""
    return f"{m['duracion']:.1f} s · {m['ancho']}×{m['alto']}".replace(".", ",", 1)


def kit(seccion: str, pre: dict, clave: str, mostrar_vacio: bool = True) -> None:
    """Lista las piezas del kit con descarga individual y el kit completo en .zip."""
    lista = piezas(pre)
    if not lista:
        if mostrar_vacio:
            st.caption(f"{pre.get('nombre', seccion)} todavía no tiene intro, outro ni mosca cargadas: se suman en "
                       f"assets/presets_video/{seccion}/ y en presets.json.")
        return
    filas = "".join(
        f'<tr><td>{n}</td><td><code>{p.name}</code></td><td>{_dur(pre, k)}</td><td>{_mb(p)}</td></tr>' for k, n, p in lista)
    st.html('<div class="amb-tabla-w"><table class="amb-tabla"><thead><tr><th>Pieza</th><th>Archivo</th><th>Duración</th>'
            f'<th>Peso</th></tr></thead><tbody>{filas}</tbody></table></div>')
    cols = st.columns(min(len(lista), 5) + 1, gap="small")
    for i, (k, nombre, p) in enumerate(lista):
        cols[i % (len(cols) - 1)].download_button(
            nombre, _lector(p), file_name=p.name, mime="image/png" if p.suffix == ".png" else "video/mp4",
            icon=":material/download:", key=f"{clave}_dl_{seccion}_{k}", width="stretch", on_click="ignore")
    cols[-1].download_button("Kit completo (.zip)", _zip(lista), file_name=f"kit_{seccion}.zip", mime="application/zip",
                             icon=":material/folder_zip:", key=f"{clave}_zip_{seccion}", type="primary", width="stretch",
                             on_click="ignore")
    m = ed.ruta(pre.get("mosca"))
    if m and m.is_file():
        st.html(f'<div class="amb-kit-mosca"><img src="data:image/png;base64,{_b64(m)}" alt="Mosca de '
                f'{pre.get("nombre", seccion)}"><span>Mosca: va arriba a la derecha, solo sobre el contenido (no sobre '
                f'la intro ni el outro). {"Se suma por defecto" if pre.get("mosca_por_defecto") else "Apagada por defecto"}'
                f' en esta sección.</span></div>')


def _b64(p: Path) -> str:
    import base64

    return base64.b64encode(p.read_bytes()).decode()
