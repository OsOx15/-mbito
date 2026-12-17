"""
Fondos editoriales sutiles para las presentaciones de Comercial (interruptor «Sumar fondos/imágenes editoriales
sutiles (IA)»).

- Elige 2 láminas: la portada y una clave (la primera cita; si no hay, el primer dato destacado).
- Gemini (perfil «comercial», solo Google) propone dos escenas abstractas en inglés a partir del texto: textura
  geométrica, arquitectura corporativa minimalista o foto conceptual sobria. Sin empresas, marcas ni personas: al
  generador de imágenes (services/image_generator) solo le llega esa escena, nunca el texto de la propuesta.
- El renderer (comercial/diapositivas.py) las pone a sangre en duotono cobalto con velo cobalto al 86 %, así el
  texto blanco no pierde contraste.
- Si no hay claves de imágenes o algo falla, usa el isotipo Lente del kit sobre cobalto y avisa con un mensaje
  discreto. La exportación nunca se rompe.
"""
from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from comercial import diapositivas as dz

log = logging.getLogger(__name__)

SISTEMA = """Sos director de arte de Ámbito, un diario económico argentino. Para una presentación comercial vas a
proponer DOS fondos sutiles que acompañen el tema, en inglés, como frases nominales de 10 a 25 palabras. Cada uno debe
ser una de estas tres cosas: una textura geométrica abstracta (líneas, retículas, superficies, luz sobre volúmenes),
arquitectura corporativa minimalista (fachadas, escaleras, vidrio, hormigón, perspectivas limpias) o una fotografía
conceptual sobria (pocos objetos sobre superficies lisas). Los dos distintos entre sí. Prohibido: personas, caras,
manos, texto, letras, números, carteles, pantallas, logos, marcas, nombres de empresas o de lugares reconocibles,
ilustraciones o dibujos. Respondé solo el JSON {"portada": "...", "clave": "..."}."""

ESQUEMA = {"type": "OBJECT", "properties": {"portada": {"type": "STRING"}, "clave": {"type": "STRING"}},
           "required": ["portada", "clave"]}

ESTILO = ("{sujeto}, minimalist composition, large calm empty areas, soft directional light, monochrome, "
          "high-end editorial photography, no people, no text, no words, no letters, no numbers, no logos")

RESPALDO = ("architectural detail of a minimalist concrete and glass facade with repeating vertical lines",
            "abstract geometric texture of overlapping thin lines and soft shadows on a smooth surface")

AVISO_RESPALDO = ("Los fondos con IA no están disponibles ahora: usamos la trama de la marca. "
                  "Podés volver a intentarlo apagando y prendiendo el interruptor.")


def destinos(deck: list[dict]) -> list[int]:
    """Índices de la portada y de una lámina clave (cita, si no dato destacado)."""
    sal = [i for i, d in enumerate(deck) if d.get("layout") == "portada"][:1]
    for lay in ("cita", "dato_destacado"):
        i = next((i for i, d in enumerate(deck) if d.get("layout") == lay), None)
        if i is not None:
            sal.append(i)
            break
    return sal


TOPE_ESCENAS = 20  # segundos: si el motor de texto tarda más, van escenas genéricas (los fondos no esperan)


def _pedir_escenas(brief: str) -> tuple[str, str]:
    from services import ai_client

    datos, _ = ai_client.pedir_json(SISTEMA, (brief or "")[:4000], ESQUEMA, perfil="comercial", max_tokens=1500,
                                    temperatura=0.8, thinking=0)
    p, c = str(datos.get("portada") or "").strip(), str(datos.get("clave") or "").strip()
    return (p[:300], c[:300]) if p and c else RESPALDO


def _escenas(brief: str) -> tuple[str, str]:
    hilo = ThreadPoolExecutor(max_workers=1)
    try:
        return hilo.submit(_pedir_escenas, brief).result(timeout=TOPE_ESCENAS)
    except Exception as e:  # sin escena propia: una genérica y sobria
        log.info("fondos: escena genérica (%s)", type(e).__name__)
        return RESPALDO
    finally:
        hilo.shutdown(wait=False)


def _imagen(sujeto: str) -> bytes:
    from services import image_generator as ig

    jpeg, proveedor = ig.generar_imagen(ESTILO.format(sujeto=sujeto))
    log.info("fondos: imagen ok (%s)", proveedor)
    return jpeg


def quitar(deck: list[dict]) -> None:
    for d in deck:
        if d.get("imagen_fondo"):
            d["imagen"], d["imagen_fondo"] = None, ""


def sumar(deck: list[dict], brief: str) -> str | None:
    """Pone los fondos en las láminas elegidas. Devuelve un aviso si se usó el respaldo de la marca."""
    quitar(deck)
    idx = destinos(deck)
    if not idx:
        return None
    escenas = _escenas(brief)
    imagenes: list[bytes | None] = [None] * len(idx)
    try:
        with ThreadPoolExecutor(max_workers=2) as hilos:
            futuros = [hilos.submit(_imagen, escenas[k]) for k in range(len(idx))]
            for k, f in enumerate(futuros):
                try:
                    imagenes[k] = f.result(timeout=70)
                except Exception as e:
                    log.warning("fondos: sin imagen IA (%s)", type(e).__name__)
    except Exception as e:
        log.warning("fondos: %s", type(e).__name__)
    respaldo = False
    for k, i in enumerate(idx):
        if imagenes[k]:
            deck[i]["imagen"], deck[i]["imagen_fondo"] = imagenes[k], "ia"
        else:
            deck[i]["imagen"], deck[i]["imagen_fondo"] = dz.fondo_trama(k % 2), "trama"
            respaldo = True
    return AVISO_RESPALDO if respaldo else None
