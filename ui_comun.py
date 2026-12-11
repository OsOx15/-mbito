"""
Piezas de interfaz compartidas entre las secciones de la app (liviano: solo Streamlit).

- boton_copiar_html(): copia HTML con formato (Google Docs lo pega con títulos y viñetas).
- boton_copiar(): copia texto plano en un clic (botón compacto).
Los dos usan el mismo estilo que los botones secundarios de la app, en claro y en oscuro.
"""
from __future__ import annotations

import json
import logging

import streamlit as st

from services.ai_client import ESPERA_MOTOR, MENSAJE_FALLA  # liviano: el SDK y requests no se cargan acá

# Estado de espera reutilizable (estilos .amb-espera en estilos_ambito.css): para donde st.status no encaja
ESPERA_HTML = ('<div class="amb-espera" role="status" aria-live="polite"><span class="amb-espera-dots" '
               f'aria-hidden="true"><i></i><i></i><i></i></span><span>{ESPERA_MOTOR}</span></div>')

_ESTILO = """
<script>try{document.documentElement.dataset.modo=localStorage.getItem('ambito-tema')==='dark'?'dark':'light'}catch(e){}</script>
<style>
 @font-face { font-family:'Lato'; font-weight:700; font-display:swap; src:url('/ambito/lato-700.woff2') format('woff2'); }
 body { margin:0; font-family:'Lato','Segoe UI',system-ui,sans-serif; }
 /* igual que los botones secundarios de la app */
 button { width:100%; height:__ALTO__px; background:#fff; color:#022AAA; border:1px solid #C5D3E2; border-radius:8px;
          font-size:__FUENTE__px; font-weight:700; cursor:pointer; font-family:inherit; white-space:nowrap;
          transition:background .15s, border-color .15s; }
 button:hover { background:#F0F5FA; border-color:#55B3D8; }
 html[data-modo=dark] button { background:#0E1636; color:#7FCDE5; border-color:#2E3D72; }
 html[data-modo=dark] button:hover { background:#131D44; border-color:#55B3D8; }
 #contenido { position:absolute; left:-99999px; top:0; }
</style>"""


def _estilo(alto: int, fuente: int) -> str:
    return _ESTILO.replace("__ALTO__", str(alto)).replace("__FUENTE__", str(fuente))


def boton_copiar_html(contenido_html: str, etiqueta: str = "Copiar formato Google Docs",
                      listo: str = "¡Copiado! Pegalo con Ctrl+V") -> None:
    """Copia HTML con títulos y viñetas al portapapeles (Google Docs lo pega con formato)."""
    st.iframe(
        _estilo(40, 14)
        + """
<button id="boton" onclick="copiar()">__ETIQUETA__</button>
<div id="contenido">__CONTENIDO__</div>
<script>
const ETIQUETA = __ETIQUETA_JS__, LISTO = __LISTO_JS__;
async function copiar() {
  const d = document.getElementById('contenido'), b = document.getElementById('boton');
  const listo = () => { b.textContent = LISTO; setTimeout(() => b.textContent = ETIQUETA, 2500); };
  try {
    await navigator.clipboard.write([new ClipboardItem({
      'text/html': new Blob([d.innerHTML], {type: 'text/html'}),
      'text/plain': new Blob([d.innerText], {type: 'text/plain'})
    })]);
    listo();
  } catch (e) {
    const r = document.createRange(); r.selectNodeContents(d);
    const s = window.getSelection(); s.removeAllRanges(); s.addRange(r);
    const ok = document.execCommand('copy'); s.removeAllRanges();
    ok ? listo() : (b.textContent = 'No se pudo copiar');
  }
}
</script>""".replace("__CONTENIDO__", contenido_html)
        .replace("__ETIQUETA_JS__", _js(etiqueta)).replace("__LISTO_JS__", _js(listo))
        .replace("__ETIQUETA__", etiqueta),
        height=42,
    )


def _js(valor: str) -> str:
    """Un texto como literal de JavaScript, seguro dentro de un <script> (sin cerrar la etiqueta)."""
    return json.dumps(valor, ensure_ascii=False).replace("</", "<\\/")


def boton_copiar(texto: str, etiqueta: str = "Copiar", listo: str = "¡Copiado!") -> None:
    """Botón compacto que copia `texto` (texto plano) al portapapeles."""
    st.iframe(
        _estilo(36, 13)
        + """
<button id="boton" onclick="copiar()"></button>
<textarea id="contenido" readonly></textarea>
<script>
const TEXTO = __TEXTO__, ETIQUETA = __ETIQUETA__, LISTO = __LISTO__;
const b = document.getElementById('boton'), t = document.getElementById('contenido');
b.textContent = ETIQUETA; t.value = TEXTO;
async function copiar() {
  const ok = () => { b.textContent = LISTO; setTimeout(() => b.textContent = ETIQUETA, 1800); };
  try { await navigator.clipboard.writeText(TEXTO); ok(); }
  catch (e) { t.select(); document.execCommand('copy') ? ok() : (b.textContent = 'No se pudo copiar'); }
}
</script>""".replace("__TEXTO__", _js(texto)).replace("__ETIQUETA__", _js(etiqueta)).replace("__LISTO__", _js(listo)),
        height=38,
    )


# ---------------------------------------------------------------- memoria de los analistas (reglas y ejemplos)
# Lecturas con caché corta: el panel no espera a la base en cada vuelta. memoria_ia se importa recién acá adentro.

@st.cache_data(ttl=120, show_spinner=False)
def reglas_cache(herramienta: str) -> str:
    import memoria_ia

    return memoria_ia.leer_reglas(herramienta)


@st.cache_data(ttl=120, show_spinner=False)
def ejemplos_cache(herramienta: str, vertical: str = "") -> list[dict]:
    import memoria_ia

    return memoria_ia.leer_ejemplos(herramienta, vertical)


def memoria_para(herramienta: str, vertical: str = "") -> str:
    """El bloque de reglas vivas + ejemplos aprobados que se suma al system de Gemini."""
    import memoria_ia

    return memoria_ia.bloque_memoria(reglas_cache(herramienta), ejemplos_cache(herramienta, vertical))


@st.fragment
def expander_reglas(herramienta: str) -> None:
    """«Reglas y criterio Ámbito»: el texto que el equipo edita y que se suma a cada análisis (al pie de la vista)."""
    import hashlib

    # con el panel cerrado no se lee la base ni se dibuja el editor: abrir/cerrar es solo un rerun del fragmento
    panel = st.expander("Reglas y criterio Ámbito", icon=":material/tune:", key=f"reglas_{herramienta}", on_change="rerun")
    if not panel.open:
        return
    import memoria_ia

    with panel:
        actuales = reglas_cache(herramienta)
        st.caption("Estas reglas se suman a cada análisis. Los cambios guardados se aplican desde el próximo análisis; "
                   "queda el historial de versiones.")
        # la clave depende del contenido: si se guarda una versión nueva, el editor se recarga con ella
        clave = f"reglas_{herramienta}_" + hashlib.sha1(actuales.encode("utf-8")).hexdigest()[:8]
        texto = st.text_area("Reglas", actuales, height=360, key=clave, label_visibility="collapsed")
        if st.button("Guardar reglas", key=f"guardar_{clave}", type="primary",
                     disabled=texto.strip() == actuales.strip() or not texto.strip()):
            try:
                memoria_ia.guardar_reglas(herramienta, texto, origen="edición manual")
            except Exception:
                logging.exception("No se pudieron guardar las reglas")
                st.warning(MENSAJE_FALLA)
            else:
                reglas_cache.clear()
                st.toast("Reglas guardadas")
                st.rerun(scope="fragment")
