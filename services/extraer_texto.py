"""Extrae texto limpio de un borrador subido (Word, PDF, texto plano o Markdown).

Lo usa «Evaluar y mejorar una pieza» para volcar el borrador en el cuadro de texto.
Todo pasa en memoria: no se guarda el archivo en disco.
"""
from __future__ import annotations

import io
import re
import unicodedata

MAX_BYTES = 10 * 1024 * 1024
ACEPTADOS = ("docx", "pdf", "txt", "md")
FORMATOS = "Word (.docx), PDF (.pdf), texto (.txt) o Markdown (.md)"


class ArchivoNoLegible(ValueError):
    """El archivo no se pudo leer; el mensaje está listo para mostrar."""


def _extension(nombre: str) -> str:
    return nombre.rsplit(".", 1)[-1].lower().strip() if "." in nombre else ""


def _docx(datos: bytes) -> str:
    from docx import Document

    try:
        doc = Document(io.BytesIO(datos))
    except Exception as e:
        raise ArchivoNoLegible("No pudimos abrir el Word. Probá guardarlo de nuevo como .docx.") from e
    partes = []
    cuerpo = doc.element.body
    # en el orden del documento: párrafos y tablas intercalados
    for el in cuerpo.iterchildren():
        etiqueta = el.tag.rsplit("}", 1)[-1]
        if etiqueta == "p":
            txt = "".join(t.text or "" for t in el.iter() if t.tag.endswith("}t")).strip()
            if not txt:
                continue
            estilo = el.find("./{*}pPr/{*}pStyle")
            nombre_estilo = (estilo.get(estilo.keys()[0]) if estilo is not None and estilo.keys() else "").lower()
            es_lista = el.find(".//{*}numPr") is not None or "list" in nombre_estilo or "lista" in nombre_estilo
            partes.append(f"- {txt}" if es_lista else txt)
        elif etiqueta == "tbl":
            for fila in el.iter("{*}tr"):
                celdas = []
                for celda in fila.iter("{*}tc"):
                    c = " ".join("".join(t.text or "" for t in p.iter() if t.tag.endswith("}t")).strip()
                                 for p in celda.iter("{*}p")).strip()
                    if c:
                        celdas.append(c)
                if celdas:
                    partes.append(" · ".join(celdas))
    return "\n\n".join(partes)


def _unir_renglones(texto: str) -> str:
    """Un PDF corta cada renglón: se vuelven a unir los que siguen la misma oración."""
    texto = re.sub(r"(\w)-\n(\w)", r"\1\2", texto)  # palabras partidas con guion al final del renglón
    salida = []
    for bloque in re.split(r"\n\s*\n", texto):
        lineas = [l.strip() for l in bloque.split("\n") if l.strip()]
        ancho = max((len(l) for l in lineas), default=0)
        actual, previa = "", ""
        for l in lineas:
            corta = len(previa) < ancho * 0.6
            cierra = previa.endswith((".", ":", "?", "!", "»", "\"", "”")) and len(previa) < ancho * 0.85
            if not actual:
                actual = l
            elif re.match(r"^([-•▪●*]|\d+[.)])\s", l) or corta or cierra:
                salida.append(actual)
                actual = l
            else:
                actual += " " + l
            previa = l
        if actual:
            salida.append(actual)
        salida.append("")
    return "\n".join(salida)


def _espaciadas(linea: str) -> str:
    """Títulos con letras espaciadas que deja un PDF: «1 7  D E  D I C I E M B R E» -> «17 DE DICIEMBRE».
    Solo si todo el renglón es de letras sueltas (las palabras van separadas por dos espacios o más)."""
    s = linea.strip()
    if len(s) < 5 or not re.fullmatch(r"\S(?: {1,3}\S)+", s):
        return linea
    if "  " not in s:  # una sola palabra espaciada: al menos 4 letras sueltas
        return s.replace(" ", "") if len(s.split(" ")) >= 4 else linea
    palabras = re.split(r" {2,}", s)
    if not all(re.fullmatch(r"\S(?: \S)*", w) for w in palabras):
        return linea
    return " ".join(w.replace(" ", "") for w in palabras)


def _pdf(datos: bytes) -> str:
    from pypdf import PdfReader

    try:
        lector = PdfReader(io.BytesIO(datos))
        if lector.is_encrypted and not lector.decrypt(""):
            raise ArchivoNoLegible("El PDF tiene contraseña. Sacásela o exportalo de nuevo sin protección.")
        paginas = [(p.extract_text() or "") for p in lector.pages]
    except ArchivoNoLegible:
        raise
    except Exception as e:
        raise ArchivoNoLegible("No pudimos abrir el PDF. Probá exportarlo de nuevo o subí el Word.") from e
    paginas = ["\n".join(_espaciadas(l) for l in pag.split("\n")) for pag in paginas]
    # encabezados y pies que se repiten arriba o abajo de casi todas las páginas (membrete, «1 / 2»): afuera
    if len(paginas) >= 2:
        clave = lambda l: re.sub(r"\d+", "#", re.sub(r"\s+", " ", l.strip().lower()))
        bordes = []
        for pag in paginas:
            ls = [l for l in pag.split("\n") if l.strip()]
            bordes.append({clave(l) for l in ls[:2] + ls[-2:]})
        cuenta: dict[str, int] = {}
        for b in bordes:
            for k in b:
                cuenta[k] = cuenta.get(k, 0) + 1
        repetidas = {k for k, n in cuenta.items() if n >= max(2, len(paginas) * 0.6) and len(k) < 90}
        paginas = ["\n".join(l for l in pag.split("\n") if clave(l) not in repetidas) for pag in paginas]
    texto = "\n\n".join(p for p in paginas if p.strip())
    if not texto.strip():
        raise ArchivoNoLegible("El PDF no tiene texto para leer (parece una imagen escaneada). "
                               "Subí el Word o pegá el texto abajo.")
    return _unir_renglones(texto)


def _plano(datos: bytes, markdown: bool) -> str:
    for cod in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texto = datos.decode(cod)
            break
        except UnicodeDecodeError:
            continue
    if markdown:
        texto = re.sub(r"^\s{0,3}#{1,6}\s*", "", texto, flags=re.M)          # títulos
        texto = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", texto)                   # imágenes
        texto = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", texto)               # links: queda el texto
        texto = re.sub(r"(\*\*|__)(.+?)\1", r"\2", texto)                    # negritas
        texto = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?!\w)", r"\1", texto)  # cursivas
        texto = re.sub(r"^\s*>\s?", "", texto, flags=re.M)                   # citas
        texto = re.sub(r"^\s*[*+]\s+", "- ", texto, flags=re.M)              # viñetas
        texto = re.sub(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", "", texto, flags=re.M)
    return texto


def limpiar(texto: str) -> str:
    texto = unicodedata.normalize("NFC", texto)
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")
    texto = texto.replace(" ", " ").replace("​", "").replace("﻿", "").replace("\t", " ")
    texto = re.sub(r"[ ]{2,}", " ", texto)
    texto = "\n".join(l.strip() for l in texto.split("\n"))
    texto = re.sub(r"\n{3,}", "\n\n", texto)
    return texto.strip()


def extraer(nombre: str, datos: bytes) -> str:
    """Devuelve el texto limpio del archivo o levanta ArchivoNoLegible con un mensaje en español."""
    ext = _extension(nombre)
    if len(datos) > MAX_BYTES:
        raise ArchivoNoLegible(f"El archivo pesa {len(datos) / 1048576:.1f} MB y el máximo es 10 MB. "
                               "Probá con el Word sin imágenes o pegá el texto abajo.")
    if ext == "doc":
        raise ArchivoNoLegible("Los .doc viejos no se pueden leer. Abrilo en Word y guardalo como .docx, "
                               f"o subilo como PDF. Se aceptan {FORMATOS}.")
    if ext not in ACEPTADOS:
        raise ArchivoNoLegible(f"Ese tipo de archivo no se puede leer. Se aceptan {FORMATOS}.")
    if not datos:
        raise ArchivoNoLegible("El archivo está vacío.")
    if ext == "docx":
        texto = _docx(datos)
    elif ext == "pdf":
        texto = _pdf(datos)
    else:
        texto = _plano(datos, markdown=ext == "md")
    texto = limpiar(texto)
    if not texto:
        raise ArchivoNoLegible("No encontramos texto en el archivo. Revisalo o pegá el texto abajo.")
    return texto
