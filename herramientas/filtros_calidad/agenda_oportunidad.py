"""Filtro 3 · Agenda y oportunidad: qué tan oportuna es la pieza hoy.

Cruza el tema de la pieza con los eventos de Planificación → Agenda (2 días atrás a 30 adelante) y con las palabras
clave del momento (las notas que mejor rinden ahora según el Radar y el benchmark de Marfeel). Python puro: recibe
los eventos ya leídos.
"""
from __future__ import annotations

import datetime as dt

from .base import item, raices, resultado

PESO_RELEVANCIA = {"Alta": 1.0, "Media": .75}


def _cercania(dias: int) -> float:
    if -2 <= dias <= 1:
        return 1.0
    if dias < -2:
        return .3
    if dias <= 7:
        return .8
    if dias <= 14:
        return .55
    return .35


def _cuando(dias: int) -> str:
    if dias == 0:
        return "hoy"
    if dias == 1:
        return "mañana"
    if dias == -1:
        return "ayer"
    return f"en {dias} días" if dias > 0 else f"hace {-dias} días"


def evaluar(p: dict, eventos: list[dict], tendencias: list[str], hoy: dt.date | None = None) -> dict:
    hoy = hoy or dt.date.today()
    texto = " ".join(str(p.get(k) or "") for k in ("titulo", "bajada", "tema")) + " " + str(p.get("texto") or "")[:600]
    clave = raices(texto)
    modo = p.get("modo") or "nueva"
    fort, deb, opo = [], [], []
    mejor, mejor_ev, mejor_dias, mejor_cruce = 0.0, None, 0, set()
    for ev in eventos:
        try:
            ini = dt.date.fromisoformat(ev["fecha_inicio"])
        except (KeyError, ValueError):
            continue
        dias = (ini - hoy).days
        fin = ev.get("fecha_fin")
        if fin:
            try:
                f = dt.date.fromisoformat(fin)
                if ini <= hoy <= f:
                    dias = 0
            except ValueError:
                pass
        c = clave & raices(f"{ev.get('titulo', '')} {ev.get('descripcion', '')[:300]}")
        if not c:
            continue
        fuerza = min(1.0, len(c) / 2) * _cercania(dias) * PESO_RELEVANCIA.get(ev.get("relevancia"), .5)
        if fuerza > mejor:
            mejor, mejor_ev, mejor_dias, mejor_cruce = fuerza, ev, dias, c
    tend_cruce = set()
    for t in tendencias:
        tend_cruce |= clave & raices(t)
    pts_tend = min(15, 5 * len(tend_cruce))
    score = 50 + 45 * mejor + pts_tend  # 50 = neutra: una pieza atemporal no es mala, solo no tiene gancho de agenda
    detalle = []
    if mejor_ev:
        cuando = _cuando(mejor_dias)
        detalle.append({"indice": "Evento de la agenda", "valor": mejor_ev["titulo"][:90],
                        "referencia": f"{cuando} · relevancia {mejor_ev.get('relevancia', '—').lower()}"})
        if mejor >= .6:
            fort.append(f"Pega con «{mejor_ev['titulo'][:80]}» ({cuando}): es tema de agenda.")
        if mejor_dias > 1 and modo == "nueva":
            opo.append(item("programar_evento", "momento", f"El evento «{mejor_ev['titulo'][:70]}» es {cuando}.",
                            f"Programala para la previa del evento ({mejor_ev['fecha_inicio']}) o el mismo día: "
                            "ahí sube la búsqueda del tema.", round(10 * (1 - _cercania(mejor_dias)) + 4, 1)))
        elif modo == "existente" and mejor_dias >= 0:
            opo.append(item("republicar_evento", "momento", f"Viene «{mejor_ev['titulo'][:70]}» ({cuando}).",
                            "Es buen momento para republicarla o actualizarla con un dato nuevo.", 8))
        if mejor < .6 and -2 <= mejor_dias <= 14:
            opo.append(item("nombrar_evento", "titular", f"El cruce con «{mejor_ev['titulo'][:70]}» es débil.",
                            "Nombrá el evento o su protagonista en el titular o la bajada para colgarte de la agenda.",
                            round(min(12.0, 40 * (.8 - mejor)), 1)))
    else:
        proximos = []
        for ev in eventos:
            try:
                d = (dt.date.fromisoformat(ev["fecha_inicio"]) - hoy).days
            except (KeyError, ValueError):
                continue
            if 0 <= d <= 7 and ev.get("relevancia") == "Alta":
                proximos.append((d, ev))
        proximos.sort(key=lambda x: x[0])
        detalle.append({"indice": "Evento de la agenda", "valor": "sin cruce",
                        "referencia": f"{len(eventos)} eventos mirados"})
        if proximos:
            d, ev = proximos[0]
            score -= 8  # compite con eventos fuertes de la semana
            deb.append(item("sin_agenda", "momento", "La pieza no se cruza con ningún evento de la agenda próxima.",
                            f"Si podés, conectala con «{ev['titulo'][:70]}» ({_cuando(d)}); si es atemporal, "
                            "programala para un día sin eventos fuertes.", 8))
        else:
            opo.append(item("atemporal", "momento", "No hay eventos fuertes cerca con los que compita o se cruce.",
                            "Si es atemporal, es buena semana para publicarla.", 3))
    if tend_cruce:
        fort.append("Toca palabras clave de las notas que mejor rinden ahora.")
        detalle.append({"indice": "Palabras clave del momento", "valor": f"{len(tend_cruce)} en común",
                        "referencia": "notas que mejor rinden en el Radar"})
    elif tendencias:
        opo.append(item("sin_tendencia", "tema", "No comparte palabras clave con lo que mejor rinde hoy.",
                        "Si el tema lo permite, sumá el término que hoy se busca (el que aparece en las notas top del "
                        "Radar).", 4))
    explic = ("Cruce con la agenda de Planificación (2 días atrás a 30 adelante) y con las palabras clave de las notas "
              "que mejor rinden ahora.")
    return resultado("agenda", score, explic, fort, deb, opo, detalle)
