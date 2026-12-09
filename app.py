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
import ui_comun  # liviano: solo Streamlit (la IA y la memoria se cargan al analizar)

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
// Mr. Ámbito: abrir y cerrar sin viaje al servidor (data-mr="1" en <html>; el panel y el lanzador siempre están en la página).
// El clic se atiende en captura y no le llega a Streamlit, así no hay rerun. Queda guardado para volver a abrirlo al navegar o recargar.
const KM='ambito-mr',R=document.documentElement;
const mr=(abrir)=>{if(abrir)R.dataset.mr='1';else delete R.dataset.mr;try{sessionStorage.setItem(KM,abrir?'1':'0')}catch(e){}
 if(abrir)setTimeout(()=>{const i=document.querySelector('.st-key-mr_panel [data-testid="stTextInput"] input');if(i)i.focus()},60);};
try{if(sessionStorage.getItem(KM)==='1')R.dataset.mr='1'}catch(e){}
document.addEventListener('click',e=>{const t=e.target;if(!t||!t.closest)return;
 if(t.closest('.st-key-mr_lanzador button')){e.stopPropagation();e.preventDefault();mr(true);}
 else if(t.closest('.st-key-mr_cerrar button')){e.stopPropagation();e.preventDefault();mr(false);}},true);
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
                         "nombre": "", "base": None, "chat": [], "subida": 0, "rev": 0}.items():
        st.session_state.setdefault(clave, valor)


def explicar_error(error: Exception) -> str:
    """El error en palabras del equipo: qué pasó y qué hacer (el detalle técnico va aparte)."""
    t = str(error).lower()
    if "deepgram_api_key" in t:
        return "Falta la clave de Deepgram (DEEPGRAM_API_KEY) en el servidor: sin ella no se puede transcribir."
    if "deepgram" in t or "listen" in t:
        return "Deepgram no pudo transcribir el audio. Revisá que el archivo se escuche bien y probá de nuevo."
    if "gemini_api_key" in t:
        return "Falta la clave de Gemini (GEMINI_API_KEY) en el servidor: sin ella no se puede analizar."
    if "max_tokens" in t or "se cortó" in t:
        return "La respuesta salió demasiado larga y se cortó. Probá de nuevo o pedí menos cortes."
    if "rechazó la clave" in t or "authentication" in t or "401" in t:
        return "Una de las claves de los servicios no es válida. Hay que revisarla en la configuración del servidor."
    if "gemini" in t and ("503" in t or "429" in t or "demand" in t or "límite" in t):
        return "Gemini está con mucha demanda en este momento. Esperá un minuto y probá de nuevo."
    if "gemini" in t:
        return "Gemini no pudo procesar el pedido. Probá de nuevo en un rato."
    if "timeout" in t or "timed out" in t:
        return "El análisis tardó demasiado. Probá de nuevo; si se repite, usá un audio más corto."
    return "Algo salió mal al procesar el pedido. Probá de nuevo; si se repite, avisá con el detalle de abajo."


def mostrar_error(titulo: str, error: Exception) -> None:
    st.error(f"**{titulo}** {explicar_error(error)}")
    with st.expander("Detalle técnico"):
        st.code(f"{type(error).__name__}: {error}", language=None)


def guardar(base: Path) -> None:
    """Persiste el análisis actual (JSON con el chat, Markdown y Word)."""
    s = st.session_state
    datos = {"audio": s.nombre, "chat": s.chat, **s.resultado}
    base.with_name(base.name + "_momentos.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    me.escribir_md(base.with_name(base.name + "_momentos.md"), s.nombre, s.resultado)
    me.escribir_docx(base.with_name(base.name + "_momentos.docx"), s.nombre, s.resultado)
    analisis_anteriores.clear()  # el análisis nuevo aparece enseguida en «Análisis anteriores»


def cargar(base: Path) -> None:
    datos = json.loads(base.with_name(base.name + "_momentos.json").read_text(encoding="utf-8"))
    dg = json.loads(base.with_name(base.name + "_deepgram.json").read_text(encoding="utf-8"))
    s = st.session_state
    s.bloques = me.intervenciones(dg)
    s.transcripcion = me.transcripcion_como_texto(s.bloques)
    s.nombre = datos.get("audio") or base.name
    s.chat = datos.get("chat", [])
    s.resultado = {"resumen": datos["resumen"], "cortes": datos["cortes"]}
    s.rev += 1  # las tarjetas editables se dibujan de cero con lo cargado
    me.revisar(s.resultado["cortes"], s.bloques, ui_comun.reglas_cache("audio"))
    s.base = base


@st.cache_data(ttl=60, show_spinner=False)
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

        barra.progress(55, text=f"Paso 2 de 2 · Analizando la entrevista con Gemini ({len(bloques)} intervenciones)…")
        resultado = me.analizar(bloques, ui_comun.memoria_para("audio"))
        me.revisar(resultado["cortes"], bloques, ui_comun.reglas_cache("audio"))

        s = st.session_state
        s.update(resultado=resultado, bloques=bloques, transcripcion=texto,
                 nombre=archivo.name, base=base, chat=[], rev=s.rev + 1)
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


def mmss(segundos: float) -> str:
    n = int(max(0.0, segundos))
    return f"{n // 60:02d}:{n % 60:02d}"


# ---- edición de las tarjetas: cada cambio actualiza el corte, se guarda y queda como ejemplo Ámbito

CAMPOS_EDITABLES = ("titulo", "por_que")


def _corte(numero: int) -> dict | None:
    return next((c for c in st.session_state.resultado["cortes"] if c.get("numero") == numero), None)


def _guardar_ejemplos(numero: int, campos: tuple[str, ...]) -> bool:
    """Guarda como ejemplo Ámbito lo que cambió del corte respecto de la propuesta de la IA."""
    import memoria_ia

    s = st.session_state
    c = _corte(numero)
    if c is None:
        return False
    hubo = False
    for campo in campos:
        original = c.get("ia_" + campo, c[campo])
        if memoria_ia.guardar_ejemplo("audio", f"{s.base.name}:{numero}:{campo}", "", campo, original, c[campo]):
            hubo = True
    if hubo:
        ui_comun.ejemplos_cache.clear()
    return hubo


def al_editar(clave_widget: str, numero: int, campo: str) -> None:
    """on_change de un campo de la tarjeta: el corte toma el texto nuevo, se persiste y se guarda como ejemplo."""
    s = st.session_state
    c = _corte(numero)
    nuevo = (s.get(clave_widget) or "").strip()
    if c is None or not nuevo or nuevo == c[campo]:
        return
    c.setdefault("ia_" + campo, c[campo])  # la propuesta original de la IA, la primera vez que se toca
    c[campo] = nuevo
    try:
        guardar(s.base)  # el Word, el Markdown y el JSON salen con la versión editada
        if _guardar_ejemplos(numero, (campo,)):
            st.toast("Guardado como ejemplo Ámbito")
    except Exception as error:
        st.toast(f"No se pudo guardar la edición: {error}")


def guardar_como_ejemplo(numero: int) -> None:
    try:
        st.toast("Guardado como ejemplo Ámbito" if _guardar_ejemplos(numero, CAMPOS_EDITABLES)
                 else "Todavía no cambiaste nada de este corte respecto de la propuesta.")
    except Exception as error:
        st.toast(f"No se pudo guardar el ejemplo: {error}")


def tarjeta(c: dict) -> None:
    """Un corte: título y «por qué sirve» editables; el resto (tiempos, frases de la transcripción) es de lectura."""
    e = html.escape
    n = c["numero"]
    rev = st.session_state.rev
    dur = c["fin_seg"] - c["inicio_seg"]
    avisos = "".join(f'<div class="amb-aviso">⚠ Revisar: {e(a)}</div>' for a in c.get("avisos", []))
    with st.container(border=True):
        st.markdown(
            f'<span class="amb-num">{n}.</span>'
            f'<span class="amb-tc">{mmss(c["inicio_seg"])} → {mmss(c["fin_seg"])}</span>'
            f'<span class="amb-meta">{dur:.0f} s · {e(c["hablante"])}</span>',
            unsafe_allow_html=True)
        k_tit, k_por = f"c{rev}_{n}_titulo", f"c{rev}_{n}_por_que"
        st.text_input("Título", c["titulo"], key=k_tit, label_visibility="collapsed",
                      on_change=al_editar, args=(k_tit, n, "titulo"))
        st.markdown(f'<div class="amb-quote"><b>Arranca con:</b> «{e(c["frase_inicio"])}»<br>'
                    f'<b>Termina con:</b> «{e(c["frase_fin"])}»</div>', unsafe_allow_html=True)
        st.text_area("Por qué sirve", c["por_que"], key=k_por, height=80,
                     on_change=al_editar, args=(k_por, n, "por_que"))
        if avisos:
            st.markdown(avisos, unsafe_allow_html=True)
        st.button("Guardar como ejemplo Ámbito", key=f"c{rev}_{n}_ejemplo", on_click=guardar_como_ejemplo, args=(n,))


def panel_exportar() -> None:
    s = st.session_state
    r = s.resultado
    st.markdown('<div class="amb-cat" style="margin-top:8px">Exportar para editores</div>', unsafe_allow_html=True)
    c1, c2, c3 = st.columns(3)
    archivo = Path(s.nombre).name.split(".")[0] + "_momentos"
    c1.download_button("Descargar Word (.docx)", me.docx_en_bytes(s.nombre, r), f"{archivo}.docx",
                       mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                       type="primary", use_container_width=True)
    with c2:
        ui_comun.boton_copiar_html(me.generar_html(s.nombre, r))
    c3.download_button("Descargar Markdown (.md)", me.generar_md(s.nombre, r), f"{archivo}.md", mime="text/markdown",
                       use_container_width=True)


@st.fragment
def panel_resultados() -> None:
    """Resumen, exportación y cortes. Es un fragmento: editar un corte no vuelve a dibujar el resto de la página."""
    r = st.session_state.resultado
    panel_exportar()  # adentro del fragmento: los archivos salen siempre con lo último editado
    st.markdown(f'<div class="amb-cat" style="margin-top:4px">Resumen</div>'
                f'<div class="amb-resumen">{html.escape(r["resumen"])}</div>', unsafe_allow_html=True)
    limite = me.limite_gancho(ui_comun.reglas_cache("audio"))
    for cat, cortes in me.por_categoria(r["cortes"]).items():
        extra = f" · hasta {limite} s" if cat == "Ganchos virales" else ""
        st.markdown(f'<div class="amb-cat">{html.escape(cat)} <small>({len(cortes)}{extra})</small></div>',
                    unsafe_allow_html=True)
        if not cortes:
            st.markdown('<div class="amb-vacio">Sin cortes en esta categoría.</div>', unsafe_allow_html=True)
        for c in cortes:
            tarjeta(c)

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
                r = me.refinar(pedido, s.bloques, s.resultado, s.chat[:-1], ui_comun.memoria_para("audio"))
            except Exception as error:
                s.chat.append({"rol": "assistant", "texto": f"No pude aplicar el cambio. {explicar_error(error)}"})
                print(f"Chat: {type(error).__name__}: {error}", flush=True)
                st.rerun()
    respuesta = r["respuesta"].strip()
    if r["reglas_actualizadas"].strip():
        try:
            import memoria_ia

            memoria_ia.guardar_reglas("audio", r["reglas_actualizadas"], origen=f"chat: {pedido[:200]}")
            ui_comun.reglas_cache.clear()
            respuesta += "\n\n**Regla guardada en «Reglas y criterio Ámbito».** Se va a aplicar en todos los análisis."
        except Exception as error:
            respuesta += f"\n\n**No pude guardar la regla:** {error}. Probá de nuevo o editala a mano."
    s.resultado = {"resumen": r["resumen"], "cortes": r["cortes"]}
    s.rev += 1  # los cortes cambiaron: las tarjetas editables se dibujan de cero
    me.revisar(s.resultado["cortes"], s.bloques, ui_comun.reglas_cache("audio"))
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
            archivo = st.file_uploader("Audio de la entrevista (.mp3, .wav, .m4a u .ogg, hasta 200 MB)",
                                       type=["mp3", "wav", "m4a", "ogg"], key=f"audio_{st.session_state.subida}")
        with col_boton:
            analizar = st.button("Analizar entrevista", type="primary", use_container_width=True,
                                 disabled=archivo is None)
        analisis_previos()
    if analizar and archivo is not None:
        if analizar_audio(archivo):
            st.rerun()

    # resultados y edición
    if st.session_state.resultado:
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
    """Analista Audio: mejores momentos de entrevistas."""
    encabezado()
    panel_analisis()
    ui_comun.expander_reglas("audio")  # al pie de la vista


def pagina_editorial() -> None:
    from analista_editorial import pagina as analista_editorial  # se carga recién al abrir la pestaña

    st.markdown('<div class="amb-bar amb-sola">Analista Editorial<span>Placas · carrusel · dato duro · copy</span></div>',
                unsafe_allow_html=True)
    analista_editorial.mostrar()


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
    st.Page(pagina_guionado, title="Analista Audio", url_path="guionado", default=True),
    st.Page(pagina_editorial, title="Analista Editorial", url_path="analista-editorial"),
    st.Page(pagina_contenidos, title="Contenidos", url_path="contenidos"),
    st.Page(pagina_planilla, title="Planilla", url_path="planilla"),
    st.Page(pagina_comercial, title="Comercial", url_path="comercial"),
]
actual = st.navigation(PAGINAS, position="hidden")

# la línea que explica cada sección, centrada debajo del menú
INCISOS = {
    "guionado": "Subí tus entrevistas en audio y encontrá sus mejores momentos para redes.",
    "analista-editorial": "Pegá una nota y obtené placas, carrusel, dato duro y copy con el criterio de Ámbito.",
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
    """Lo que Mr. Ámbito necesita saber de Analista Audio (se calcula solo cuando alguien le escribe)."""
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
