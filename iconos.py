"""Íconos de la plataforma: un solo diccionario de SVG lineales (trazo 1,75, viewBox 24, 26 × 26 por defecto).

Se dibujan con `currentColor`: toman el color del texto (tinta #0F172A en claro, el claro del tema en oscuro), así
que nunca hay que pintarlos a mano. En Python: `svg("archivo")`. En las herramientas HTML (Planillas, Agenda, General
redes, Jueves de CEOs) el mismo diccionario llega como `window.AMB_ICO` y se usa con `ico('archivo')`.
En los botones y pestañas de Streamlit se usan los íconos nativos `:material/...:` (mismo trazo y estilo).
"""
from __future__ import annotations

import json

TINTA = "#0F172A"

# solo el interior del <svg>: trazos, sin relleno
ICONOS = {
    "planillas": '<rect x="3.5" y="4" width="17" height="16" rx="2"/><path d="M3.5 9h17M3.5 14h17M9.5 9v11"/>',
    "contenidos": '<path d="M12 3.5a8.5 8.5 0 1 0 0 17c1.1 0 1.8-.8 1.8-1.7 0-1.2-1-1.6-1-2.6 0-.9.7-1.6 1.6-1.6h2.1a3.9 3.9 0 0 0 4-3.9C20.5 6.9 16.7 3.5 12 3.5z"/><circle cx="7.6" cy="11" r="1"/><circle cx="10.4" cy="7.4" r="1"/><circle cx="15" cy="7.6" r="1"/>',
    "cerebro": '<path d="M9.5 4.5a3 3 0 0 0-3 3v.3A3 3 0 0 0 4.5 13a3 3 0 0 0 2 2.8V16a3 3 0 0 0 3 3h.5V4.5z"/><path d="M14.5 4.5a3 3 0 0 1 3 3v.3a3 3 0 0 1 2 5.2 3 3 0 0 1-2 2.8V16a3 3 0 0 1-3 3H14V4.5z"/><path d="M10 9.5H8.5M14 9.5h1.5M10 14H8.5M14 14h1.5"/>',
    "comercial": '<rect x="3.5" y="4.5" width="17" height="12" rx="1.6"/><path d="M12 16.5v3M8.5 19.5h7M10 8.5l4 2-4 2z"/>',
    "audio": '<path d="M4 12h1.5M7.5 8v8M11 5v14M14.5 9v6M18 7v10M20 12h.5"/>',
    "editorial": '<path d="M6 3.5h8.5l3.5 3.5v13.5H6z"/><path d="M14.5 3.5V7H18M9 11h6M9 14.5h6M9 18h3.5"/>',
    "admin": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "salir": '<path d="M14 4.5H6.5a1.5 1.5 0 0 0-1.5 1.5v12a1.5 1.5 0 0 0 1.5 1.5H14"/><path d="M10.5 12H20M16.5 8.5 20 12l-3.5 3.5"/>',
    "audiovisual": '<rect x="3.5" y="6" width="12.5" height="12" rx="1.8"/><path d="m16 10.5 4.5-2.5v8l-4.5-2.5z"/>',
    "redes": '<circle cx="17.5" cy="6" r="2.3"/><circle cx="6.5" cy="12" r="2.3"/><circle cx="17.5" cy="18" r="2.3"/><path d="m8.6 10.9 6.8-3.7M8.6 13.1l6.8 3.7"/>',
    "redaccion": '<path d="M4 6.5h10M4 10.5h10M4 14.5h6"/><path d="m13.5 19.5.5-2.6 5.6-5.6a1.5 1.5 0 0 1 2.1 2.1L16.1 19z"/>',
    "reuniones": '<circle cx="9" cy="8.5" r="2.8"/><path d="M3.8 19a5.2 5.2 0 0 1 10.4 0"/><circle cx="16.5" cy="9.5" r="2.2"/><path d="M15.6 14.3A4.2 4.2 0 0 1 20.5 18"/>',
    "eventos": '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M8 3v4M16 3v4M8 13.5h2.5"/>',
    "detalles": '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
    "archivo": '<rect x="3.5" y="4.5" width="17" height="4.5" rx="1"/><path d="M5 9v9.5a1.5 1.5 0 0 0 1.5 1.5h11a1.5 1.5 0 0 0 1.5-1.5V9M10 13h4"/>',
    "borrar": '<path d="M4.5 7h15M9.5 7V4.8h5V7M6.5 7l.8 12.2a1.5 1.5 0 0 0 1.5 1.3h6.4a1.5 1.5 0 0 0 1.5-1.3L17.5 7M10.2 11v5.5M13.8 11v5.5"/>',
    "entrega": '<path d="M12 4v10M8 10.5l4 4 4-4"/><path d="M4.5 15v3a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-3"/>',
    "publicacion": '<path d="M5 19 19 5M19 5h-7M19 5v7"/><path d="M5 12v7h7"/>',
    "calendario": '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/>',
    "hora": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "lugar": '<path d="M12 20.5s6.5-5.6 6.5-10.8a6.5 6.5 0 1 0-13 0c0 5.2 6.5 10.8 6.5 10.8z"/><circle cx="12" cy="9.7" r="2.3"/>',
    "nota": '<path d="M5 4.5h14v10.5l-4.5 4.5H5z"/><path d="M14.5 19.5V15H19M8.5 9h7M8.5 12h5"/>',
    "guardar": '<path d="M5 4.5h11.5L19.5 7.5v12H5z"/><path d="M8.5 4.5v4.5h6.5V4.5M8 19.5v-5.5h8v5.5"/>',
    "cargar": '<path d="M4 7.5v10A1.5 1.5 0 0 0 5.5 19h13a1.5 1.5 0 0 0 1.5-1.5V9a1.5 1.5 0 0 0-1.5-1.5h-6.5L10 5H5.5A1.5 1.5 0 0 0 4 6.5z"/>',
    "limpiar": '<path d="m15 4.5 4.5 4.5M13.5 6 6 13.5l4.5 4.5L18 10.5"/><path d="M8.2 15.8 5 19h6"/>',
    "candado": '<rect x="5" y="10.5" width="14" height="9.5" rx="1.8"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
    "abierto": '<rect x="5" y="10.5" width="14" height="9.5" rx="1.8"/><path d="M8 10.5V8a4 4 0 0 1 7.7-1.5"/>',
    "generar": '<path d="M12 3.5 13.8 9l5.7 1.5-5.7 1.5L12 17.5 10.2 12l-5.7-1.5L10.2 9z"/><path d="M18.5 15.5v4M16.5 17.5h4"/>',
    "otra": '<path d="M19.5 7v4.5H15"/><path d="M19 11.5A7.5 7.5 0 1 0 17.8 16"/>',
    "recortar": '<circle cx="6.5" cy="7" r="2.5"/><circle cx="6.5" cy="17" r="2.5"/><path d="M8.6 8.4 20 17M8.6 15.6 20 7"/>',
    "grilla": '<rect x="4" y="4" width="16" height="16" rx="1.5"/><path d="M9.3 4v16M14.7 4v16M4 9.3h16M4 14.7h16"/>',
    "chat": '<path d="M4.5 6.5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H10l-4 3.5v-3.5h.5a2 2 0 0 1-2-2z"/>',
    "enviar": '<path d="M4 12 20 4.5 15.5 20l-3.2-6.3z"/><path d="m12.3 13.7 3.2-3.2"/>',
    "ideas": '<path d="M9 17.5h6M10 20.5h4M12 3.5a6 6 0 0 0-3.6 10.8c.6.5 1 1.2 1 2V17.5h5.2v-1.2c0-.8.4-1.5 1-2A6 6 0 0 0 12 3.5z"/>',
    "subir": '<path d="M12 15.5V4.5M8 8.5l4-4 4 4"/><path d="M4.5 15v3a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5v-3"/>',
    "tendencia": '<path d="m3.5 16.5 5.5-5.5 4 4 7.5-7.5"/><path d="M15 7.5h5.5V13"/>',
    "frenar": '<circle cx="12" cy="12" r="8.5"/><path d="M8.5 12h7"/>',
    "empujar": '<path d="M12 20.5c3.6 0 6-2.5 6-5.8 0-3.6-3-5.3-3.4-9.2-2.2 1.3-3.4 3.4-3.4 5.6-1-.6-1.6-1.7-1.8-2.9C7.4 9.8 6 11.9 6 14.7c0 3.3 2.4 5.8 6 5.8z"/>',
    "video": '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="m10.2 9 4.8 3-4.8 3z"/>',
    "silencio": '<path d="M4.5 9.5h3.2L12 5.5v13l-4.3-4H4.5z"/><path d="m16 9.5 4.5 5M20.5 9.5 16 14.5"/>',
    "conexion": '<path d="M9 4.5v4M15 4.5v4M7 8.5h10v3a5 5 0 0 1-10 0zM12 16.5v3"/>',
    "check": '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    "cerrar": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "alerta": '<path d="M12 4 21 19.5H3z"/><path d="M12 10v4.5M12 17.2v.1"/>',
    "estado_ok": '<circle cx="12" cy="12" r="8.5"/><path d="m8.5 12.2 2.4 2.4 4.6-4.8"/>',
    "estado_pendiente": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l2.8 1.8"/>',
    "derecha": '<path d="M5 12h14M13.5 6.5 19 12l-5.5 5.5"/>',
    "izquierda": '<path d="M19 12H5M10.5 6.5 5 12l5.5 5.5"/>',
    "editar": '<path d="m14.5 5.5 4 4M4.5 19.5l1-4.5L16 4.5l3.5 3.5L9 18.5z"/>',
    "buscar": '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
    "cita": '<path d="M5 18v-4.5C5 9.5 6.5 7 10 6M14 18v-4.5C14 9.5 15.5 7 19 6"/><path d="M5 13.5h4.5V18H5zM14 13.5h4.5V18H14z"/>',
    "al_izq": '<path d="M4 6h16M4 10h10M4 14h16M4 18h10"/>',
    "al_cen": '<path d="M4 6h16M7 10h10M4 14h16M7 18h10"/>',
    "al_der": '<path d="M4 6h16M10 10h10M4 14h16M10 18h10"/>',
    "deshacer": '<path d="M9 14 4.5 9.5 9 5"/><path d="M4.5 9.5h9a6 6 0 0 1 0 12H11"/>',
    "rehacer": '<path d="M15 14l4.5-4.5L15 5"/><path d="M19.5 9.5h-9a6 6 0 0 0 0 12H13"/>',
    "ojo": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    "ojo_no": '<path d="M4 4l16 16"/><path d="M9.9 5.8A9.6 9.6 0 0 1 12 5.5C18 5.5 21.5 12 21.5 12a16 16 0 0 1-2.9 3.7M6.2 7.6A15.4 15.4 0 0 0 2.5 12S6 18.5 12 18.5a9.3 9.3 0 0 0 4-.9"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
    "capas": '<path d="M12 3.5 21 8.5l-9 5-9-5z"/><path d="M3 12.5l9 5 9-5"/><path d="M3 16.5l9 5 9-5"/>',
    "arriba": '<path d="M12 19V5M6 11l6-6 6 6"/>',
    "abajo": '<path d="M12 5v14M6 13l6 6 6-6"/>',
    "reemplazar": '<path d="M4 9a8 8 0 0 1 14.3-3.2L20 8"/><path d="M20 4v4h-4"/><path d="M20 15a8 8 0 0 1-14.3 3.2L4 16"/><path d="M4 20v-4h4"/>',
    "mover": '<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3"/>',
    "diario": '<path d="M5 5.5h11.5v13A1.5 1.5 0 0 0 18 20H6.5A1.5 1.5 0 0 1 5 18.5z"/><path d="M16.5 9h2.5v9.5a1.5 1.5 0 0 1-3 0M8 9h5.5M8 12.5h5.5M8 16h3.5"/>',
}


def svg(nombre: str, tam: int = 26, clase: str = "amb-ico", titulo: str = "") -> str:
    """El ícono como <svg> listo para meter en HTML (decorativo si no lleva título)."""
    cuerpo = ICONOS.get(nombre, ICONOS["nota"])
    accesible = f'role="img" aria-label="{titulo}"' if titulo else 'aria-hidden="true"'
    return (f'<svg class="{clase}" width="{tam}" height="{tam}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            f'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" {accesible}>{cuerpo}</svg>')


def marcas(texto: str, tam: int = 16) -> str:
    """Cambia las marcas {{I:nombre}} del HTML fijo de las herramientas por su <svg>."""
    import re

    return re.sub(r"\{\{I:([a-z_]+)\}\}", lambda m: svg(m.group(1), tam), texto)


def script_js() -> str:
    """<style> + <script> con el diccionario para las herramientas HTML: ico('archivo', 18) devuelve el <svg> como texto."""
    datos = json.dumps(ICONOS, ensure_ascii=True).replace("</", "<\\/")
    return ("<style>.amb-ico{display:inline-block;vertical-align:-.22em;flex:none}</style><script>window.AMB_ICO=" + datos + ";window.ico=function(n,t){t=t||18;var c=window.AMB_ICO[n]||'';"
            "return '<svg class=\"amb-ico\" width=\"'+t+'\" height=\"'+t+'\" viewBox=\"0 0 24 24\" fill=\"none\" "
            "stroke=\"currentColor\" stroke-width=\"1.75\" stroke-linecap=\"round\" stroke-linejoin=\"round\" "
            "aria-hidden=\"true\">'+c+'</svg>'};</script>")


# ---------------------------------------------------------------- micro-ilustraciones de módulo (cabeceras)
# Tres tonos por clase (los pinta estilos_ambito.css): t = tinta #0F172A, a = azul Ámbito #004B93, c = celeste #BAE6FD
# (relleno). En modo oscuro la tinta pasa a clara para que se siga viendo.
ILUSTRACIONES = {
    "cms": '<rect class="c" x="5.5" y="6.5" width="8" height="6" rx="1"/><rect class="t" x="3.5" y="3.5" width="19" height="19" rx="2"/>'
           '<path class="t" d="M3.5 8h19"/><path class="a" d="M15.5 11h4M15.5 14h4M5.5 17h14M5.5 20h9"/>',
    "planillas": '<rect class="c" x="3.5" y="4" width="19" height="5" rx="1.5"/><rect class="t" x="3.5" y="4" width="19" height="18" rx="2"/>'
                 '<path class="t" d="M3.5 9h19M3.5 14.5h19M9.5 9v13"/><path class="a" d="m12.8 18 1.8 1.8 3.8-3.9"/>',
    "contenidos": '<rect class="c" x="6" y="6.5" width="14" height="8.5" rx="1"/><rect class="t" x="3.5" y="3.5" width="19" height="19" rx="2"/>'
                  '<path class="t" d="m6 15 4-4 3 3 2.5-2.5L20 15"/><path class="a" d="M6.5 18.5h9M6.5 20.5h5"/>',
    "cerebro": '<circle class="c" cx="13" cy="13" r="6.5"/><circle class="t" cx="13" cy="13" r="9.5"/>'
               '<path class="a" d="m10 16 1.8-4.6L16.4 9.6l-1.8 4.6z"/><path class="t" d="M13 3.5v2M13 20.5v2M3.5 13h2M20.5 13h2"/>',
    "comercial": '<rect class="c" x="5.5" y="6" width="15" height="9.5" rx="1"/><rect class="t" x="3.5" y="4" width="19" height="13.5" rx="1.8"/>'
                 '<path class="t" d="M13 17.5V21M9 22h8"/><path class="a" d="M8.5 13.5v-2.5M12 13.5V9M15.5 13.5v-4.5"/>',
    "admin": '<path class="c" d="M13 3.5 21 6.5v6c0 4.7-3.4 8.2-8 9.5-4.6-1.3-8-4.8-8-9.5v-6z"/>'
             '<path class="t" d="M13 3.5 21 6.5v6c0 4.7-3.4 8.2-8 9.5-4.6-1.3-8-4.8-8-9.5v-6z"/>'
             '<path class="t" d="M9 10.5h8M9 15h8"/><circle class="a" cx="14.5" cy="10.5" r="1.6"/><circle class="a" cx="11" cy="15" r="1.6"/>',
    "audio": '<rect class="c" x="9.5" y="3.5" width="7" height="11" rx="3.5"/><rect class="t" x="9.5" y="3.5" width="7" height="11" rx="3.5"/>'
             '<path class="t" d="M6 11.5a7 7 0 0 0 14 0M13 18.5v4"/><path class="a" d="M3.5 9v5M22.5 9v5"/>',
    "agenda": '<rect class="c" x="3.5" y="5" width="19" height="5" rx="1.5"/><rect class="t" x="3.5" y="5" width="19" height="17.5" rx="2"/>'
              '<path class="t" d="M3.5 10h19M8.5 3v4M17.5 3v4"/><circle class="a" cx="9" cy="15" r="1.3"/>'
              '<circle class="a" cx="13" cy="15" r="1.3"/><path class="a" d="M16 18.5h3"/>',
    "video": '<rect class="c" x="3.5" y="7" width="13" height="10" rx="1.5"/><rect class="t" x="3.5" y="6" width="14" height="14" rx="2"/>'
             '<path class="t" d="m17.5 11 5-3v10l-5-3"/><path class="a" d="m9 10.5 4 2.5-4 2.5z"/>',
    "editorial": '<path class="c" d="M7 3.5h8.5L19.5 7.5v4H7z"/><path class="t" d="M7 3.5h8.5L19.5 7.5v15H7z"/>'
                 '<path class="t" d="M15.5 3.5v4h4"/><path class="a" d="M10 14h6.5M10 17h6.5M10 20h4"/>',
}


def ilustracion(nombre: str, tam: int = 26) -> str:
    cuerpo = ILUSTRACIONES.get(nombre, "")
    return (f'<svg class="amb-ilus" width="{tam}" height="{tam}" viewBox="0 0 26 26" fill="none" stroke-width="1.75" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{cuerpo}</svg>')


def barra(titulo: str, sub: str, ilus: str) -> str:
    """La barra de título de un módulo, con su micro-ilustración."""
    import html

    return (f'<div class="amb-bar amb-sola"><b class="amb-bar-tit">{ilustracion(ilus)}{html.escape(titulo)}</b>'
            f'<span>{html.escape(sub)}</span></div>')
