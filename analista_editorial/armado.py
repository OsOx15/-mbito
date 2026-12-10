"""
«🎨 Armar en Contenidos»: arma el pedido de precarga (`contenido_prefill`) que lleva una placa o el carrusel del
Analista Editorial a las plantillas de Contenidos (General redes o Jueves de CEOs).

Es lógica pura (sin Streamlit): la pantalla solo la llama. Los textos salen tal cual los editó el equipo; acá no
se inventa ni se corrige nada. Los nombres de temática y de pieza son los mismos que usan redes.html y jueves.html.
"""
from __future__ import annotations

import re
import uuid

from services import ambito_fetcher

PLANTILLAS = ("General redes", "Jueves de CEOs")
CLAVE_PLANTILLA = {"General redes": "redes", "Jueves de CEOs": "jueves"}
HERRAMIENTA = {"redes": "General redes (piloto)", "jueves": "Jueves de CEOs"}  # el selectbox de Contenidos

# las secciones de General redes (SEC en redes.html); Efemérides no admite carrusel
TEMAS_REDES = ("Mundo", "Política", "Último momento", "Economía", "Cultura", "Tu bolsillo", "Textuales", "Efemérides")
TEMAS_CARRUSEL = tuple(t for t in TEMAS_REDES if t != "Efemérides")

# las piezas de Jueves de CEOs (PRE en jueves.html): nombre visible -> clave
PIEZAS_JUEVES = {"Carrusel completo": "carrusel", "Portada": "portada", "Placa con cita": "cita",
                 "Historia": "historia", "Portada de YouTube": "youtube"}

_COMILLAS = "\"“”«»„‟'‘’"


def temas_validos(formato: str) -> tuple[str, ...]:
    return TEMAS_CARRUSEL if formato == "CARRUSEL" else TEMAS_REDES


def pieza_inicial_jueves(formato: str) -> str:
    return "Carrusel completo" if formato == "CARRUSEL" else "Placa con cita"


def tema_inicial(formato: str, meta: dict | None, es_cita: bool = False) -> str | None:
    """La temática preseleccionada: «Textuales» si la placa es una cita; si no, la que corresponde a la sección de
    ámbito.com de la nota (None = sin preselección)."""
    if formato == "PLACA" and es_cita:
        return "Textuales"
    tema = ambito_fetcher.tema_redes((meta or {}).get("seccion_ambito") or (meta or {}).get("seccion") or "")
    return tema if tema in temas_validos(formato) else None


def sin_comillas(texto: str) -> str:
    t = (texto or "").strip()
    while t and t[0] in _COMILLAS:
        t = t[1:]
    while t and t[-1] in _COMILLAS:
        t = t[:-1]
    return t.strip()


def separar_atribucion(atribucion: str) -> tuple[str, str]:
    """«Nombre Apellido, cargo» -> («Nombre Apellido», «cargo»). Sin coma, todo va como nombre."""
    a = (atribucion or "").strip().lstrip("—–- ").strip()
    if "," in a:
        nombre, cargo = a.split(",", 1)
        return nombre.strip(), cargo.strip()
    return a, ""


_YA_MARCADO = re.compile(r"//.+?//")


def marcar_palabra_clave(texto: str, clave: str) -> str:
    """Envuelve entre // // la PRIMERA aparición de la palabra clave en el texto, que es como General redes sabe qué
    resaltar (// gana a los ( ) y [ ] viejos, así un paréntesis común del texto no se confunde). Compara exacto primero
    y, si no está, sin distinguir mayúsculas. Si el texto ya trae //…//, o la
    clave no aparece, devuelve el texto tal cual."""
    texto = texto or ""
    clave = (clave or "").strip()
    if not clave or _YA_MARCADO.search(texto):
        return texto
    i = texto.find(clave)
    if i < 0:
        bajo, c_bajo = texto.lower(), clave.lower()
        if len(bajo) != len(texto):  # minúscula que cambia el largo: no se arriesga a cortar mal
            return texto
        i = bajo.find(c_bajo)
        if i < 0:
            return texto
        clave = texto[i:i + len(c_bajo)]  # se respeta cómo está escrito en el texto
    return f"{texto[:i]}//{clave}//{texto[i + len(clave):]}"


def _textos_redes(formato: str, tema: str, d: dict, indice: int, meta: dict) -> dict:
    if formato == "PLACA":
        p = d["placas"][indice]
        if tema == "Textuales":
            nombre, cargo = separar_atribucion(p.get("atribucion", ""))
            return {"cin2": (meta or {}).get("seccion_ambito") or "", "tit": marcar_palabra_clave(sin_comillas(p["frase"]), p.get("palabra_clave", "")), "baj": "",
                    "qNom": nombre, "qCar": cargo, "qCtx": p.get("volanta", "")}
        return {"cin2": p.get("volanta", ""), "tit": marcar_palabra_clave(p["frase"], p.get("palabra_clave", "")), "baj": ""}
    s = d["carrusel"]  # portada = slide 1, interiores = slides 2 a 4, cierre = último slide
    return {"cin2": "", "tit": marcar_palabra_clave(s[0]["titulo"], s[0].get("palabra_clave", "")), "baj": s[0]["texto"],
            "paginas": [{"a": x["titulo"], "c": x["texto"]} for x in s[1:-1]],
            "cierre": {"t": s[-1]["titulo"], "b": s[-1]["texto"]}}


def _textos_jueves(formato: str, d: dict, indice: int) -> dict:
    if formato == "PLACA":
        p = d["placas"][indice]
        nombre, cargo = separar_atribucion(p.get("atribucion", "")) if p.get("es_cita_textual") else ("", "")
        return {"cita": sin_comillas(p["frase"]), "texto": "", "nombre": nombre, "cargo": cargo, "empresa": "",
                "doc": f"PLACA 1\n“{sin_comillas(p['frase'])}”" + (f"\nNOMBRE: {nombre}" if nombre else "")
                       + (f"\nCARGO: {cargo}" if cargo else "")}
    s = d["carrusel"]
    partes = [f"PORTADA\n“{sin_comillas(s[0]['titulo'])}”", f"CONTEXTO\n{s[0]['texto']}"]
    for n, x in enumerate(s[1:-1], 2):
        partes.append(f"PLACA {n}\n“{sin_comillas(x['titulo'])}”\n{x['texto']}")
    partes.append(f"CIERRE\n{s[-1]['texto']}")
    return {"cita": sin_comillas(s[0]["titulo"]), "texto": s[0]["texto"], "nombre": "", "cargo": "", "empresa": "",
            "doc": "\n\n".join(partes)}


def armar_prefill(plantilla: str, formato: str, tema: str, datos: dict, indice: int = 0, meta: dict | None = None,
                  planilla_id: str = "") -> dict:
    """El pedido que lee Contenidos. plantilla: «General redes» o «Jueves de CEOs»; formato: PLACA o CARRUSEL;
    tema: la temática de General redes o la pieza de Jueves de CEOs (nombre visible)."""
    clave = CLAVE_PLANTILLA[plantilla]
    meta = meta or {}
    pedido = {"nonce": uuid.uuid4().hex, "plantilla": clave, "tema": tema, "formato": formato,
              "planilla_id": planilla_id, "url": meta.get("url", "")}
    if clave == "redes":
        pedido["textos"] = _textos_redes(formato, tema, datos, indice, meta)
    else:
        pedido["pieza"] = PIEZAS_JUEVES[tema]
        pedido["textos"] = _textos_jueves(formato, datos, indice)
    return pedido
