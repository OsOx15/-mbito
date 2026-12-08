"""
App web local: Mejores momentos de entrevistas (Ámbito).

Abrir con:  abrir_app.bat   (o: venv\\Scripts\\streamlit run app.py)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import time
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

import momentos_entrevista as me
import mr_ambito as mr  # liviano: lo pesado se carga recién cuando alguien le escribe
import sesion

load_dotenv(me.CARPETA / ".env")

# ---------------------------------------------------------------- lo primero: configuración y estilo
# Van antes que todo para que la app no se vea desacomodada ni un instante al abrir o al entrar.
_ICONO = me.CARPETA / "estaticos" / "favicon.png"
st.set_page_config(page_title="Ámbito · Mejores momentos", layout="wide",
                   page_icon=str(_ICONO) if _ICONO.exists() else None)


_ESTILOS = me.CARPETA / "estilos_ambito.css"


@st.cache_resource(show_spinner=False)
def estilos(version: float) -> str:  # version = fecha del archivo
    """estilos_ambito.css se lee una sola vez y queda en memoria (se relee solo si cambia el archivo)."""
    return "<style>" + _ESTILOS.read_text(encoding="utf-8") + "</style>"


st.markdown(estilos(_ESTILOS.stat().st_mtime), unsafe_allow_html=True)

SUBIDAS = me.CARPETA / "subidas"  # audios temporales: se borran al terminar cada análisis
FAVICON = me.CARPETA / "A ambito com.png"


# ---------------------------------------------------------------- recursos de marca

ESTATICOS = me.CARPETA / "estaticos"  # favicon y logo ya preparados: no hace falta Pillow para arrancar


def _preparar_marca() -> None:
    """Genera los archivos de marca si faltan (solo la primera vez; ahí sí usa Pillow)."""
    from PIL import Image

    ESTATICOS.mkdir(exist_ok=True)
    img = Image.open(FAVICON).convert("RGBA")
    lado = max(img.size)
    lienzo = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
    lienzo.paste(img, ((lado - img.width) // 2, (lado - img.height) // 2))
    lienzo.resize((128, 128), Image.LANCZOS).save(ESTATICOS / "favicon.png")
    lienzo.resize((192, 192), Image.LANCZOS).save(ESTATICOS / "icono_192.png")
    logo = Image.open(me.LOGO).convert("RGBA")
    logo.resize((560, round(logo.height * 560 / logo.width)), Image.LANCZOS).save(ESTATICOS / "logo.png")


@st.cache_resource
def icono() -> str:
    """El ícono es vertical: va centrado en un cuadrado transparente (estaticos/favicon.png)."""
    if not (ESTATICOS / "favicon.png").exists():
        _preparar_marca()
    return str(ESTATICOS / "favicon.png")


@st.cache_resource
def logo_b64() -> str:
    if not (ESTATICOS / "logo.png").exists():
        _preparar_marca()
    return base64.b64encode((ESTATICOS / "logo.png").read_bytes()).decode()




# ---------------------------------------------------------------- acceso

# Botón claro/oscuro: uno solo para toda la app. Se guarda en el navegador ('ambito-tema', la misma
# clave que usa la Planilla) y se aplica al marco de la app y a las herramientas de adentro.
TEMA_JS = """<script>
(function(){
// el código se instala en la página principal (no en este cuadro, que la app descarta al cambiar de pantalla)
const D=window.parent.document;if(D.getElementById('amb-tema-js')){window.parent.ambTemaAplicar&&window.parent.ambTemaAplicar();return}
const s=D.createElement('script');s.id='amb-tema-js';s.textContent=`(function(){
const K='ambito-tema';
const SUN='<circle cx="12" cy="12" r="4.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22M4.9 4.9l1.8 1.8M17.3 17.3l1.8 1.8M4.9 19.1l1.8-1.8M17.3 6.7l1.8-1.8"/>';
const MOON='<path d="M20.5 14.5A8.5 8.5 0 0 1 9.5 3.5a8.5 8.5 0 1 0 11 11z"/>';
const modo=()=>{try{return localStorage.getItem(K)==='dark'?'dark':'light'}catch(e){return 'light'}};
let b=document.getElementById('amb-tema');
if(!b){b=document.createElement('button');b.id='amb-tema';b.type='button';b.className='amb-tema';document.body.appendChild(b);}
function aplicar(){const m=modo(),o=m==='dark';document.documentElement.dataset.modo=m;
 document.querySelectorAll('iframe').forEach(f=>{try{const d=f.contentDocument;if(d&&d.documentElement)d.documentElement.dataset.modo=m}catch(e){}});
 b.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">'+(o?SUN:MOON)+'</svg><span>'+(o?'Claro':'Oscuro')+'</span>';
 b.setAttribute('aria-label',o?'Cambiar a modo claro':'Cambiar a modo oscuro');}
b.addEventListener('click',()=>{try{localStorage.setItem(K,modo()==='dark'?'light':'dark')}catch(e){}aplicar()});
// fade corto al cambiar de pestaña (solo opacidad)
const fade=()=>{const m=document.querySelector('[data-testid="stMainBlockContainer"]');
 if(!m)return;m.classList.remove('amb-fade');void m.offsetWidth;m.classList.add('amb-fade');};
const _ps=history.pushState;
history.pushState=function(){const r=_ps.apply(this,arguments);fade();return r;};
addEventListener('popstate',fade);
window.ambTemaAplicar=aplicar;aplicar();
// pantalla de carga propia de Ámbito (Service Worker; solo existe cuando corre servidor.py)
if(location.search.includes('despierto=')){const u=new URL(location.href);u.searchParams.delete('despierto');history.replaceState(history.state,'',u);}
if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js',{scope:'/'}).catch(()=>{});}
})();`;
D.head.appendChild(s);
})();
</script>"""


def acceso() -> bool:
    """Pide la contraseña única (APP_PASSWORD). Sin ella no se muestra la herramienta ni se usan las APIs."""
    if st.session_state.get("autenticado"):
        return True
    if sesion.valida(st.context.cookies.get(sesion.COOKIE)):  # entró en las últimas 24 h desde este navegador
        st.session_state.autenticado = True
        return True
    clave = os.getenv("APP_PASSWORD", "")
    # todo el acceso va en un solo lugar: al entrar se vacía antes de volver a correr la app,
    # así la tarjeta no queda visible mientras se dibuja el panel (Streamlit deja lo anterior en pantalla)
    marco = st.empty()
    with marco.container():
        with st.container(key="amb_scripts"):  # scripts sin alto: fuera del flujo, no dejan hueco
            components.html(TEMA_JS, height=0)
        _, centro, _ = st.columns([1, 1, 1])
    with centro:
        st.markdown(
            f'<div class="amb-acceso-logo"><img src="data:image/png;base64,{logo_b64()}" alt="ámbito"></div>'
            '<div class="amb-lema">El valor de la información</div>',
            unsafe_allow_html=True,
        )
        if not clave:
            st.error("La herramienta está cerrada: falta configurar la contraseña del equipo (APP_PASSWORD) "
                     "en el servidor.")
            return False
        with st.form("acceso", border=True):
            st.markdown('<div class="amb-login-titulo">Acceso del equipo</div>'
                        '<div class="amb-login-texto">Ingresá la contraseña del equipo. La sesión queda abierta '
                        '24 horas en este navegador.</div>',
                        unsafe_allow_html=True)
            ingresada = st.text_input("Contraseña", type="password", label_visibility="collapsed",
                                      placeholder="Contraseña")
            entrar = st.form_submit_button("Entrar", type="primary", use_container_width=True)
        if entrar:
            if hmac.compare_digest(ingresada.encode("utf-8"), clave.encode("utf-8")):
                st.session_state.autenticado = True
                st.session_state.sesion_nueva = sesion.crear()  # la cabecera la guarda como cookie
                marco.empty()
                st.rerun()
            st.error("La contraseña no es correcta. Revisala y probá de nuevo.")
    return False


# ---------------------------------------------------------------- estado y archivos

def iniciar_estado() -> None:
    for clave, valor in {"resultado": None, "bloques": None, "transcripcion": "",
                         "nombre": "", "base": None, "chat": [], "subida": 0, "motor_aviso": ""}.items():
        st.session_state.setdefault(clave, valor)


def cliente():
    """Cliente de Claude, o None si falta ANTHROPIC_API_KEY (en ese caso analiza el respaldo Gemini)."""
    if not os.getenv("ANTHROPIC_API_KEY"):
        if not os.getenv("GEMINI_API_KEY"):
            raise RuntimeError("Falta configurar ANTHROPIC_API_KEY (variable de entorno o archivo .env)")
        return None
    import anthropic  # se carga recién al analizar, no al abrir la app

    return anthropic.Anthropic()


MOTORES = {me.MOTOR_AUTO: "Automático (Claude principal + respaldo Gemini)",
           me.MOTOR_GEMINI: "Forzar Gemini gratuito (modo pruebas)"}


def motor_elegido() -> str:
    return st.session_state.get("motor_ia", me.MOTOR_AUTO)


def aviso_motor(info: dict) -> str:
    """Texto corto para cuando respondió Gemini (con Claude no se avisa nada)."""
    if info.get("motor") != "gemini":
        return ""
    if info.get("motivo") == "modo pruebas elegido a mano":
        return "Procesado con Gemini Flash (modo pruebas)."
    return f"Procesado con Gemini Flash, el respaldo gratuito: {info.get('motivo', 'Claude no respondió')}."


def explicar_error(error: Exception) -> str:
    """El error en palabras del equipo: qué pasó y qué hacer (el detalle técnico va aparte)."""
    t = str(error).lower()
    if "deepgram_api_key" in t:
        return "Falta la clave de Deepgram (DEEPGRAM_API_KEY) en el servidor: sin ella no se puede transcribir."
    if "deepgram" in t or "listen" in t:
        return "Deepgram no pudo transcribir el audio. Revisá que el archivo se escuche bien y probá de nuevo."
    if "anthropic_api_key" in t:
        return "Falta la clave de Claude (ANTHROPIC_API_KEY) y no hay respaldo configurado."
    if "gemini" in t and ("503" in t or "429" in t or "demand" in t):
        return "Gemini está con mucha demanda en este momento. Esperá un minuto y probá de nuevo."
    if "gemini" in t:
        return "Gemini no pudo procesar el pedido. Probá de nuevo en un rato."
    if "timeout" in t or "timed out" in t:
        return "El análisis tardó demasiado. Probá de nuevo; si se repite, usá un audio más corto."
    if "authentication" in t or "401" in t or "invalid x-api-key" in t:
        return "Una de las claves de los servicios no es válida. Hay que revisarla en la configuración del servidor."
    if "max_tokens" in t or "se cortó" in t:
        return "La respuesta salió demasiado larga y se cortó. Probá de nuevo o pedí menos cortes."
    return "Algo salió mal al procesar el pedido. Probá de nuevo; si se repite, avisá con el detalle de abajo."


def mostrar_error(titulo: str, error: Exception) -> None:
    st.error(f"**{titulo}** {explicar_error(error)}")
    with st.expander("Detalle técnico"):
        st.code(f"{type(error).__name__}: {error}", language=None)


def guardar(base: Path) -> None:
    analisis_anteriores.clear()  # el análisis nuevo aparece enseguida en «Análisis anteriores»
    """Persiste el análisis actual (JSON con el chat, Markdown y Word)."""
    s = st.session_state
    datos = {"audio": s.nombre, "chat": s.chat, **s.resultado}
    if s.get("motor_aviso"):  # qué motor procesó la entrevista, si no fue Claude
        datos["motor_aviso"] = s.motor_aviso
    base.with_name(base.name + "_momentos.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    me.escribir_md(base.with_name(base.name + "_momentos.md"), s.nombre, s.resultado)
    me.escribir_docx(base.with_name(base.name + "_momentos.docx"), s.nombre, s.resultado)


def cargar(base: Path) -> None:
    datos = json.loads(base.with_name(base.name + "_momentos.json").read_text(encoding="utf-8"))
    dg = json.loads(base.with_name(base.name + "_deepgram.json").read_text(encoding="utf-8"))
    s = st.session_state
    s.bloques = me.intervenciones(dg)
    s.transcripcion = me.transcripcion_como_texto(s.bloques)
    s.nombre = datos.get("audio") or base.name
    s.chat = datos.get("chat", [])
    s.resultado = {"resumen": datos["resumen"], "cortes": datos["cortes"]}
    s.motor_aviso = datos.get("motor_aviso", "")
    me.revisar(s.resultado["cortes"], s.bloques)
    s.base = base


@st.cache_data(ttl=300, show_spinner=False)
def reglas_actuales() -> str:
    """El manual (Neon): 5 min en memoria para que el panel no espere a la base en cada vuelta."""
    return me.leer_reglas()


def guardar_reglas(texto: str, origen: str) -> str:
    lugar = me.guardar_reglas(texto, origen=origen)
    reglas_actuales.clear()
    return lugar


@st.cache_data(ttl=30, show_spinner=False)
def analisis_anteriores() -> dict[str, Path]:
    opciones = {}
    for j in sorted(me.SALIDAS.glob("*_momentos.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        base = j.with_name(j.name[: -len("_momentos.json")])
        if base.with_name(base.name + "_deepgram.json").exists():
            try:
                audio = json.loads(j.read_text(encoding="utf-8")).get("audio") or base.name
            except json.JSONDecodeError:
                continue
            opciones[f"{audio}  ·  {base.name}"] = base
    return opciones


def limpiar_subidas(horas: float = 2) -> None:
    """Borra audios temporales que hayan quedado de un análisis interrumpido."""
    limite = time.time() - horas * 3600
    for f in SUBIDAS.glob("*"):
        if f.is_file() and f.stat().st_mtime < limite:
            f.unlink(missing_ok=True)


def analizar_audio(archivo) -> bool:
    datos = archivo.getvalue()
    huella = hashlib.sha1(datos).hexdigest()[:10]
    nombre = Path(archivo.name)
    tallo = re.sub(r"[^\w\-]+", "_", nombre.stem).strip("_") or "audio"
    base = me.SALIDAS / f"{tallo}_{huella}"
    audio = SUBIDAS / f"{tallo}_{huella}{nombre.suffix.lower()}"

    barra = st.progress(0, text="Preparando el audio…")
    try:
        SUBIDAS.mkdir(exist_ok=True)
        me.SALIDAS.mkdir(exist_ok=True)
        limpiar_subidas()

        json_dg = base.with_name(base.name + "_deepgram.json")
        if json_dg.exists():
            barra.progress(40, text="Este audio ya estaba transcripto: reutilizo la transcripción de Deepgram.")
            dg = json.loads(json_dg.read_text(encoding="utf-8"))
        else:
            clave = os.getenv("DEEPGRAM_API_KEY")
            if not clave:
                raise RuntimeError("Falta configurar DEEPGRAM_API_KEY (variable de entorno o archivo .env)")
            barra.progress(10, text="Paso 1 de 2 · Transcribiendo con Deepgram (nova-3, con hablantes)…")
            audio.write_bytes(datos)
            dg = me.transcribir(audio, clave)
            json_dg.write_text(json.dumps(dg, ensure_ascii=False, indent=1), encoding="utf-8")

        bloques = me.intervenciones(dg)
        texto = me.transcripcion_como_texto(bloques)
        base.with_name(base.name + "_transcripcion.txt").write_text(texto, encoding="utf-8")

        motor = motor_elegido()
        quien = "Gemini Flash (modo pruebas)" if motor == me.MOTOR_GEMINI else "Claude"
        barra.progress(55, text=f"Paso 2 de 2 · Analizando la entrevista con {quien} ({len(bloques)} intervenciones)…")
        info: dict = {}
        resultado = me.analizar(bloques, cliente() if motor != me.MOTOR_GEMINI else None, motor, info)
        me.revisar(resultado["cortes"], bloques)

        s = st.session_state
        s.update(resultado=resultado, bloques=bloques, transcripcion=texto,
                 nombre=archivo.name, base=base, chat=[], motor_aviso=aviso_motor(info))
        guardar(base)
        barra.progress(100, text="Listo.")
        s.subida += 1  # vacía el cargador para liberar la memoria del archivo subido
        return True
    except Exception as error:  # se muestra en pantalla, no se cae la app
        barra.empty()
        mostrar_error("No se pudo analizar la entrevista.", error)
        return False
    finally:
        audio.unlink(missing_ok=True)  # el audio no queda en el servidor: solo la transcripción


# ---------------------------------------------------------------- piezas de interfaz

def encabezado() -> None:
    nombre = html.escape(st.session_state.nombre) if st.session_state.nombre else "Subí una entrevista para empezar"
    st.markdown(
        f'<div class="amb-bar amb-sola">Mejores momentos de entrevistas<span>{nombre}</span></div>',
        unsafe_allow_html=True,
    )


def tarjeta(c: dict) -> str:
    e = html.escape
    dur = c["fin_seg"] - c["inicio_seg"]
    avisos = "".join(f'<div class="amb-aviso">⚠ Revisar: {e(a)}</div>' for a in c.get("avisos", []))
    return (
        f'<div class="amb-card{" aviso" if c.get("avisos") else ""}">'
        f'<h4><span class="amb-num">{c["numero"]}.</span>{e(c["titulo"])}</h4>'
        f'<span class="amb-tc">{me.tc(c["inicio_seg"])} → {me.tc(c["fin_seg"])}</span>'
        f'<span class="amb-meta">{dur:.0f} s · {e(c["hablante"])}</span>'
        f'<div class="amb-quote"><b>Arranca con:</b> «{e(c["frase_inicio"])}»<br>'
        f'<b>Termina con:</b> «{e(c["frase_fin"])}»</div>'
        f'<div class="amb-why"><b>Por qué sirve:</b> {e(c["por_que"])}</div>'
        f"{avisos}</div>"
    )


def boton_copiar_gdocs(contenido_html: str) -> None:
    """Copia HTML con títulos y viñetas al portapapeles (Google Docs lo pega con formato)."""
    st.iframe(
        """
<script>try{document.documentElement.dataset.modo=localStorage.getItem('ambito-tema')==='dark'?'dark':'light'}catch(e){}</script>
<style>
 @font-face { font-family:'Lato'; font-weight:700; font-display:swap; src:url('/ambito/lato-700.woff2') format('woff2'); }
 body { margin:0; font-family:'Lato','Segoe UI',system-ui,sans-serif; }
 /* igual que los botones secundarios de la app */
 button { width:100%; height:40px; background:#fff; color:#022AAA; border:1px solid #C5D3E2; border-radius:8px;
          font-size:14px; font-weight:700; cursor:pointer; font-family:inherit; white-space:nowrap;
          transition:background .15s, border-color .15s; }
 button:hover { background:#F0F5FA; border-color:#55B3D8; }
 html[data-modo=dark] button { background:#0E1636; color:#7FCDE5; border-color:#2E3D72; }
 html[data-modo=dark] button:hover { background:#131D44; border-color:#55B3D8; }
 #contenido { position:absolute; left:-99999px; top:0; }
</style>
<button id="boton" onclick="copiar()">Copiar formato Google Docs</button>
<div id="contenido">__CONTENIDO__</div>
<script>
async function copiar() {
  const d = document.getElementById('contenido'), b = document.getElementById('boton');
  const listo = () => { b.textContent = '¡Copiado! Pegalo con Ctrl+V';
                        setTimeout(() => b.textContent = 'Copiar formato Google Docs', 2500); };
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
</script>""".replace("__CONTENIDO__", contenido_html),
        height=42,
    )


def panel_exportar() -> None:
    s = st.session_state
    r = s.resultado
    st.markdown('<div class="amb-cat" style="margin-top:8px">Exportar para editores</div>', unsafe_allow_html=True)
    c1, c2, c3, _ = st.columns([1, 1, 1, 1.4])
    archivo = Path(s.nombre).name.split(".")[0] + "_momentos"
    c1.download_button("Descargar Word (.docx)", me.docx_en_bytes(s.nombre, r), f"{archivo}.docx",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       type="primary", use_container_width=True)
    with c2:
        boton_copiar_gdocs(me.generar_html(s.nombre, r))
    c3.download_button("Descargar Markdown (.md)", me.generar_md(s.nombre, r), f"{archivo}.md", mime="text/markdown",
                       use_container_width=True)


def panel_resultados() -> None:
    r = st.session_state.resultado
    st.markdown(f'<div class="amb-cat" style="margin-top:4px">Resumen</div>'
                f'<div class="amb-resumen">{html.escape(r["resumen"])}</div>', unsafe_allow_html=True)
    for cat, cortes in me.por_categoria(r["cortes"]).items():
        extra = f" · hasta {me.limite_gancho()} s" if cat == "Ganchos virales" else ""
        st.markdown(f'<div class="amb-cat">{html.escape(cat)} <small>({len(cortes)}{extra})</small></div>',
                    unsafe_allow_html=True)
        if not cortes:
            st.markdown('<div class="amb-vacio">Sin cortes en esta categoría.</div>', unsafe_allow_html=True)
        for c in cortes:
            st.markdown(tarjeta(c), unsafe_allow_html=True)

    with st.expander("Ver transcripción completa"):
        st.text(st.session_state.transcripcion)


def panel_chat() -> None:
    s = st.session_state
    st.markdown('<div class="amb-seccion">Chat de refinamiento</div>', unsafe_allow_html=True)
    st.caption('Ej.: "Acortá el corte 2 a 30 segundos", "Buscá también momentos donde hable de economía", '
               '"Recordá para siempre que los ganchos nunca superen los 35 segundos".')
    caja = st.container(height=560, border=True)
    for m in s.chat:
        caja.chat_message(m["rol"], avatar=icono() if m["rol"] == "assistant" else None).markdown(m["texto"])

    pedido = st.chat_input("Pedile un cambio a los cortes…")
    if not pedido:
        return
    s.chat.append({"rol": "user", "texto": pedido})
    caja.chat_message("user").markdown(pedido)
    with caja.chat_message("assistant", avatar=icono()):
        with st.spinner("Aplicando el cambio…"):
            try:
                motor = motor_elegido()
                info: dict = {}
                r = me.refinar(pedido, s.bloques, s.resultado, s.chat[:-1],
                               cliente() if motor != me.MOTOR_GEMINI else None, motor, info)
            except Exception as error:
                s.chat.append({"rol": "assistant", "texto": f"No pude aplicar el cambio. {explicar_error(error)}"})
                print(f"Chat: {type(error).__name__}: {error}", flush=True)
                st.rerun()
    respuesta = r["respuesta"].strip()
    if aviso_motor(info):
        respuesta += f"\n\n_{aviso_motor(info)}_"
    if r["reglas_actualizadas"].strip():
        try:
            lugar = guardar_reglas(r["reglas_actualizadas"], origen=f"chat: {pedido[:200]}")
            respuesta += f"\n\n**Regla guardada en {lugar}.** Se va a aplicar en todos los análisis."
        except Exception as error:
            respuesta += f"\n\n**No pude guardar la regla:** {error}. Probá de nuevo o editala a mano."
    s.resultado = {"resumen": r["resumen"], "cortes": r["cortes"]}
    me.revisar(s.resultado["cortes"], s.bloques)
    s.chat.append({"rol": "assistant", "texto": respuesta})
    guardar(s.base)
    st.rerun()


def analisis_previos() -> None:
    """Abrir un análisis guardado (antes estaba en la barra lateral, que corría el menú al cambiar de pestaña)."""
    opciones = analisis_anteriores()
    if not opciones:
        st.caption("Todavía no hay análisis guardados.")
        return
    col_sel, col_btn = st.columns([3, 1], vertical_alignment="bottom")
    elegido = col_sel.selectbox("O abrí un análisis anterior", list(opciones), key="analisis_previo")
    if col_btn.button("Abrir análisis", use_container_width=True):
        cargar(opciones[elegido])
        st.rerun()


def origen_reglas() -> str:
    return "la base de datos PostgreSQL" if me.usa_base_de_datos() else "el archivo reglas_editoriales.md (modo local)"


def panel_reglas() -> None:
    actuales = reglas_actuales()
    st.caption(f"El manual se guarda en {origen_reglas()} y se lee completo en cada análisis. "
               "Los cambios guardados acá se aplican desde el próximo análisis o pedido al chat.")
    col_editor, col_vista = st.columns(2, gap="large")
    with col_editor:
        st.markdown('<div class="amb-seccion">Editar (Markdown)</div>', unsafe_allow_html=True)
        # la clave depende del contenido: si el chat guarda una regla, el editor se recarga
        clave = "reglas_" + hashlib.sha1(actuales.encode("utf-8")).hexdigest()[:8]
        texto = st.text_area("Reglas", actuales, height=560, key=clave, label_visibility="collapsed")
        c1, c2 = st.columns(2)
        guardar_cambios = c1.button("Guardar cambios", type="primary", use_container_width=True,
                                    disabled=texto.strip() == actuales.strip() or not texto.strip())
        if c2.button("Descartar cambios", use_container_width=True, disabled=texto.strip() == actuales.strip()):
            del st.session_state[clave]
            st.rerun()
        if guardar_cambios:
            try:
                lugar = guardar_reglas(texto, origen="edición manual")
                st.session_state.aviso_reglas = f"Reglas guardadas en {lugar}."
                st.rerun()
            except Exception as error:
                st.error(f"No se pudieron guardar las reglas: {error}")
        if st.session_state.get("aviso_reglas"):
            st.success(st.session_state.pop("aviso_reglas"))
    with col_vista:
        st.markdown('<div class="amb-seccion">Vista previa</div>', unsafe_allow_html=True)
        with st.container(height=560, border=True):
            st.markdown(texto)


def estado_vacio(icono_txt: str, titulo: str, texto: str, pasos: list[str] | None = None) -> None:
    """Qué hacer cuando todavía no hay nada cargado (mismo diseño en todas las secciones)."""
    lista = "".join(f"<li>{p}</li>" for p in pasos or [])
    st.markdown(
        f'<div class="amb-vacio-bloque"><div class="ico" aria-hidden="true">{icono_txt}</div><div>'
        f'<h4>{titulo}</h4><p>{texto}</p>{f"<ol>{lista}</ol>" if lista else ""}</div></div>',
        unsafe_allow_html=True,
    )


def panel_analisis() -> None:
    # entrada: subir el audio (una sola acción principal)
    with st.container(border=True):
        st.markdown('<div class="amb-paso">Nueva entrevista</div>', unsafe_allow_html=True)
        col_subir, col_boton = st.columns([3, 1], vertical_alignment="center")
        with col_subir:
            archivo = st.file_uploader("Audio de la entrevista (.mp3 o .wav, hasta 200 MB)",
                                       type=["mp3", "wav"], key=f"audio_{st.session_state.subida}")
        with col_boton:
            analizar = st.button("Analizar entrevista", type="primary", use_container_width=True,
                                 disabled=archivo is None)
        analisis_previos()
        with st.expander("Opciones avanzadas", expanded=False):
            st.radio("Motor de análisis", list(MOTORES), format_func=MOTORES.get, key="motor_ia",
                     help="En automático analiza Claude; si no responde (sin saldo, límite de uso, sobrecarga o "
                          "timeout), lo hace Gemini Flash con el mismo formato. «Forzar Gemini» sirve para probar "
                          "sin gastar Claude (vale también para el chat).")
    if analizar and archivo is not None:
        if analizar_audio(archivo):
            st.rerun()

    # resultados y edición
    if st.session_state.resultado:
        if st.session_state.get("motor_aviso"):
            st.info(st.session_state.motor_aviso, icon=":material/swap_horiz:")
        panel_exportar()
        col_res, col_chat = st.columns([3, 2], gap="large")
        with col_res:
            panel_resultados()
        with col_chat:
            panel_chat()
    else:
        estado_vacio("1", "Todavía no hay una entrevista analizada",
                     "Subí el audio arriba y tocá <b>Analizar entrevista</b>. También podés abrir un análisis "
                     "anterior en el mismo bloque.",
                     ["Se transcribe con hablantes (Deepgram).",
                      "Se buscan los mejores momentos según las reglas editoriales.",
                      "Revisás los cortes, los ajustás por chat y exportás a Word o Google Docs."])


# ---------------------------------------------------------------- página

if not acceso():
    st.stop()

iniciar_estado()


def pagina_guionado() -> None:
    """Módulo original de mejores momentos, sin cambios."""
    encabezado()
    tab_analisis, tab_reglas = st.tabs(["Análisis", "Ver / Editar Reglas Editoriales"])
    with tab_reglas:
        panel_reglas()

    with tab_analisis:
        panel_analisis()


def pagina_contenidos() -> None:
    from contenidos import pagina as herramientas_contenidos

    st.markdown('<div class="amb-bar amb-sola">Contenidos para redes<span>Placas · carruseles · portadas</span></div>',
                unsafe_allow_html=True)
    herramientas_contenidos.mostrar()


def pagina_planilla() -> None:
    from planilla import pagina as planilla

    st.markdown('<div class="amb-bar amb-sola">Planilla del equipo<span>Pauta compartida</span></div>',
                unsafe_allow_html=True)
    planilla.mostrar()


def pagina_comercial() -> None:
    from comercial import pagina as propuestas  # se carga recién al abrir la pestaña

    propuestas.mostrar()


PAGINAS = [
    st.Page(pagina_guionado, title="Analista online", url_path="guionado", default=True),
    st.Page(pagina_contenidos, title="Contenidos", url_path="contenidos"),
    st.Page(pagina_planilla, title="Planilla", url_path="planilla"),
    st.Page(pagina_comercial, title="Comercial", url_path="comercial"),
]
actual = st.navigation(PAGINAS, position="hidden")

# la línea que explica cada sección, centrada debajo del menú
INCISOS = {
    "guionado": "Subí tus entrevistas en MP3 y encontrá sus mejores momentos para redes.",
    "contenidos": "Armá placas, carruseles y portadas con el sistema gráfico de Ámbito.",
    "planilla": "Organizá el mes: piezas en curso, listas y publicadas.",
    "comercial": "Del brief a la presentación 16:9 con la estética de Ámbito, lista para editar y descargar.",
}




def cabecera() -> None:
    """Una sola marca arriba y, debajo, el menú centrado entre dos líneas finas."""
    st.markdown(f'<div class="amb-logo"><img src="data:image/png;base64,{logo_b64()}" alt="ámbito"></div>',
                unsafe_allow_html=True)
    with st.container(key="amb_menu"):
        for col, pagina in zip(st.columns(len(PAGINAS)), PAGINAS):
            with col:
                if pagina.url_path == actual.url_path:
                    st.markdown(f'<div class="amb-menu-activo">{html.escape(pagina.title)}</div>', unsafe_allow_html=True)
                else:
                    st.page_link(pagina, label=pagina.title)
    inciso = INCISOS.get(actual.url_path or "guionado")  # la página de inicio no tiene ruta propia
    if inciso:
        st.markdown(f'<p class="amb-inciso">{html.escape(inciso)}</p>', unsafe_allow_html=True)
    mr.aviso_destino(actual.url_path or "guionado")  # qué cambió Mr. Ámbito en esta vista, si la trajo él
    with st.container(key="amb_scripts"):  # scripts sin alto: fuera del flujo, no dejan hueco
        components.html(TEMA_JS, height=0)
        components.html(SESION_JS.replace("__NUEVA__", json.dumps(st.session_state.pop("sesion_nueva", ""))), height=0)


# Sesión: guarda la cookie de 24 h recién firmada (una vez, después de la contraseña) y pone el botón
# discreto "Cerrar sesión", que borra la cookie y vuelve al acceso.
SESION_JS = """<script>
(function(){
// corre en la página principal: este cuadro lo descarta la app al cambiar de pantalla
const P=window.parent,D=P.document,nueva=__NUEVA__;
const s=D.createElement('script');s.textContent=`(function(){
const nueva=${JSON.stringify(nueva)};
if(nueva)fetch('/api/sesion',{method:'POST',headers:{'X-Sesion':nueva},credentials:'same-origin'}).catch(()=>{});
if(document.getElementById('amb-salir'))return;
const b=document.createElement('button');b.id='amb-salir';b.type='button';b.className='amb-salir';b.textContent='Cerrar sesión';
b.addEventListener('click',async()=>{b.disabled=true;try{await fetch('/api/salir',{method:'POST',credentials:'same-origin'})}catch(e){}location.replace('/');});
document.body.appendChild(b);
})();`;
D.head.appendChild(s);s.remove();
})();
</script>"""


def contexto_mr() -> dict:
    """Lo que Mr. Ámbito necesita saber de Analista online (se calcula solo cuando alguien le escribe)."""
    return {"analisis_cargado": st.session_state.get("nombre", "") if st.session_state.get("resultado") else "",
            "analisis_guardados": list(analisis_anteriores())}


mr.aplicar_pendientes()  # antes de cualquier widget: lo que Mr. Ámbito dejó prellenado
cabecera()
try:
    actual.run()  # st.navigation: solo corre el código de la pestaña abierta
except Exception as error:  # ScriptControlException (rerun/stop) es BaseException: no pasa por acá
    if type(error).__module__.startswith("streamlit.runtime.scriptrunner"):
        raise
    import sys
    import traceback

    print(traceback.format_exc(), file=sys.stderr, flush=True)
    st.error("Esta sección tuvo un problema y no se pudo mostrar. Probá de nuevo o cambiá de pestaña; "
             "el resto de la app sigue funcionando.")
# al final, en su fragmento: no demora ni corre el contenido de la pestaña
mr.panel(actual.url_path or "guionado", {p.url_path or "guionado": p for p in PAGINAS}, contexto_mr)
