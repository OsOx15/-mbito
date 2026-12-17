"""
Documento Oficial (Word): del texto pegado a un .docx A4 membretado con la identidad aprobada (brand_kit/).

- Encabezado en todas las páginas: logo de Ámbito a la izquierda, logo de Enfoques a la derecha y filete cobalto.
- Primera página: si hay título, bloque de portadilla (filete cobalto grueso, volanta con la fecha, título en
  Source Serif 4 Semibold y subtítulo en Source Serif 4 cursiva cobalto).
- Cuerpo en Lato, tinta azul muy oscura (la identidad no usa grises neutros), interlineado 1,45, sin justificar.
- Formateo automático del texto pegado: títulos, secciones en mayúsculas, párrafos (une los renglones cortados),
  viñetas, listas numeradas, citas (barra cobalto a la izquierda) y **negritas**.
- Pie: línea institucional y número de página; detrás, el isotipo Lente al 5 % como marca de agua.
- Las fuentes Lato y Source Serif 4 (licencia OFL, permiten incrustarse) van dentro del archivo: Word lo muestra
  igual en cualquier PC aunque no las tenga instaladas. Google Docs ya las tiene en su catálogo.

Opcional (viene prendido): antes de armar el Word, la IA corrige ortografía, puntuación y coherencia y ordena el
texto en títulos, párrafos y viñetas, sin cambiar nombres, fechas ni montos. Si una cifra no coincide con el
original, o la IA no responde, se usa el texto tal cual con el ordenamiento automático. No toca la base.
Los campos van dentro de un formulario: escribir no recarga la pantalla; solo «Generar» procesa.
"""
from __future__ import annotations

import copy
import io
import re
import uuid
from datetime import date
from functools import lru_cache
from pathlib import Path

import streamlit as st

RAIZ = Path(__file__).resolve().parent.parent
KIT = RAIZ / "brand_kit" / "assets"
FUENTES = RAIZ / "assets_esteticas" / "fuentes"

COBALTO = "022AAA"
NEGRO = "050505"  # títulos sobre claro (kit)
TINTA = "141B33"  # cuerpo: casi negro con un tinte cobalto (no gris neutro, no negro puro)

SERIF_TIT = "Source Serif 4 Semibold"  # familia legacy del archivo SourceSerif4-Semibold.ttf
SERIF = "Source Serif 4"  # cursiva de énfasis y citas
SANS = "Lato"

# (familia en Word, estilo en fontTable, archivo)
INCRUSTADAS = (
    (SANS, "embedRegular", "Lato-Regular.ttf"),
    (SANS, "embedBold", "Lato-Bold.ttf"),
    (SERIF_TIT, "embedRegular", "SourceSerif4-Semibold.ttf"),
    (SERIF, "embedItalic", "SourceSerif4-It.ttf"),
)

MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")

_VINETA = re.compile(r"^\s*(?:[-–—•·▪■●*]|•)\s+")
_NUMERO = re.compile(r"^\s*(\d{1,2}|[a-zA-Z])[.)]\s+")
_CITA = re.compile(r"^\s*(?:>|[“\"«])")
_NEGRITA = re.compile(r"\*\*(.+?)\*\*")


def fecha_larga(d: date) -> str:
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}"


# ---------------------------------------------------------------- análisis del texto pegado

def _es_titulo(linea: str, siguiente: str | None) -> bool:
    """Renglón corto, sin puntuación final, que abre un bloque de texto: se toma como título de sección."""
    t = linea.strip()
    if t.startswith("#"):
        return True
    if not t or not siguiente or len(t) > 90 or len(t.split()) > 12:
        return False
    if t[-1] in ".,;:!?…)»”\"" or _VINETA.match(t) or _NUMERO.match(t) or _CITA.match(t):
        return False
    if re.search(r"@|https?://|www\.|\.com\b", t):  # un renglón con mail o web es dato, no título
        return False
    return t[0].isupper() or t[0].isdigit()


def _es_mayusculas(t: str) -> bool:
    letras = [c for c in t if c.isalpha()]
    return len(letras) >= 3 and all(c.isupper() for c in letras) and len(t) <= 80


def analizar(texto: str) -> list[tuple[str, str]]:
    """Devuelve bloques (tipo, texto): seccion, titulo, parrafo, vineta, numero, cita."""
    lineas = [l.rstrip() for l in (texto or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    bloques: list[tuple[str, str]] = []
    abierto = False  # el último párrafo puede seguir en el renglón siguiente (texto cortado al pegar)
    for i, linea in enumerate(lineas):
        t = linea.strip()
        if not t:
            abierto = False
            continue
        siguiente = next((x.strip() for x in lineas[i + 1:] if x.strip()), None)
        previa = lineas[i - 1].strip() if i else ""  # renglón anterior: si es largo, el texto venía cortado
        if _VINETA.match(t):
            bloques.append(("vineta", _VINETA.sub("", t)))
            abierto = False
        elif _NUMERO.match(t):
            bloques.append(("numero", t))
            abierto = False
        elif _CITA.match(t):
            cita = t.lstrip(">").strip()
            if cita.startswith('"'):  # comillas rectas → tipográficas
                cita = "“" + cita[1:]
                cita = cita[:-1] + "”" if cita.endswith('"') else cita.replace('"', "”", 1)
            bloques.append(("cita", cita))
            abierto = False
        elif _es_mayusculas(t) and siguiente:
            bloques.append(("seccion", t))
            abierto = False
        elif abierto and bloques and bloques[-1][0] in ("parrafo", "cita", "vineta", "numero") \
                and (t[0].islower() or (bloques[-1][1][-1] not in ".!?:;…»”\"" and len(previa) >= 55
                                        and not (len(t) <= 50 and _es_titulo(t, siguiente)))):
            tipo, previo = bloques[-1]
            bloques[-1] = (tipo, previo + " " + t)
        elif _es_titulo(t, siguiente):
            bloques.append(("titulo", t.lstrip("#").strip()))
            abierto = False
        else:
            bloques.append(("parrafo", t))
        abierto = bloques[-1][0] in ("parrafo", "cita", "vineta", "numero")
    return bloques


# ---------------------------------------------------------------- XML de Word

def _qn(tag: str) -> str:
    from docx.oxml.ns import qn
    return qn(tag)


def _el(tag: str, **attrs):
    from docx.oxml import OxmlElement
    e = OxmlElement(tag)
    for k, v in attrs.items():
        e.set(_qn(k), str(v))
    return e


def _borde(p, lado: str, color: str, octavos: int, espacio: int = 4) -> None:
    """Filete de párrafo (lado: top, bottom, left). Grosor en octavos de punto."""
    ppr = p._p.get_or_add_pPr()
    pbdr = ppr.find(_qn("w:pBdr"))
    if pbdr is None:
        pbdr = _el("w:pBdr")
        # pBdr va antes de shd/tabs/spacing/ind/jc en el orden del esquema
        siguientes = [ppr.find(_qn(t)) for t in ("w:shd", "w:tabs", "w:spacing", "w:ind", "w:jc")]
        ancla = next((s for s in siguientes if s is not None), None)
        if ancla is not None:
            ancla.addprevious(pbdr)
        else:
            ppr.append(pbdr)
    pbdr.append(_el(f"w:{lado}", **{"w:val": "single", "w:sz": octavos, "w:space": espacio, "w:color": color}))


def _run(p, texto: str, fuente: str, pt: float, color: str, negrita=False, cursiva=False, mayus=False,
         tracking_pt: float = 0):
    from docx.shared import Pt, RGBColor
    r = p.add_run(texto)
    f = r.font
    f.name = fuente
    f.size = Pt(pt)
    f.bold = negrita
    f.italic = cursiva
    f.all_caps = mayus
    f.color.rgb = RGBColor.from_string(color)
    rpr = r._r.get_or_add_rPr()
    rfonts = rpr.find(_qn("w:rFonts"))
    for att in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(_qn(att), fuente)
    if tracking_pt:
        rpr.append(_el("w:spacing", **{"w:val": int(tracking_pt * 20)}))
    return r


def _texto_con_negritas(p, texto: str, fuente: str, pt: float, color: str, cursiva=False) -> None:
    pos = 0
    for m in _NEGRITA.finditer(texto):
        if m.start() > pos:
            _run(p, texto[pos:m.start()], fuente, pt, color, cursiva=cursiva)
        _run(p, m.group(1), fuente, pt, color, negrita=True, cursiva=cursiva)
        pos = m.end()
    if pos < len(texto):
        _run(p, texto[pos:], fuente, pt, color, cursiva=cursiva)


def _formato(p, antes=0.0, despues=0.0, interlineado: float | None = None, izq_mm=0.0, sangria_mm=0.0,
             con_siguiente=False) -> None:
    from docx.shared import Mm, Pt
    pf = p.paragraph_format
    pf.space_before = Pt(antes)
    pf.space_after = Pt(despues)
    if interlineado:
        pf.line_spacing = interlineado
    if izq_mm:
        pf.left_indent = Mm(izq_mm)
    if sangria_mm:
        pf.first_line_indent = Mm(sangria_mm)
    pf.keep_with_next = con_siguiente
    pf.widow_control = True


def _campo(p, instruccion: str, fuente: str, pt: float, color: str, negrita=False) -> None:
    """Campo de Word (PAGE, NUMPAGES) con un valor provisorio que Word recalcula al abrir."""
    for tipo in ("begin", None, "separate", "1", "end"):
        r = _run(p, "", fuente, pt, color, negrita=negrita, tracking_pt=1)
        if tipo in ("begin", "separate", "end"):
            r._r.append(_el("w:fldChar", **{"w:fldCharType": tipo}))
        elif tipo is None:
            it = _el("w:instrText")
            it.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            it.text = f" {instruccion} "
            r._r.append(it)
        else:
            r.text = tipo


@lru_cache(maxsize=1)
def _marca_agua_png() -> bytes:
    """Isotipo Lente cobalto al 5 % de opacidad (el alfa va dentro del PNG: Word y Google Docs lo respetan)."""
    from PIL import Image
    im = Image.open(KIT / "tramas" / "lente_isotipo_azul.png").convert("RGBA")
    im.thumbnail((1100, 1100))
    alfa = im.getchannel("A").point(lambda a: int(a * 0.05))
    im.putalpha(alfa)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _anclar_detras(run, x_mm: float, y_mm: float) -> None:
    """Convierte la imagen en línea del run en una imagen flotante detrás del texto, ubicada respecto de la página."""
    from docx.shared import Mm
    inline = run._r.find(".//" + _qn("wp:inline"))
    ext = inline.find(_qn("wp:extent"))
    grafico = inline.find(_qn("a:graphic"))
    docpr = inline.find(_qn("wp:docPr"))
    anchor = _el("wp:anchor")
    for k, v in dict(distT=0, distB=0, distL=0, distR=0, simplePos=0, relativeHeight=0, behindDoc=1, locked=1,
                     layoutInCell=1, allowOverlap=1).items():
        anchor.set(k, str(v))
    sp = _el("wp:simplePos")
    sp.set("x", "0")
    sp.set("y", "0")
    anchor.append(sp)
    for eje, valor in (("H", x_mm), ("V", y_mm)):
        pos = _el(f"wp:position{eje}")
        pos.set("relativeFrom", "page")
        off = _el("wp:posOffset")
        off.text = str(int(Mm(valor)))
        pos.append(off)
        anchor.append(pos)
    anchor.append(copy.deepcopy(ext))
    ef = _el("wp:effectExtent")
    for k in ("l", "t", "r", "b"):
        ef.set(k, "0")
    anchor.append(ef)
    anchor.append(_el("wp:wrapNone"))
    anchor.append(copy.deepcopy(docpr))
    anchor.append(_el("wp:cNvGraphicFramePr"))
    anchor.append(copy.deepcopy(grafico))
    inline.getparent().replace(inline, anchor)


def _incrustar_fuentes(doc) -> None:
    """Mete Lato y Source Serif 4 dentro del .docx (fuentes ofuscadas según ECMA-376, parte 1, 17.8.1)."""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    from lxml import etree

    tabla = next(r.target_part for r in doc.part.rels.values() if r.reltype == RT.FONT_TABLE)
    raiz = etree.fromstring(tabla.blob)
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    rns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    por_familia: dict[str, etree._Element] = {}
    for nodo in raiz.findall(f"{{{w}}}font"):
        por_familia[nodo.get(f"{{{w}}}name")] = nodo
    for n, (familia, estilo, archivo) in enumerate(INCRUSTADAS, start=1):
        datos = bytearray((FUENTES / archivo).read_bytes())
        guid = str(uuid.uuid4()).upper()
        clave = bytes.fromhex(guid.replace("-", ""))[::-1]
        for i in range(32):
            datos[i] ^= clave[i % 16]
        parte = Part(PackURI(f"/word/fonts/font{n}.odttf"), "application/vnd.openxmlformats-officedocument.obfuscatedFont",
                     bytes(datos), doc.part.package)
        rid = tabla.relate_to(parte, RT.FONT)
        nodo = por_familia.get(familia)
        if nodo is None:
            nodo = etree.SubElement(raiz, f"{{{w}}}font", {f"{{{w}}}name": familia})
            etree.SubElement(nodo, f"{{{w}}}charset", {f"{{{w}}}val": "00"})
            etree.SubElement(nodo, f"{{{w}}}family", {f"{{{w}}}val": "roman" if "Serif" in familia else "swiss"})
            etree.SubElement(nodo, f"{{{w}}}pitch", {f"{{{w}}}val": "variable"})
            por_familia[familia] = nodo
        etree.SubElement(nodo, f"{{{w}}}{estilo}", {f"{{{rns}}}id": rid, f"{{{w}}}fontKey": "{" + guid + "}"})
    tabla._blob = etree.tostring(raiz, xml_declaration=True, encoding="UTF-8", standalone=True)
    ajustes = doc.settings.element
    ajustes.insert(0, _el("w:embedTrueTypeFonts"))


# ---------------------------------------------------------------- documento

def generar_docx(texto: str, titulo: str = "", subtitulo: str = "", fecha: date | None = None,
                 incrustar: bool = True, bloques: list[tuple[str, str]] | None = None) -> bytes:
    from docx import Document
    from docx.enum.text import WD_TAB_ALIGNMENT
    from docx.shared import Mm, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(25)
    sec.top_margin, sec.bottom_margin = Mm(34), Mm(28)
    sec.header_distance, sec.footer_distance = Mm(13), Mm(12)
    ancho = 210 - 50  # mm de caja de texto

    # estilo base: Lato, tinta, 1,45
    normal = doc.styles["Normal"]
    normal.font.name = SANS
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor.from_string(TINTA)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(_qn("w:rFonts"))
    for att in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(_qn(att), SANS)
    normal.paragraph_format.line_spacing = 1.45
    normal.paragraph_format.space_after = Pt(8)

    # los estilos de encabezado y pie traen tabulaciones propias (centro y derecha) que corren los logos
    for nombre in ("Header", "Footer"):
        if nombre in [st_.name for st_ in doc.styles]:
            doc.styles[nombre].paragraph_format.tab_stops.clear_all()

    # encabezado: ámbito a la izquierda, Enfoques a la derecha, filete cobalto
    cab = sec.header.paragraphs[0]
    _formato(cab, despues=0)
    cab.paragraph_format.line_spacing = 1.0
    cab.paragraph_format.tab_stops.add_tab_stop(Mm(ancho), WD_TAB_ALIGNMENT.RIGHT)
    cab.add_run().add_picture(str(KIT / "logo_ambito_azul.png"), height=Mm(6.2))
    cab.add_run("\t")
    cab.add_run().add_picture(str(KIT / "logo_enfoques_azul.png"), height=Mm(3.1))
    _borde(cab, "bottom", COBALTO, 6, espacio=7)

    # pie: línea institucional + número de página; marca de agua detrás
    pie = sec.footer.paragraphs[0]
    _formato(pie, despues=0)
    pie.paragraph_format.line_spacing = 1.0
    pie.paragraph_format.tab_stops.add_tab_stop(Mm(ancho), WD_TAB_ALIGNMENT.RIGHT)
    _borde(pie, "top", COBALTO, 4, espacio=6)
    _run(pie, "ámbito", SANS, 7.5, COBALTO, negrita=True, tracking_pt=0.6)
    _run(pie, "  ·  Enfoques  |  ambito.com", SANS, 7.5, COBALTO, tracking_pt=0.6)
    pie.add_run("\t")
    _campo(pie, "PAGE", SANS, 7.5, COBALTO, negrita=True)
    _run(pie, " / ", SANS, 7.5, COBALTO, tracking_pt=1)
    _campo(pie, "NUMPAGES", SANS, 7.5, COBALTO)
    marca = sec.footer.add_paragraph()
    _formato(marca, despues=0)
    marca.paragraph_format.line_spacing = Pt(1)
    r = marca.add_run()
    r.add_picture(io.BytesIO(_marca_agua_png()), width=Mm(96))
    _anclar_detras(r, 210 - 96 - 12, 297 - 71 - 20)

    # portadilla (solo si hay título)
    titulo, subtitulo = (titulo or "").strip(), (subtitulo or "").strip()
    if titulo:
        vol = doc.add_paragraph()
        _formato(vol, antes=0, despues=10, interlineado=1.0)
        _borde(vol, "top", COBALTO, 24, espacio=12)
        _run(vol, fecha_larga(fecha) if fecha else "Documento oficial", SANS, 8.5, COBALTO, negrita=True, mayus=True,
             tracking_pt=1.7)
        tit = doc.add_paragraph()
        _formato(tit, despues=4 if subtitulo else 18, interlineado=1.05, con_siguiente=True)
        _run(tit, titulo, SERIF_TIT, 25, NEGRO)
        if subtitulo:
            sub = doc.add_paragraph()
            _formato(sub, despues=20, interlineado=1.1, con_siguiente=True)
            _run(sub, subtitulo, SERIF, 16, COBALTO, cursiva=True)
    elif fecha or subtitulo:
        vol = doc.add_paragraph()
        _formato(vol, despues=14, interlineado=1.0)
        partes = [fecha_larga(fecha)] if fecha else []
        partes += [subtitulo] if subtitulo else []
        _run(vol, "  ·  ".join(partes), SANS, 8.5, COBALTO, negrita=True, mayus=True, tracking_pt=1.7)

    # cuerpo
    bloques = bloques or analizar(texto)
    for n, (tipo, t) in enumerate(bloques):
        siguiente = bloques[n + 1][0] if n + 1 < len(bloques) else None
        p = doc.add_paragraph()
        if tipo == "titulo":
            _formato(p, antes=14 if n else 0, despues=6, interlineado=1.1, con_siguiente=True)
            _run(p, t, SERIF_TIT, 14, NEGRO)
        elif tipo == "seccion":
            _formato(p, antes=16 if n else 0, despues=6, interlineado=1.2, con_siguiente=True)
            _run(p, t, SANS, 8.5, COBALTO, negrita=True, mayus=True, tracking_pt=1.7)
        elif tipo in ("vineta", "numero"):
            _formato(p, despues=8 if siguiente not in ("vineta", "numero") else 3, izq_mm=7, sangria_mm=-7)
            p.paragraph_format.tab_stops.add_tab_stop(Mm(7))
            if tipo == "vineta":
                _run(p, "■", SANS, 6.5, COBALTO)
                cuerpo = t
            else:
                m = _NUMERO.match(t)
                _run(p, m.group(1) + ".", SANS, 10.5, COBALTO, negrita=True)
                cuerpo = t[m.end():]
            p.add_run("\t")
            _texto_con_negritas(p, cuerpo, SANS, 10.5, TINTA)
        elif tipo == "cita":
            _formato(p, antes=6, despues=12, interlineado=1.3, izq_mm=6)
            _borde(p, "left", COBALTO, 18, espacio=12)
            _texto_con_negritas(p, t, SERIF, 13, NEGRO, cursiva=True)
        else:
            _formato(p, despues=8)
            _texto_con_negritas(p, t, SANS, 10.5, TINTA)

    props = doc.core_properties
    props.title = titulo or "Documento oficial"
    props.subject = subtitulo
    props.author = props.last_modified_by = "Ámbito"
    props.comments = ""
    props.keywords = "Ámbito · Enfoques"
    if incrustar:
        _incrustar_fuentes(doc)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def nombre_archivo(titulo: str) -> str:
    import unicodedata
    base = unicodedata.normalize("NFKD", titulo or "documento").encode("ascii", "ignore").decode()
    base = re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_").lower()[:60]
    return f"ambito_{base or 'documento'}.docx"


# ---------------------------------------------------------------- corrección y orden con IA

TIPOS_BLOQUE = ("seccion", "titulo", "parrafo", "vineta", "numero", "cita")
_CIFRA = re.compile(r"\d+(?:[.,]\d+)*")

SISTEMA_ORDEN = """Sos editor de un documento institucional de Ámbito (diario argentino de economía y negocios).
Recibís un texto pegado por un directivo: puede venir corrido, sin párrafos o con errores.
Devolvelo corregido y ordenado como bloques para un documento formal.

CORREGÍ: ortografía, tildes, puntuación, concordancia y coherencia gramatical. Español rioplatense formal.
NO CAMBIES: el sentido, el tono, los datos ni el orden de las ideas. Copiá EXACTOS los nombres propios, empresas,
fechas, horarios, montos, porcentajes, cifras, siglas, links y mails. No agregues información, opiniones,
saludos ni conclusiones que no estén. No resumas ni recortes: todo el contenido tiene que estar.

ORDENÁ en bloques:
- "seccion": rótulo corto de sección (2 a 5 palabras), solo si el texto tiene partes claras.
- "titulo": subtítulo de un apartado, corto, sin punto final.
- "parrafo": párrafos de 2 a 5 oraciones; separá las ideas distintas en párrafos distintos.
- "vineta": cada elemento de una enumeración (requisitos, beneficios, ítems); sin el guion ni el punto inicial.
- "numero": pasos o puntos en orden; el texto empieza con "1. ", "2. ", etc.
- "cita": solo frases textuales entre comillas que ya estén en el original, con sus comillas tipográficas (“ ”)
  y corregidas (tildes, mayúscula inicial). Si la cita tiene autor, el autor va en el párrafo anterior.
Cada parte del texto va en UN solo bloque: nunca repitas una frase en dos bloques.
No uses negritas salvo que el original ya marque algo con **doble asterisco**.
No pongas el título general del documento como bloque: va aparte."""

ESQUEMA_ORDEN = {
    "type": "object",
    "properties": {"bloques": {"type": "array", "items": {
        "type": "object",
        "properties": {"tipo": {"type": "string", "enum": list(TIPOS_BLOQUE)}, "texto": {"type": "string"}},
        "required": ["tipo", "texto"]}}},
    "required": ["bloques"],
}


def _cifras(texto: str) -> set[str]:
    """Cifras del texto normalizadas (1.500.000 y 1500000 cuentan igual)."""
    return {re.sub(r"[.,]", "", c) for c in _CIFRA.findall(texto or "") if len(re.sub(r"[.,]", "", c)) >= 2}


PLAZO_IA = 45  # segundos: pasado ese tiempo el Word sale igual, con el texto tal cual


def ordenar_con_ia(texto: str, on_espera=None, plazo: float = PLAZO_IA) -> tuple[list[tuple[str, str]] | None, str]:
    """Corrige y ordena el texto con la IA. Devuelve (bloques, aviso). Si la IA falla, tarda más de `plazo` o
    cambia una cifra, devuelve (None, aviso) y el Word se arma con el texto original y el ordenamiento automático.
    Nunca levanta: la descarga no puede depender de la IA."""
    import concurrent.futures as cf
    import logging

    from services import ai_client

    try:
        from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx
        ctx = get_script_run_ctx()
    except Exception:
        add_script_run_ctx = ctx = None

    def _pedir():
        return ai_client.pedir_json(SISTEMA_ORDEN, f"TEXTO:\n{texto[:60000]}", ESQUEMA_ORDEN, perfil="comercial",
                                    temperatura=0.2, max_tokens=16384, on_espera=on_espera)

    sin_ia = "armamos el Word con tu texto tal cual, ordenado automáticamente."
    pool = cf.ThreadPoolExecutor(max_workers=1)
    try:
        if ctx is not None and add_script_run_ctx is not None:
            futuro = pool.submit(lambda: (add_script_run_ctx(None, ctx), _pedir())[1])
        else:
            futuro = pool.submit(_pedir)
        datos, _ = futuro.result(timeout=plazo)
    except cf.TimeoutError:
        logging.warning("Documento oficial: el corrector tardó más de %ss; sale sin IA", plazo)
        return None, f"El corrector tardaba demasiado: {sin_ia}"
    except ai_client.MotorNoDisponible:
        return None, f"El corrector no respondió: {sin_ia}"
    except Exception:
        logging.exception("Documento oficial: falló el corrector; sale sin IA")
        return None, f"El corrector tuvo un problema: {sin_ia}"
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if not isinstance(datos, dict):
        return None, f"El corrector devolvió algo inesperado: {sin_ia}"
    bloques: list[tuple[str, str]] = []
    for b in datos.get("bloques") or []:
        if not isinstance(b, dict):
            continue
        tipo, t = str(b.get("tipo", "")).strip(), " ".join(str(b.get("texto", "")).split())
        if not t or tipo not in TIPOS_BLOQUE:
            continue
        if tipo == "numero" and not _NUMERO.match(t):
            t = f"{sum(1 for x, _ in bloques if x == 'numero') + 1}. {t}"
        if tipo == "vineta":
            t = _VINETA.sub("", t)
        bloques.append((tipo, t))
    if not bloques:
        return None, "El corrector no devolvió texto: armamos el Word con tu texto tal cual."
    faltan = _cifras(texto) - _cifras(" ".join(t for _, t in bloques))
    if faltan:
        return None, ("El corrector cambiaba alguna cifra (" + ", ".join(sorted(faltan)[:3]) + "): para no alterar "
                      "datos, armamos el Word con tu texto tal cual, ordenado automáticamente.")
    largo_orig, largo_nuevo = len(texto.split()), sum(len(t.split()) for _, t in bloques)
    if largo_orig > 40 and largo_nuevo < largo_orig * 0.7:
        return None, "El corrector recortaba contenido: armamos el Word con tu texto tal cual, ordenado automáticamente."
    return bloques, ""


def bloques_a_texto(bloques: list[tuple[str, str]]) -> str:
    """Vista previa legible del texto corregido."""
    out = []
    for tipo, t in bloques:
        out.append(t.upper() if tipo == "seccion" else f"• {t}" if tipo == "vineta" else t)
    return "\n\n".join(out)


# ---------------------------------------------------------------- pantalla

def mostrar() -> None:
    """Fragmento propio: al generar solo se vuelve a dibujar esta pestaña, no toda la app."""
    _pantalla()


@st.fragment
def _pantalla() -> None:
    import logging

    s = st.session_state
    with st.container(border=True, key="doc_form"):
        st.markdown('<div class="amb-pp-listo"><b>Documento oficial en Word</b><span>Pegá el texto y descargá un '
                    '.docx A4 membretado con los logos de Ámbito y Enfoques, listo para enviar.</span></div>',
                    unsafe_allow_html=True)
        # Todo dentro de un formulario: escribir y tocar campos es local; recién «Generar» manda los datos.
        with st.form("doc_formulario", border=False, enter_to_submit=False):
            st.text_input("Título del documento (opcional)", key="doc_titulo",
                          placeholder="Ej.: Propuesta de alianza editorial 2027")
            st.text_area("Pegá acá el texto", key="doc_texto", height=320,
                         placeholder="Pegá el texto tal cual, aunque venga corrido o con errores: lo corregimos y lo "
                                     "ordenamos en títulos, párrafos y viñetas sin cambiar nombres, fechas ni montos.")
            c1, c2 = st.columns([1, 1.4], gap="large")
            with c1:
                st.checkbox("Poner fecha", key="doc_con_fecha", value=True)
                st.date_input("Fecha", key="doc_fecha", value=date.today(), format="DD/MM/YYYY",
                              label_visibility="collapsed")
            with c2:
                st.text_input("Subtítulo breve (opcional)", key="doc_subtitulo", max_chars=120,
                              placeholder="Ej.: Documento para el directorio")
            st.toggle("Corregir y ordenar el texto con IA", key="doc_ia", value=True,
                      help="Corrige ortografía, puntuación y coherencia y arma subtítulos, párrafos y viñetas. "
                           "Nombres, fechas y montos quedan exactos.")
            generar = st.form_submit_button("Generar Word Membretado (.docx)", type="primary", key="doc_generar",
                                            icon=":material/description:")
    if generar:
        texto = s.get("doc_texto", "")
        if not texto.strip():
            s.pop("doc_resultado", None)
            st.warning("Primero pegá el texto.")
            return
        titulo, subtitulo = s.get("doc_titulo", ""), s.get("doc_subtitulo", "")
        fecha = s.get("doc_fecha") if s.get("doc_con_fecha", True) else None
        bloques, aviso = None, ""
        with st.status("Preparando el documento…", expanded=False) as estado:
            if s.get("doc_ia", True):
                estado.update(label="Corrigiendo y ordenando el texto…")
                bloques, aviso = ordenar_con_ia(
                    texto, on_espera=lambda: estado.update(label="El corrector está tardando: probamos otro motor…"))
            estado.update(label="Armando el Word…")
            try:
                try:
                    datos = generar_docx(texto, titulo, subtitulo, fecha, bloques=bloques)
                except Exception:
                    if not bloques:
                        raise
                    logging.exception("Documento oficial: falló con el texto corregido; reintento con el original")
                    bloques, aviso = None, "No pudimos usar el texto corregido: armamos el Word con tu texto tal cual."
                    datos = generar_docx(texto, titulo, subtitulo, fecha)
            except Exception:
                logging.exception("Documento oficial: no se pudo armar el .docx")
                estado.update(label="No pudimos armar el Word", state="error")
                st.error("No pudimos armar el Word. Probá de nuevo; si sigue, avisá al equipo.")
                return
            estado.update(label="Listo", state="complete")
        s["doc_resultado"] = {"datos": datos, "nombre": nombre_archivo(titulo or texto[:40]), "aviso": aviso,
                              "bloques": bloques or analizar(texto), "corregido": bool(bloques)}
    r = s.get("doc_resultado")
    if not r:
        st.caption("Completá los campos y tocá «Generar». Escribir no recarga la pantalla.")
        return
    st.download_button("Descargar Word Membretado (.docx)", r["datos"], r["nombre"], type="primary", key="doc_dl",
                       icon=":material/download:", on_click="ignore",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    if r["aviso"]:
        st.info(r["aviso"])
    tipos = [t for t, _ in r["bloques"]]
    nombres = (("parrafo", "párrafo", "párrafos"), ("titulo", "título", "títulos"), ("seccion", "sección", "secciones"),
               ("vineta", "viñeta", "viñetas"), ("numero", "punto numerado", "puntos numerados"),
               ("cita", "cita", "citas"))
    resumen = [f"{tipos.count(k)} {uno if tipos.count(k) == 1 else varios}" for k, uno, varios in nombres if tipos.count(k)]
    st.caption(("Texto corregido y ordenado: " if r["corregido"] else "Detectamos ") + ", ".join(resumen)
               + ". Hoja A4 con las fuentes de la marca incluidas. Si cambiás algo, volvé a tocar «Generar».")
    if r["corregido"]:
        with st.expander("Ver el texto corregido"):
            st.text(bloques_a_texto(r["bloques"]))
