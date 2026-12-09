"""
Pantalla del Analista Editorial: pegás o subís una nota y salen la tesis, tres placas, un carrusel de cinco slides,
el dato duro y el copy. Todo se edita en el lugar; lo que el equipo corrige queda como ejemplo Ámbito para los
próximos análisis. Cada pieza se puede copiar o mandar a la Planilla (en «Por empezar»).
"""
from __future__ import annotations

import copy
import html

import streamlit as st

import ui_comun
from analista_editorial import ia


# ---------------------------------------------------------------- estado

def _estado() -> dict:
    s = st.session_state
    for clave, valor in {"ed_resultado": None, "ed_rev": 0, "ed_subida": 0}.items():
        s.setdefault(clave, valor)
    return s.ed_resultado


def _vertical_clave(vertical: str) -> str:
    return "" if vertical == ia.SIN_VERTICAL else vertical


def _leer(datos: dict, ruta: tuple):
    for paso in ruta:
        datos = datos[paso]
    return datos


def _poner(datos: dict, ruta: tuple, valor: str) -> None:
    _leer(datos, ruta[:-1])[ruta[-1]] = valor


def _nombre_campo(ruta: tuple) -> str:
    """placas,0,frase -> placas_1_frase (el campo del ejemplo guardado)."""
    return "_".join(str(p + 1 if isinstance(p, int) else p) for p in ruta)


# ---------------------------------------------------------------- edición y ejemplos Ámbito

def _guardar_ejemplo(ruta: tuple) -> bool:
    """Si el campo cambió respecto de lo que propuso la IA, lo guarda como ejemplo Ámbito."""
    import memoria_ia

    r = st.session_state.ed_resultado
    campo = _nombre_campo(ruta)
    guardado = memoria_ia.guardar_ejemplo("editorial", f"{r['id']}:{campo}", r["vertical"], campo,
                                          _leer(r["original"], ruta), _leer(r["datos"], ruta))
    if guardado:
        ui_comun.ejemplos_cache.clear()
    return guardado


def _al_editar(clave_widget: str, ruta: tuple) -> None:
    """on_change de un campo: el resultado toma el texto nuevo, se guarda en disco y queda como ejemplo."""
    s = st.session_state
    r = s.ed_resultado
    nuevo = (s.get(clave_widget) or "").strip()
    if r is None or nuevo == _leer(r["datos"], ruta):
        return
    _poner(r["datos"], ruta, nuevo)
    try:
        ia.guardar_resultado(r["id"], r["vertical"], r["datos"])
        if _guardar_ejemplo(ruta):
            st.toast("Guardado como ejemplo Ámbito")
    except Exception as error:
        st.toast(f"No se pudo guardar la edición: {error}")


def _rutas_editables(r: dict) -> list[tuple]:
    rutas = []
    for i, p in enumerate(r["datos"]["placas"]):
        rutas += [("placas", i, "volanta"), ("placas", i, "frase")]
        if p.get("es_cita_textual"):
            rutas.append(("placas", i, "atribucion"))
    for i in range(len(r["datos"]["carrusel"])):
        rutas += [("carrusel", i, "titulo"), ("carrusel", i, "texto")]
    rutas += [("dato_duro", "cifra"), ("dato_duro", "contexto"), ("copy", "instagram"), ("copy", "x")]
    return rutas


def _guardar_todos() -> bool:
    return any([_guardar_ejemplo(ruta) for ruta in _rutas_editables(st.session_state.ed_resultado)])


def _guardar_como_ejemplo() -> None:
    try:
        st.toast("Guardado como ejemplo Ámbito" if _guardar_todos()
                 else "Todavía no cambiaste nada respecto de la propuesta.")
    except Exception as error:
        st.toast(f"No se pudo guardar el ejemplo: {error}")


def _enviar(formato: str, indice: int = 0) -> None:
    """Guarda lo editado como ejemplo y manda la pieza a la Planilla (Por empezar).
    Lee el texto al momento del clic: así sale con lo último que se editó."""
    d = st.session_state.ed_resultado["datos"]
    if formato == "PLACA":
        p = d["placas"][indice]
        titulo, notas = p["frase"], ia.texto_placa(p)
        rutas = [("placas", indice, c) for c in ("volanta", "frase", "atribucion")]
    else:
        guion = ia.guion_carrusel(d["carrusel"])
        titulo, notas = d["carrusel"][0]["titulo"], guion
        rutas = [("carrusel", i, c) for i in range(len(d["carrusel"])) for c in ("titulo", "texto")]
    try:
        for ruta in rutas:
            _guardar_ejemplo(ruta)
        id_pieza = ia.enviar_a_planilla(formato, titulo, notas)
        st.toast(f"Enviado a Planilla como {formato} · Por empezar ({id_pieza})")
    except Exception as error:
        st.toast(f"No se pudo enviar a la Planilla: {error}")


# ---------------------------------------------------------------- campos editables

def _texto(r: dict, etiqueta: str, ruta: tuple, largo: bool = False, altura: int = 90, maximo: int = 0) -> None:
    """Un campo editable (con contador n/máximo si hay máximo)."""
    clave = f"ed{st.session_state.ed_rev}_{_nombre_campo(ruta)}"
    valor = _leer(r["datos"], ruta)
    if largo:
        st.text_area(etiqueta, valor, key=clave, height=altura, on_change=_al_editar, args=(clave, ruta))
    else:
        st.text_input(etiqueta, valor, key=clave, on_change=_al_editar, args=(clave, ruta))
    if maximo:
        n = len(valor)
        st.caption(f":red[{n}/{maximo} · se pasa del máximo]" if n > maximo else f"{n}/{maximo}")


# ---------------------------------------------------------------- resultados

@st.fragment
def resultados() -> None:
    """Todo lo que sale del análisis. Es un fragmento: editar un campo no vuelve a dibujar la página entera."""
    r = st.session_state.ed_resultado
    d = r["datos"]
    for aviso in ia.validar(d):
        st.warning(aviso)

    st.markdown('<div class="amb-cat" style="margin-top:4px">Tesis de la nota</div>'
                f'<div class="amb-resumen">{html.escape(d["tesis"])}</div>', unsafe_allow_html=True)

    st.markdown('<div class="amb-cat">Placas</div>', unsafe_allow_html=True)
    for col, (i, p) in zip(st.columns(3, gap="medium"), enumerate(d["placas"])):
        with col, st.container(border=True):
            st.caption("Cita textual" if p.get("es_cita_textual") else "Frase propia")
            _texto(r, "Volanta", ("placas", i, "volanta"))
            _texto(r, "Frase", ("placas", i, "frase"), largo=True, altura=110, maximo=ia.MAX_FRASE)
            if p.get("es_cita_textual"):
                _texto(r, "Atribución", ("placas", i, "atribucion"))
            ui_comun.boton_copiar(ia.texto_placa(p), "Copiar")
            st.button("→ Planilla (PLACA)", key=f"ed{st.session_state.ed_rev}_placa{i}_plan", use_container_width=True,
                      on_click=_enviar, args=("PLACA", i))

    st.markdown('<div class="amb-cat">Carrusel</div>', unsafe_allow_html=True)
    for i, sl in enumerate(d["carrusel"]):
        with st.container(border=True):
            st.caption(f"Slide {sl['slide']} · {sl['rol']}")
            c_tit, c_txt = st.columns([1, 2], gap="medium")
            with c_tit:
                _texto(r, "Título", ("carrusel", i, "titulo"), maximo=ia.MAX_TITULO_SLIDE)
            with c_txt:
                _texto(r, "Texto", ("carrusel", i, "texto"), largo=True, altura=80, maximo=ia.MAX_TEXTO_SLIDE)
    guion = ia.guion_carrusel(d["carrusel"])
    c1, c2, _ = st.columns([1, 1, 2])
    with c1:
        ui_comun.boton_copiar(guion, "Copiar guion")
    c2.button("→ Planilla (CARRUSEL)", key=f"ed{st.session_state.ed_rev}_carrusel_plan", use_container_width=True,
              on_click=_enviar, args=("CARRUSEL",))

    st.markdown('<div class="amb-cat">Dato duro</div>', unsafe_allow_html=True)
    with st.container(border=True):
        c_cifra, c_ctx = st.columns([1, 2], gap="medium")
        with c_cifra:
            _texto(r, "Cifra", ("dato_duro", "cifra"))
        with c_ctx:
            _texto(r, "Contexto", ("dato_duro", "contexto"), largo=True, altura=80)
        ui_comun.boton_copiar(ia.texto_dato(d["dato_duro"]), "Copiar")

    st.markdown('<div class="amb-cat">Copy para redes</div>', unsafe_allow_html=True)
    c_ig, c_x = st.columns(2, gap="medium")
    with c_ig, st.container(border=True):
        _texto(r, "Instagram", ("copy", "instagram"), largo=True, altura=200)
        ui_comun.boton_copiar(d["copy"]["instagram"], "Copiar")
    with c_x, st.container(border=True):
        _texto(r, "X", ("copy", "x"), largo=True, altura=200, maximo=ia.MAX_X)
        ui_comun.boton_copiar(d["copy"]["x"], "Copiar")

    st.button("Guardar como ejemplo Ámbito", key=f"ed{st.session_state.ed_rev}_ejemplo", on_click=_guardar_como_ejemplo)
    st.caption("Lo que corrijas acá queda guardado como ejemplo y orienta los próximos análisis.")


# ---------------------------------------------------------------- entrada

def _vacio() -> None:
    st.markdown(
        '<div class="amb-vacio-bloque"><div class="ico" aria-hidden="true">1</div><div>'
        '<h4>Todavía no hay una nota analizada</h4>'
        '<p>Pegá la nota o subí un archivo arriba y tocá <b>Analizar nota</b>.</p>'
        '<ol><li>Se lee la nota completa y se capta su tesis.</li>'
        '<li>Salen tres placas, un carrusel de cinco slides, el dato duro y el copy para Instagram y X.</li>'
        '<li>Editás lo que haga falta, copiás o mandás a la Planilla.</li></ol></div></div>',
        unsafe_allow_html=True)


def _analizar(texto: str, vertical: str) -> None:
    s = st.session_state
    clave_v = _vertical_clave(vertical)
    with st.spinner("Leyendo la nota y preparando el material…"):
        try:
            datos, _ = ia.analizar_nota(texto, vertical, ui_comun.memoria_para("editorial", clave_v))
        except Exception as error:
            st.error(f"**No se pudo analizar la nota.** {error}")
            return
    id_ = ia.id_analisis(texto, clave_v)
    s.ed_resultado = {"id": id_, "vertical": clave_v, "datos": datos, "original": copy.deepcopy(datos)}
    s.ed_rev += 1  # los campos editables se dibujan de cero con el resultado nuevo
    try:
        ia.guardar_resultado(id_, clave_v, datos)
    except OSError:
        pass  # guardar para reabrir es opcional


def mostrar() -> None:
    _estado()
    s = st.session_state
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Nueva nota</div>', unsafe_allow_html=True)
        pegado = st.text_area("Pegá la nota", height=220, key="ed_texto",
                              placeholder="Pegá acá el texto completo de la nota…")
        c_arch, c_vert, c_btn = st.columns([2, 1, 1], vertical_alignment="bottom", gap="medium")
        archivo = c_arch.file_uploader("…o subí un archivo (.docx o .txt)", type=["docx", "txt"],
                                       key=f"ed_archivo_{s.ed_subida}")
        vertical = c_vert.selectbox("Vertical", ia.VERTICALES, key="ed_vertical")
        analizar = c_btn.button("Analizar nota", type="primary", use_container_width=True,
                                disabled=archivo is None and not pegado.strip())
    if analizar:
        try:
            texto = ia.leer_archivo(archivo.name, archivo.getvalue()) if archivo is not None else pegado
        except Exception as error:
            st.error(f"**No se pudo leer el archivo.** {error}")
        else:
            _analizar(texto, vertical)

    if s.ed_resultado:
        resultados()
    else:
        _vacio()
    ui_comun.expander_reglas("editorial")  # al pie de la vista
