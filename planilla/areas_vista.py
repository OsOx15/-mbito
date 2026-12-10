"""Vista de cada planilla de área: filtros, tabla editable, alta rápida y exportación a CSV / Excel.

Todo corre dentro de un fragmento: filtrar o guardar no recarga el resto de la app.
"""
from __future__ import annotations

import io
import zlib
from datetime import date

import pandas as pd
import streamlit as st

from planilla import areas as datos

AREAS = datos.AREAS


def _df(area: str, filas: list[dict]) -> pd.DataFrame:
    cols = AREAS[area]["cols"]
    df = pd.DataFrame([{c: f.get(c, "") for c in cols} for f in filas], columns=list(cols),
                      index=pd.Index([f["id"] for f in filas], dtype="object"))
    for c, (_, tipo, _) in cols.items():
        if tipo == "fecha":
            df[c] = pd.to_datetime(df[c].replace("", None), errors="coerce").dt.date
        else:
            df[c] = df[c].fillna("").astype(str)
    return df


def _valor(v) -> str:
    try:
        if v is None or pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(v, (date, pd.Timestamp)):
        return v.isoformat()[:10]
    return str(v).strip()


def _config(area: str) -> dict:
    conf = {}
    for c, (titulo, tipo, opciones) in AREAS[area]["cols"].items():
        if tipo == "fecha":
            conf[c] = st.column_config.DateColumn(titulo, format="DD/MM/YYYY")
        elif tipo == "opcion":
            conf[c] = st.column_config.SelectboxColumn(titulo, options=opciones, required=False)
        elif tipo == "link":
            conf[c] = st.column_config.LinkColumn(titulo, display_text="Abrir", validate=r"^https?://")
        else:
            conf[c] = st.column_config.TextColumn(titulo, width="large" if c in ("pieza", "titulo", "enfoque")
                                                  else "medium")
    return conf


def _cambios(area: str, original: pd.DataFrame, editado: pd.DataFrame) -> dict:
    """Qué cambió en la vista filtrada: filas editadas, nuevas y borradas."""
    cols = list(AREAS[area]["cols"])
    ids_vista = set(original.index)
    editadas, nuevas = {}, []
    for idx, fila in editado.iterrows():
        valores = {c: _valor(fila[c]) for c in cols}
        if isinstance(idx, str) and idx in ids_vista:
            antes = {c: _valor(original.at[idx, c]) for c in cols}
            if valores != antes:
                editadas[idx] = valores
        elif any(valores.values()):
            nuevas.append(valores)
    borradas = [i for i in ids_vista if i not in set(i2 for i2 in editado.index if isinstance(i2, str))]
    return {"editadas": editadas, "nuevas": nuevas, "borradas": borradas}


def _excel(df: pd.DataFrame) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xl:
        df.to_excel(xl, index=False, sheet_name="Planilla")
    return buf.getvalue()


def _exportable(area: str, df: pd.DataFrame) -> pd.DataFrame:
    cols = AREAS[area]["cols"]
    out = df.copy()
    for c, (_, tipo, _) in cols.items():
        if tipo == "fecha":
            out[c] = out[c].map(lambda v: v.strftime("%d/%m/%Y") if isinstance(v, date) and not pd.isna(v) else "")
    return out.rename(columns={c: t for c, (t, _, _) in cols.items()})


def _alta_rapida(area: str) -> None:
    cols = AREAS[area]["cols"]
    with st.popover("➕ Alta rápida", use_container_width=True):
        with st.form(f"alta_{area}", clear_on_submit=True, border=False):
            valores = {}
            for c, (titulo, tipo, opciones) in cols.items():
                if tipo == "fecha":
                    valores[c] = st.date_input(titulo, value=None, format="DD/MM/YYYY", key=f"alta_{area}_{c}")
                elif tipo == "opcion":
                    valores[c] = st.selectbox(titulo, opciones, index=0 if c == "estado" else None,
                                              placeholder="Elegí", key=f"alta_{area}_{c}")
                else:
                    valores[c] = st.text_input(titulo, key=f"alta_{area}_{c}")
            if st.form_submit_button("Agregar fila", type="primary", use_container_width=True):
                fila = {c: _valor(v) for c, v in valores.items()}
                if not any(fila.values()):
                    st.warning("Completá al menos un campo.")
                else:
                    _guardar(area, {"nuevas": [fila]}, "Fila agregada.")
                    st.rerun(scope="fragment")


def _guardar(area: str, cambios: dict, texto: str) -> None:
    try:
        datos.guardar_cambios(area, cambios)
        st.session_state[f"pl_msg_{area}"] = texto
        st.session_state[f"pl_ver_{area}"] = st.session_state.get(f"pl_ver_{area}", 0) + 1  # tabla nueva
    except Exception as error:
        print(f"planilla {area}: {type(error).__name__}: {error}")
        st.session_state[f"pl_err_{area}"] = "No se pudo guardar ahora. Probá de nuevo en un momento."


@st.fragment
def mostrar_area(area: str) -> None:
    conf = AREAS[area]
    if msg := st.session_state.pop(f"pl_msg_{area}", None):
        st.toast(msg, icon="✅")
    if err := st.session_state.pop(f"pl_err_{area}", None):
        st.error(err)
    try:
        _, filas = datos.leer(area)
    except Exception as error:
        print(f"planilla {area}: {type(error).__name__}: {error}")
        st.error("No se pudo leer la planilla ahora. Probá de nuevo en un momento.")
        return
    df = _df(area, filas)
    persona = conf["persona"]
    estados = conf["cols"]["estado"][2]
    c1, c2, c3 = st.columns([2.2, 2.2, 1.1], vertical_alignment="bottom")
    f_estado = c1.multiselect("Estado", estados, key=f"pl_fe_{area}", placeholder="Todos los estados")
    personas = sorted({p for p in df[persona] if p})
    f_persona = c2.multiselect(conf["cols"][persona][0], personas, key=f"pl_fp_{area}", placeholder="Todas las personas")
    with c3:
        _alta_rapida(area)
    vista = df
    if f_estado:
        vista = vista[vista["estado"].isin(f_estado)]
    if f_persona:
        vista = vista[vista[persona].isin(f_persona)]
    version_tabla = st.session_state.get(f"pl_ver_{area}", 0)
    editado = st.data_editor(vista, column_config=_config(area), num_rows="dynamic", hide_index=True,
                             use_container_width=True, key=f"pl_ed_{area}_{version_tabla}_{zlib.crc32(repr((f_estado, f_persona)).encode())}")
    cambios = _cambios(area, vista, editado)
    n = len(cambios["editadas"]) + len(cambios["nuevas"]) + len(cambios["borradas"])
    b1, b2, b3, b4 = st.columns([1.4, 1, 1, 2.6], vertical_alignment="center")
    if b1.button(f"💾 Guardar cambios ({n})" if n else "💾 Guardar cambios", type="primary", disabled=not n,
                 key=f"pl_g_{area}", use_container_width=True):
        _guardar(area, cambios, f"Guardaste {n} cambio{'s' if n != 1 else ''}.")
        st.rerun(scope="fragment")
    salida = _exportable(area, editado)
    nombre = f"planilla_{area}_{date.today().isoformat()}"
    b2.download_button("⬇️ CSV", salida.to_csv(index=False).encode("utf-8-sig"), f"{nombre}.csv", "text/csv",
                       key=f"pl_csv_{area}", use_container_width=True)
    b3.download_button("⬇️ Excel", _excel(salida), f"{nombre}.xlsx",
                       "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                       key=f"pl_xls_{area}", use_container_width=True)
    filtrado = " (con los filtros aplicados)" if (f_estado or f_persona) else ""
    b4.caption(f"{len(vista)} de {len(df)} filas{filtrado}. Sumá filas al pie de la tabla o con «Alta rápida»; "
               "para borrar, seleccioná la fila y tocá el tacho.")
