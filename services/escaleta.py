"""Escaleta de edición para video a partir de una entrevista larga (hasta 60+ min).

Flujo: transcripción con hablantes (Deepgram, con respaldo Groq Whisper por tramos; ver
momentos_entrevista.transcribir_con_respaldo) → la IA (cascada central, perfil «audio») elige de 7 a 11 bloques
cronológicos por NÚMERO DE LÍNEA → acá se reconstruyen los timecodes exactos y las palabras de entrada y salida desde
la transcripción (los cortes caen siempre en el borde de una intervención, que es una pausa de la voz) → PDF A4.
"""
from __future__ import annotations

import datetime as dt
import io
import logging
from pathlib import Path

log = logging.getLogger(__name__)

FORMATOS = ("Jueves de CEOs - YouTube 16:9", "Especial Ámbito Financiero", "Mano a Mano")
RECURSOS = ("Plano base", "Punch-in 107%", "B-roll", "Plano de escucha", "Plano doble")
MARGEN_IN, MARGEN_OUT = 0.25, 0.45  # aire antes del IN y después del OUT, para no comerse sílabas

CARPETA = Path(__file__).resolve().parent.parent
FUENTES = CARPETA / "assets_esteticas" / "fuentes"
LOGO = CARPETA / "assets_esteticas" / "logos" / "ambito_financiero_azul.png"
CELESTE, BLANCO, CARBON, AZUL, GRIS = "#BAE6FD", "#FFFFFF", "#0F172A", "#004B93", "#64748B"

ESQUEMA = {
    "type": "object",
    "properties": {
        "titulo_pieza": {"type": "string"},
        "resumen": {"type": "string"},
        "bloques": {"type": "array", "items": {"type": "object", "properties": {
            "titulo": {"type": "string"},
            "linea_desde": {"type": "integer"},
            "linea_hasta": {"type": "integer"},
            "por_que": {"type": "string"},
            "recurso": {"type": "string", "enum": list(RECURSOS)},
            "zocalo": {"type": "string"},
        }, "required": ["titulo", "linea_desde", "linea_hasta", "por_que", "recurso", "zocalo"]}},
        "soundbites": {"type": "array", "items": {"type": "object", "properties": {
            "linea": {"type": "integer"}, "cita": {"type": "string"}, "uso": {"type": "string"},
        }, "required": ["linea", "cita", "uso"]}},
        "descartes": {"type": "array", "items": {"type": "object", "properties": {
            "linea_desde": {"type": "integer"}, "linea_hasta": {"type": "integer"}, "motivo": {"type": "string"},
        }, "required": ["linea_desde", "linea_hasta", "motivo"]}},
        "zocalos_institucionales": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["titulo_pieza", "resumen", "bloques", "soundbites", "descartes", "zocalos_institucionales"],
}

SISTEMA = """Sos el editor de video de Ámbito Financiero. Armás la escaleta de corte de una entrevista para el formato \
«{formato}». Duración objetivo del corte: {objetivo} minutos (tolerancia ±10 %).
Recibís la transcripción con una intervención por línea: `N [MM:SS] H#: texto`.
Reglas:
- Elegí entre 7 y 11 bloques, en orden cronológico, sin superponerse. Cada bloque va de una línea a otra (inclusive) y \
tiene que ser una idea completa: que arranque donde arranca la respuesta y termine donde la frase cierra. Nunca cortes \
a mitad de una idea.
- La suma de los bloques tiene que acercarse a la duración objetivo. Usá los [MM:SS] para calcularla.
- Priorizá: definiciones fuertes, datos y cifras, anuncios, anécdotas concretas y opiniones sobre la coyuntura. \
Descartá saludos, repreguntas, muletillas, repeticiones y tramos técnicos o fuera de tema.
- El primer bloque es el gancho: lo más fuerte o lo más noticioso. El último, un cierre limpio.
- Recurso visual por bloque: «Punch-in 107%» para disimular un salto entre bloques consecutivos del mismo plano, \
«B-roll» cuando se habla de productos, lugares o cifras, «Plano de escucha» para las preguntas o reacciones del \
periodista, «Plano doble» para el ida y vuelta, «Plano base» para el resto. Alterná para que no haya dos saltos \
iguales seguidos.
- Zócalo por bloque: una frase corta y periodística (máx. 60 caracteres) con la idea del bloque.
- Soundbites: 4 o 5 frases LITERALES y textuales (copiadas tal cual de la transcripción), con su número de línea y \
para qué sirven (redes, apertura, título).
- Descartes: los tramos largos que quedan afuera y por qué, con sus líneas.
- Zócalos institucionales: el nombre y cargo del entrevistado y el de la empresa, tal como se nombran en la \
entrevista o en los datos que te paso. Si el nombre no aparece, poné solo cargo y empresa: nunca corchetes ni \
textos de relleno como [Nombre].
- No inventes datos ni frases. Escribí en español rioplatense."""


def _tc(segundos: float, horas: bool = True) -> str:
    s = max(0, int(round(segundos)))
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}" if horas else f"{s // 60:02d}:{s % 60:02d}"


def _palabras(texto: str, n: int, final: bool) -> str:
    p = texto.split()
    return ("…" + " ".join(p[-n:])) if final and len(p) > n else (" ".join(p[:n]) + ("…" if len(p) > n else ""))


_CIERRE = (".", "?", "!", "…", "»", '"')


def _ajustar_a_frases(d: int, h: int, bl: list[dict], tope_atras: int, tope_adelante: int) -> tuple[int, int]:
    """Si el bloque arranca a mitad de oración (la línea anterior, del mismo hablante, no cerró con punto), retrocede
    hasta el inicio de la frase; si termina sin cerrar, avanza hasta el punto. Máximo 2 líneas para cada lado."""
    for _ in range(2):
        if d - 1 > tope_atras and bl[d - 1]["hablante"] == bl[d]["hablante"] and \
                not bl[d - 1]["texto"].rstrip().endswith(_CIERRE):
            d -= 1
    for _ in range(2):
        if h + 1 < tope_adelante and bl[h + 1]["hablante"] == bl[h]["hablante"] and \
                not bl[h]["texto"].rstrip().endswith(_CIERRE):
            h += 1
    return d, h


def armar(bloques_tx: list[dict], formato: str, objetivo_min: int, entrevistado: str, enfoque: str = "",
          on_espera=None) -> dict:
    """Pide la escaleta a la cascada de IA y la completa con tiempos reales. Levanta MotorNoDisponible."""
    import momentos_entrevista as me
    from services import ai_client

    ultimo = len(bloques_tx) - 1
    contenido = (f"Entrevistado / empresa: {entrevistado or 'no informado'}\n"
                 f"Duración total del audio: {_tc(bloques_tx[-1]['fin'])}\n\n"
                 f"<transcripcion>\n{me.transcripcion_compacta(bloques_tx)}\n</transcripcion>\n\n"
                 + me.bloque_enfoque(enfoque) + me.nota_sin_hablantes(bloques_tx)
                 + f"Armá la escaleta de unos {objetivo_min} minutos.")
    datos, motor = ai_client.pedir_json(SISTEMA.format(formato=formato, objetivo=objetivo_min), contenido, ESQUEMA,
                                        perfil="audio", max_tokens=12000, on_espera=on_espera)
    lim = lambda n: min(max(int(n), 0), ultimo)  # noqa: E731
    elegidos, total = [], 0.0
    pedidos = sorted(datos.get("bloques") or [], key=lambda x: int(x.get("linea_desde", 0)))
    for i, b in enumerate(pedidos):
        d, h = sorted((lim(b["linea_desde"]), lim(b["linea_hasta"])))
        sig = lim(pedidos[i + 1]["linea_desde"]) if i + 1 < len(pedidos) else ultimo + 1
        d, h = _ajustar_a_frases(d, h, bloques_tx, elegidos[-1]["_hasta"] if elegidos else -1, sig)
        if elegidos and d <= elegidos[-1]["_hasta"]:  # se superpone con el anterior: arranca después
            d = elegidos[-1]["_hasta"] + 1
            if d > h:
                continue
        ini = max(0.0, bloques_tx[d]["inicio"] - MARGEN_IN)
        if elegidos and ini < elegidos[-1]["out"]:  # bloques pegados: el margen no se pisa con el anterior
            ini = elegidos[-1]["out"]
        fin = bloques_tx[h]["fin"] + MARGEN_OUT
        texto = " ".join(x["texto"] for x in bloques_tx[d:h + 1])
        elegidos.append({**b, "_desde": d, "_hasta": h, "in": ini, "out": fin, "dur": fin - ini,
                         "entra": _palabras(bloques_tx[d]["texto"], 7, False),
                         "sale": _palabras(bloques_tx[h]["texto"], 7, True), "texto": texto})
        total += fin - ini
    pos = 0.0
    for b in elegidos:  # dónde cae cada bloque en la línea de tiempo del corte
        b["tl_in"], pos = pos, pos + b["dur"]
        b["tl_out"] = pos
    sbs = []
    for sb in datos.get("soundbites") or []:
        n = lim(sb.get("linea", 0))
        cerca = " ".join(x["texto"] for x in bloques_tx[max(0, n - 1):n + 2])
        literal = me.frase_en_texto(sb.get("cita", ""), me.palabras(cerca))
        sbs.append({**sb, "tc": _tc(bloques_tx[n]["inicio"]), "literal": literal})
    desc = []
    for x in datos.get("descartes") or []:
        d, h = sorted((lim(x["linea_desde"]), lim(x["linea_hasta"])))
        desc.append({**x, "in": bloques_tx[d]["inicio"], "out": bloques_tx[h]["fin"]})
    return {"titulo_pieza": datos.get("titulo_pieza", ""), "resumen": datos.get("resumen", ""),
            "bloques": elegidos, "soundbites": sbs, "descartes": desc,
            "zocalos_institucionales": datos.get("zocalos_institucionales") or [],
            "total": total, "objetivo": objetivo_min * 60,
            "fuera_de_rango": abs(total - objetivo_min * 60) > 0.1 * objetivo_min * 60, "duracion_audio": bloques_tx[-1]["fin"],
            "formato": formato, "entrevistado": entrevistado, "enfoque": enfoque, "motor": motor,
            "generado": dt.datetime.now().strftime("%d/%m/%Y %H:%M")}


# ---------------------------------------------------------------- PDF

def _fuentes() -> tuple[str, str, str]:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    try:
        for nombre, archivo in (("Lato", "Lato-Regular.ttf"), ("Lato-Bold", "Lato-Bold.ttf"),
                                ("Lato-Black", "Lato-Black.ttf")):
            if nombre not in pdfmetrics.getRegisteredFontNames():
                pdfmetrics.registerFont(TTFont(nombre, str(FUENTES / archivo)))
        return "Lato", "Lato-Bold", "Lato-Black"
    except Exception:  # noqa: BLE001 - sin Lato, Helvetica
        return "Helvetica", "Helvetica-Bold", "Helvetica-Bold"


def pdf(e: dict) -> bytes:
    """El PDF A4 de la escaleta: ficha técnica, mapa de bloques y guía de montaje, zócalos y descarte."""
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)

    reg, bold, black = _fuentes()
    c_cel, c_car, c_azul, c_gris = (colors.HexColor(x) for x in (CELESTE, CARBON, AZUL, GRIS))
    st = lambda n, **k: ParagraphStyle(n, fontName=k.pop("f", reg), fontSize=k.pop("s", 9), leading=k.pop("l", 12.5),  # noqa: E731
                                       textColor=k.pop("c", c_car), **k)
    s_tit, s_h, s_txt, s_peq = (st("t", f=black, s=19, l=23), st("h", f=bold, s=12.5, l=16, spaceBefore=10,
                                spaceAfter=6, c=c_azul), st("x"), st("p", s=7.6, l=10, c=c_gris))
    s_cel, s_celb = st("c", s=8, l=10.5), st("cb", f=bold, s=8, l=10.5)
    P = lambda t, s=s_txt: Paragraph(escape(str(t or "")).replace("\n", "<br/>"), s)  # noqa: E731

    def pie(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(c_cel)
        canvas.rect(0, A4[1] - 7 * mm, A4[0], 7 * mm, stroke=0, fill=1)
        canvas.setFont(reg, 7.5)
        canvas.setFillColor(c_gris)
        canvas.drawString(16 * mm, 10 * mm, f"Escaleta de edición · {e['formato']} · {e['entrevistado']}"[:110])
        canvas.drawRightString(A4[0] - 16 * mm, 10 * mm, f"Página {doc.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=f"Escaleta · {e['entrevistado']}", author="Ámbito")
    ancho = A4[0] - 32 * mm
    h: list = []
    if LOGO.exists():
        try:
            h.append(Image(str(LOGO), width=42 * mm, height=42 * mm * 0.18, kind="proportional", hAlign="LEFT"))
            h.append(Spacer(1, 4 * mm))
        except Exception:  # noqa: BLE001
            pass
    h += [P(e["titulo_pieza"] or "Escaleta de edición", s_tit), Spacer(1, 2 * mm),
          P(e["resumen"], st("r", s=9.5, l=13.5, c=c_gris)), Spacer(1, 2 * mm)]

    # 1) ficha técnica
    dif = e["total"] - e["objetivo"]
    ficha = [("Entrevistado / empresa", e["entrevistado"] or "—"), ("Formato", e["formato"]),
             ("Duración del crudo", _tc(e["duracion_audio"])), ("Duración objetivo", _tc(e["objetivo"])),
             ("Duración del corte", f"{_tc(e['total'])}  ({'+' if dif >= 0 else '−'}{_tc(abs(dif), False)} vs. objetivo)"
              + ("  · fuera del ±10 %: ajustar sumando o quitando un bloque" if e.get("fuera_de_rango") else "")),
             ("Bloques", str(len(e["bloques"]))),
             ("Márgenes de corte", f"IN −{MARGEN_IN:.2f} s · OUT +{MARGEN_OUT:.2f} s (ya incluidos en los timecodes)"),
             ("Uniones", "Crossfade de audio de 60 ms en cada unión"), ("Enfoque", e["enfoque"] or "—"),
             ("Generado", e["generado"])]
    t = Table([[P(k, s_celb), P(v, s_cel)] for k, v in ficha], colWidths=[48 * mm, ancho - 48 * mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (0, -1), c_cel), ("GRID", (0, 0), (-1, -1), 0.4, c_cel),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)]))
    h += [P("1 · Ficha técnica y parámetros de corte", s_h), t]

    # 2) mapa de bloques
    filas = [[P(x, s_celb) for x in ("#", "Bloque", "IN crudo", "OUT crudo", "Dur.", "En el corte", "Recurso")]]
    for i, b in enumerate(e["bloques"], 1):
        filas.append([P(i, s_celb), [P(b["titulo"], s_celb), P(f"Entra: «{b['entra']}»", s_peq),
                                    P(f"Sale: «{b['sale']}»", s_peq)],
                      P(_tc(b["in"]), s_cel), P(_tc(b["out"]), s_cel), P(_tc(b["dur"], False), s_cel),
                      P(f"{_tc(b['tl_in'])} → {_tc(b['tl_out'])}", s_cel), P(b["recurso"], s_cel)])
    t = Table(filas, colWidths=[8.5 * mm, 60.5 * mm, 19 * mm, 19 * mm, 13 * mm, 31 * mm, ancho - 151 * mm],
              repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), c_cel), ("LINEBELOW", (0, 0), (-1, -1), 0.4, c_cel),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 4),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    h += [P("2 · Mapa de bloques seleccionados", s_h), t]

    # 3) guía de montaje
    h.append(P("3 · Guía de montaje, zócalos y descarte", s_h))
    for i, b in enumerate(e["bloques"], 1):
        h.append(KeepTogether([P(f"Bloque {i} · {b['titulo']}  ({_tc(b['tl_in'])} en el corte)", s_celb),
                               P(f"Por qué: {b['por_que']}", s_txt),
                               P(f"Recurso: {b['recurso']} · Zócalo: «{b['zocalo']}»", s_peq), Spacer(1, 2.5 * mm)]))
    if e["zocalos_institucionales"]:
        h += [P("Zócalos institucionales", s_celb)] + [P(f"• {z}") for z in e["zocalos_institucionales"]]
        h.append(Spacer(1, 3 * mm))
    if e["soundbites"]:
        filas = [[P("TC crudo", s_celb), P("Soundbite literal", s_celb), P("Uso", s_celb)]]
        filas += [[P(sb["tc"], s_cel), P(f"«{sb['cita']}»" + ("" if sb.get("literal", True) else
                                                               "  (verificar: no coincide textual)"), s_cel),
                   P(sb.get("uso", ""), s_cel)] for sb in e["soundbites"]]
        t = Table(filas, colWidths=[20 * mm, ancho - 58 * mm, 38 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), c_cel), ("LINEBELOW", (0, 0), (-1, -1), 0.4, c_cel),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        h += [P("Soundbites", s_celb), Spacer(1, 1.5 * mm), t, Spacer(1, 3 * mm)]
    if e["descartes"]:
        filas = [[P("Tramo del crudo", s_celb), P("Motivo del descarte", s_celb)]]
        filas += [[P(f"{_tc(d['in'])} → {_tc(d['out'])}", s_cel), P(d["motivo"], s_cel)] for d in e["descartes"]]
        t = Table(filas, colWidths=[38 * mm, ancho - 38 * mm], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), c_cel), ("LINEBELOW", (0, 0), (-1, -1), 0.4, c_cel),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        h += [P("Minutos descartados", s_celb), Spacer(1, 1.5 * mm), t]
    doc.build(h, onFirstPage=pie, onLaterPages=pie)
    return buf.getvalue()
