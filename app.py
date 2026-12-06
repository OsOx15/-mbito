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
import sesion

load_dotenv(me.CARPETA / ".env")

# ---------------------------------------------------------------- lo primero: configuración y estilo
# Van antes que todo para que la app no se vea desacomodada ni un instante al abrir o al entrar.
_ICONO = me.CARPETA / "estaticos" / "favicon.png"
st.set_page_config(page_title="Ámbito · Mejores momentos", layout="wide",
                   page_icon=str(_ICONO) if _ICONO.exists() else None)

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Merriweather:wght@700;900&display=swap');
:root { --azul:#022aaa; --editorial:#0088cd; --acento:#55b3d8; --acento2:#7fcde5; --celeste:#bfe6ef; --fondo:#F8FAFC; }
html, body, .stApp, .stMarkdown, button, input, textarea { font-family:'Inter','Roboto',system-ui,sans-serif; }
.stApp { background:var(--fondo); }
/* sin el marco de Streamlit desde el primer cuadro: ni menú, ni barra superior, ni pie, ni la franja de colores */
#MainMenu, footer, [data-testid="stDecoration"], .stAppDeployButton, [data-testid="stStatusWidget"] { display:none !important; }
header[data-testid="stHeader"] { visibility:hidden; height:0; min-height:0; background:transparent; }
/* la flecha para volver a abrir la barra lateral sigue a mano */
header[data-testid="stHeader"] [data-testid="stExpandSidebarButton"],
[data-testid="stSidebarCollapsedControl"] { visibility:visible; position:fixed; top:14px; left:16px; z-index:1000; }
.block-container { padding-top:1.2rem; max-width:1440px; }

.amb-top { background:#fff; border:1px solid #e3e9f2; border-bottom:none; border-radius:14px 14px 0 0;
           padding:18px 28px; display:flex; align-items:center; }
.amb-top img { height:42px; }
.amb-bar { background:var(--azul); color:#fff; border-radius:0 0 14px 14px; padding:11px 28px; margin-bottom:22px;
           display:flex; justify-content:space-between; align-items:center; font-weight:600; letter-spacing:.01em; }
.amb-bar.amb-sola { border-radius:14px; }
.amb-logo { display:flex; justify-content:center; padding:6px 0 14px; }
.amb-logo img { height:44px; }
/* menú centrado entre dos líneas sutiles */
.st-key-amb_menu { border-top:1px solid #e2e8f0; border-bottom:1px solid #e2e8f0; padding:8px 0; margin-bottom:4px; }
.stApp .amb-inciso { text-align:center; color:#334155; font-size:1.02rem; font-weight:500; letter-spacing:.005em; margin:2px 0 20px !important; }
.stApp .amb-inciso::before { content:''; display:inline-block; width:6px; height:6px; border-radius:50%; background:#0088cd; margin-right:9px; vertical-align:2px; }
.st-key-amb_menu [data-testid="stHorizontalBlock"] { justify-content:center; gap:6px; flex-wrap:wrap; }
.st-key-amb_menu [data-testid="stColumn"] { flex:0 0 auto !important; width:auto !important; min-width:0 !important; }
.st-key-amb_menu [data-testid="stPageLink"] a { border-radius:8px; padding:6px 16px; margin:0; }
.st-key-amb_menu [data-testid="stPageLink"] a:hover { background:#eef2f6; }
.st-key-amb_menu [data-testid="stPageLink"] p { color:#475569; font-weight:500; font-size:.92rem; }
.amb-menu-activo { padding:6px 16px; border-radius:8px; background:#fff; color:var(--azul); font-weight:600; font-size:.92rem;
    line-height:1.6; box-shadow:0 1px 2px rgba(15,23,42,.08), 0 0 0 1px #e2e8f0; white-space:nowrap; }
.amb-bar span { color:#dbeafe; font-weight:500; font-size:.9rem; }

h1, h2, h3 { color:var(--azul) !important; }
.amb-seccion { color:var(--azul); font-weight:700; font-size:1.05rem; margin:4px 0 10px; }
.amb-cat { color:var(--editorial); font-weight:700; font-size:.95rem; text-transform:uppercase; letter-spacing:.07em;
           border-bottom:2px solid var(--acento2); padding-bottom:6px; margin:26px 0 12px; }
.amb-cat small { color:#64748b; font-weight:600; }
.amb-vacio { color:#64748b; font-style:italic; font-size:.92rem; }
.amb-resumen { background:#fff; border:1px solid #e3e9f2; border-left:4px solid var(--editorial); border-radius:10px;
               padding:14px 18px; color:#334155; line-height:1.55; }

.amb-card { background:#fff; border:1px solid #e3e9f2; border-left:4px solid var(--acento); border-radius:10px;
            padding:16px 20px; margin-bottom:14px; box-shadow:0 1px 3px rgba(2,42,170,.05); }
.amb-card.aviso { border-left-color:#C0392B; }
.amb-card h4 { font-family:'Merriweather',Georgia,serif; color:#0b1b3f; font-size:1.1rem; line-height:1.4; margin:0 0 10px; padding:0; }
.amb-num { color:var(--azul); margin-right:8px; }
.amb-tc { display:inline-block; background:#eef8fc; color:#03618f; border:1px solid var(--acento2); border-radius:999px;
          padding:2px 11px; font-size:.82rem; font-weight:600; font-variant-numeric:tabular-nums; }
.amb-meta { color:#64748b; font-size:.85rem; margin-left:8px; }
.amb-quote { background:var(--celeste); border-radius:8px; padding:10px 14px; margin:12px 0 10px; font-size:.92rem;
             color:#0b2a45; line-height:1.55; }
.amb-quote b { color:var(--azul); font-weight:600; }
.amb-why { font-size:.92rem; color:#334155; line-height:1.55; }
.amb-why b { color:var(--editorial); }
.amb-aviso { color:#C0392B; font-size:.84rem; font-weight:600; margin-top:8px; }

/* botones: primario azul lleno, secundario blanco con borde gris (sobrio) */
.stButton button, .stDownloadButton button, [data-testid="stFormSubmitButton"] button {
    border-radius:8px; min-height:40px; font-weight:600; transition:background .15s, border-color .15s, box-shadow .15s; }
.stButton button[kind="primary"], .stDownloadButton button[kind="primary"], [data-testid="stFormSubmitButton"] button {
    background:var(--azul); border:1px solid var(--azul); color:#fff; box-shadow:0 1px 2px rgba(2,42,170,.25); }
.stButton button[kind="primary"]:hover, .stDownloadButton button[kind="primary"]:hover, [data-testid="stFormSubmitButton"] button:hover {
    background:#0322c4; border-color:#0322c4; color:#fff; }
.stButton button[kind="secondary"], .stDownloadButton button[kind="secondary"] {
    background:#fff; color:var(--azul); border:1px solid #cbd5e1; box-shadow:0 1px 2px rgba(15,23,42,.05); }
.stButton button[kind="secondary"]:hover, .stDownloadButton button[kind="secondary"]:hover {
    background:#f1f5f9; color:var(--azul); border-color:#94a3b8; }
.stButton button:focus-visible, .stDownloadButton button:focus-visible { outline:2px solid var(--editorial); outline-offset:2px; }

/* desplegables y campos */
[data-testid="stSelectbox"] div[data-baseweb="select"] > div, [data-testid="stTextInput"] div[data-baseweb="input"],
[data-testid="stTextArea"] div[data-baseweb="textarea"] {
    background:#fff; border:1px solid #cbd5e1; border-radius:8px; transition:border-color .15s, box-shadow .15s; }
[data-testid="stSelectbox"] div[data-baseweb="select"] > div:hover { border-color:#94a3b8; }
[data-testid="stSelectbox"] div[data-baseweb="select"] > div:focus-within, [data-testid="stTextInput"] div[data-baseweb="input"]:focus-within,
[data-testid="stTextArea"] div[data-baseweb="textarea"]:focus-within { border-color:var(--editorial); box-shadow:0 0 0 3px rgba(0,136,205,.15); }
[data-testid="stSelectbox"] [role="group"] { background:#fff; border:1px solid #cbd5e1; border-radius:8px; transition:border-color .15s, box-shadow .15s; }
[data-testid="stSelectbox"] [role="group"]:hover { border-color:#94a3b8; }
[data-testid="stSelectbox"] [role="group"]:focus-within { border-color:var(--editorial); box-shadow:0 0 0 3px rgba(0,136,205,.15); }
[data-testid="stSelectbox"] label p { font-size:.72rem; font-weight:600; letter-spacing:.06em; text-transform:uppercase; color:#475569; }
.stButton button:disabled, .stButton button:disabled:hover { background:#e2e8f0 !important; border-color:#e2e8f0 !important;
    color:#94a3b8 !important; }
[data-testid="stFileUploaderDropzone"] { background:#fff; border:2px dashed var(--acento2); }
[data-testid="stFileUploaderDropzone"]:hover { border-color:var(--acento); }
[data-testid="stProgress"] div[role="progressbar"] > div > div > div { background:linear-gradient(90deg,var(--acento),var(--acento2)); }
[data-testid="stChatInput"]:focus-within { border-color:var(--acento) !important; }
a { color:var(--editorial); }

.amb-login-titulo { font-family:'Merriweather',Georgia,serif; color:var(--azul); font-size:1.35rem; margin:26px 0 4px; }
.amb-login-texto { color:#64748b; font-size:.92rem; margin-bottom:14px; }
[data-testid="stForm"] { background:#fff; border:1px solid #e3e9f2; border-radius:12px; padding:22px 24px; }

/* botón claro/oscuro (uno solo para toda la app, abajo a la izquierda) */
.amb-tema { position:fixed; left:16px; bottom:16px; z-index:999990; display:inline-flex; align-items:center; gap:8px;
    min-height:40px; padding:0 16px 0 12px; border-radius:22px; border:1px solid #cbd5e1; background:#fff; color:#0F172A;
    font:600 13.5px 'Inter','Roboto',system-ui,sans-serif; box-shadow:0 2px 10px rgba(15,23,42,.12); cursor:pointer; }
.amb-tema:hover { border-color:var(--editorial); }
/* cerrar sesión: discreto, arriba a la derecha */
.amb-salir { position:fixed; top:14px; right:18px; z-index:999990; background:none; border:0; padding:6px 8px; border-radius:8px;
             font:500 13px 'Inter',system-ui,sans-serif; color:#64748b; cursor:pointer; }
.amb-salir:hover { color:var(--azul); background:#eef2f7; }
html[data-modo="dark"] .amb-salir { color:#a3a8bd; }
html[data-modo="dark"] .amb-salir:hover { color:#eef0f6; background:#1c2236; }
.amb-tema svg { width:19px; height:19px; flex:none; }

/* ---------- modo oscuro ---------- */
html[data-modo="dark"] { color-scheme:dark; }
html[data-modo="dark"] .stApp { background:#0b0e1a; color:#eef0f6; }
html[data-modo="dark"] .stApp p, html[data-modo="dark"] .stApp li, html[data-modo="dark"] .stApp label,
html[data-modo="dark"] [data-testid="stMarkdownContainer"] { color:#dfe3ee; }
html[data-modo="dark"] h1, html[data-modo="dark"] h2, html[data-modo="dark"] h3 { color:#8aa6ff !important; }
html[data-modo="dark"] header[data-testid="stHeader"] svg { color:#a3a8bd; }
html[data-modo="dark"] [data-testid="stSidebar"] { background:#111627; border-right:1px solid #2a3148; }
html[data-modo="dark"] .amb-tema { background:#151a2b; color:#eef0f6; border-color:#3a4462; box-shadow:0 2px 12px rgba(0,0,0,.4); }
html[data-modo="dark"] .st-key-amb_menu { border-color:#2a3148; }
html[data-modo="dark"] .st-key-amb_menu [data-testid="stPageLink"] p { color:#a3a8bd; }
html[data-modo="dark"] .st-key-amb_menu [data-testid="stPageLink"] a:hover { background:#1c2236; }
html[data-modo="dark"] .amb-menu-activo { background:#151a2b; color:#8aa6ff; box-shadow:0 0 0 1px #2a3148; }
html[data-modo="dark"] .amb-bar { background:#1a2a6b; }
html[data-modo="dark"] .amb-top, html[data-modo="dark"] [data-testid="stForm"] { background:#151a2b; border-color:#2a3148; }
html[data-modo="dark"] .amb-login-titulo, html[data-modo="dark"] .amb-seccion, html[data-modo="dark"] .amb-num,
html[data-modo="dark"] .amb-quote b { color:#8aa6ff; }
html[data-modo="dark"] .amb-cat { color:#5cc0ee; }
html[data-modo="dark"] .amb-resumen, html[data-modo="dark"] .amb-card { background:#151a2b; border-color:#2a3148; color:#cbd2e4; }
html[data-modo="dark"] .amb-card h4 { color:#eef0f6; }
html[data-modo="dark"] .amb-why { color:#cbd2e4; }
html[data-modo="dark"] .amb-quote { background:#16304a; color:#dbeefa; }
html[data-modo="dark"] .amb-tc { background:#13283d; color:#8fd3f5; border-color:#1f4f6e; }
html[data-modo="dark"] .stButton button[kind="secondary"], html[data-modo="dark"] .stDownloadButton button[kind="secondary"] {
    background:#151a2b; color:#8aa6ff; border-color:#3a4462; }
html[data-modo="dark"] .stButton button[kind="secondary"]:hover, html[data-modo="dark"] .stDownloadButton button[kind="secondary"]:hover {
    background:#1c2236; border-color:#56618a; }
html[data-modo="dark"] .stButton button[kind="primary"], html[data-modo="dark"] [data-testid="stFormSubmitButton"] button {
    background:#2f5bea; border-color:#2f5bea; }
html[data-modo="dark"] .stButton button:disabled { background:#1c2236 !important; border-color:#1c2236 !important; color:#56618a !important; }
html[data-modo="dark"] [data-testid="stSelectbox"] div[data-baseweb="select"] > div, html[data-modo="dark"] [data-testid="stTextInput"] div[data-baseweb="input"],
html[data-modo="dark"] [data-testid="stTextArea"] div[data-baseweb="textarea"] { background:#151a2b; border-color:#3a4462; color:#eef0f6; }
html[data-modo="dark"] [data-baseweb="select"] *, html[data-modo="dark"] [data-baseweb="input"] input,
html[data-modo="dark"] [data-baseweb="textarea"] textarea { color:#eef0f6; background:transparent; }
html[data-modo="dark"] [data-testid="stSelectbox"] label p { color:#a3a8bd; }
html[data-modo="dark"] [data-testid="stSelectbox"] [role="group"] { background:#151a2b; border-color:#3a4462; }
html[data-modo="dark"] [data-testid="stSelectbox"] [role="group"] input, html[data-modo="dark"] [data-testid="stSelectbox"] svg { color:#eef0f6; }
html[data-modo="dark"] [role="listbox"] { background:#151a2b; border-color:#2a3148; }
html[data-modo="dark"] [role="option"] { color:#eef0f6; }
html[data-modo="dark"] [role="option"]:hover, html[data-modo="dark"] [role="option"][data-focused] { background:#1c2236; }
html[data-modo="dark"] [data-baseweb="popover"] ul, html[data-modo="dark"] [data-baseweb="popover"] li { background:#151a2b; color:#eef0f6; }
html[data-modo="dark"] [data-baseweb="popover"] li:hover { background:#1c2236; }
html[data-modo="dark"] [data-testid="stFileUploaderDropzone"] { background:#151a2b; border-color:#1f4f6e; }
html[data-modo="dark"] [data-testid="stFileUploaderDropzone"] * { color:#cbd2e4; }
html[data-modo="dark"] [data-testid="stFileUploaderDropzone"] button { background:#1c2236; border-color:#3a4462; }
html[data-modo="dark"] [data-baseweb="tab-list"] { border-color:#2a3148; }
html[data-modo="dark"] [data-baseweb="tab"] p { color:#a3a8bd; }
html[data-modo="dark"] [data-baseweb="tab"][aria-selected="true"] p { color:#8aa6ff; }
html[data-modo="dark"] [data-testid="stAlert"], html[data-modo="dark"] [data-testid="stAlertContainer"] { background:#13283d !important; color:#dbeefa; }
html[data-modo="dark"] [data-testid="stAlertContentWarning"] { color:#f3d58a; }
html[data-modo="dark"] [data-testid="stAlertContentError"] { color:#ff8a8a; }
html[data-modo="dark"] [data-baseweb="base-input"], html[data-modo="dark"] [data-baseweb="base-input"] input { background:#151a2b !important; color:#eef0f6 !important; }
html[data-modo="dark"] [data-testid="stExpander"] details, html[data-modo="dark"] [data-testid="stVerticalBlockBorderWrapper"] { border-color:#2a3148; }
html[data-modo="dark"] .amb-vacio, html[data-modo="dark"] .amb-meta, html[data-modo="dark"] .amb-cat small,
html[data-modo="dark"] .amb-login-texto { color:#a3a8bd; }
html[data-modo="dark"] a { color:#5cc0ee; }
html[data-modo="dark"] .stApp .amb-inciso { color:#d3d7e4; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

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
        components.html(TEMA_JS, height=0)
        _, centro, _ = st.columns([1, 1.15, 1])
    with centro:
        st.markdown(
            f'<div class="amb-top" style="justify-content:center;margin-top:8vh">'
            f'<img src="data:image/png;base64,{logo_b64()}" alt="ámbito"></div>'
            f'<div class="amb-bar" style="justify-content:center">El valor de la información</div>',
            unsafe_allow_html=True,
        )
        if not clave:
            st.error("Falta configurar la variable de entorno APP_PASSWORD. Sin ella la herramienta queda cerrada.")
            return False
        with st.form("acceso", border=True):
            st.markdown('<div class="amb-login-titulo" style="margin-top:0">Acceso del equipo</div>'
                        '<div class="amb-login-texto">Ingresá la contraseña para usar la herramienta.</div>',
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
            st.error("Contraseña incorrecta.")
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


def guardar(base: Path) -> None:
    analisis_anteriores.clear()  # el análisis nuevo aparece enseguida en la barra lateral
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


@st.cache_data(ttl=30, show_spinner=False)
def reglas_actuales() -> str:
    """El manual (Neon): 30 s en memoria para que el panel no espere a la base en cada vuelta."""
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
        st.error(f"No se pudo analizar: {error}")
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
<style>
 body { margin:0; font-family:Inter,Roboto,system-ui,sans-serif; }
 button { width:100%; height:40px; background:#fff; color:#0088cd; border:1px solid #0088cd; border-radius:8px;
          font-size:14px; font-weight:500; cursor:pointer; font-family:inherit; white-space:nowrap; }
 button:hover { background:#0088cd; color:#fff; }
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
                s.chat.append({"rol": "assistant", "texto": f"No pude aplicar el cambio: {error}"})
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


def barra_lateral() -> None:
    with st.sidebar:
        st.markdown('<div class="amb-seccion">Análisis anteriores</div>', unsafe_allow_html=True)
        opciones = analisis_anteriores()
        if opciones:
            elegido = st.selectbox("Entrevista", list(opciones), label_visibility="collapsed")
            if st.button("Abrir análisis", use_container_width=True):
                cargar(opciones[elegido])
                st.rerun()
        else:
            st.caption("Todavía no hay análisis guardados.")
        st.markdown('<div class="amb-seccion" style="margin-top:24px">Reglas editoriales</div>',
                    unsafe_allow_html=True)
        st.caption(f"Guardadas en {origen_reglas()}. Se leen en cada análisis; se editan en la pestaña "
                   "«Ver / Editar Reglas Editoriales» o desde el chat.")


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


def panel_analisis() -> None:
    col_subir, col_boton = st.columns([3, 1], vertical_alignment="center")
    with col_subir:
        archivo = st.file_uploader("Arrastrá el audio de la entrevista (.mp3 o .wav, hasta 200 MB)",
                                   type=["mp3", "wav"], key=f"audio_{st.session_state.subida}")
    with col_boton:
        analizar = st.button("Analizar entrevista", type="primary", use_container_width=True,
                             disabled=archivo is None)
    with st.expander("Opciones avanzadas", expanded=False):
        st.radio("Motor de análisis", list(MOTORES), format_func=MOTORES.get, key="motor_ia",
                 help="En automático analiza Claude; si no responde (sin saldo, límite de uso, sobrecarga o "
                      "timeout), lo hace Gemini Flash con el mismo formato. «Forzar Gemini» sirve para probar "
                      "sin gastar Claude (vale también para el chat).")
    if analizar and archivo is not None:
        if analizar_audio(archivo):
            st.rerun()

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
        st.info("Subí un audio y tocá **Analizar entrevista**. También podés abrir un análisis anterior "
                "desde la barra lateral.")


# ---------------------------------------------------------------- página

if not acceso():
    st.stop()

iniciar_estado()


def pagina_guionado() -> None:
    """Módulo original de mejores momentos, sin cambios."""
    barra_lateral()
    encabezado()
    tab_analisis, tab_reglas = st.tabs(["Análisis", "Ver / Editar Reglas Editoriales"])
    with tab_reglas:
        panel_reglas()

    with tab_analisis:
        panel_analisis()


def pagina_contenidos() -> None:
    from contenidos import pagina as herramientas_contenidos

    herramientas_contenidos.mostrar()


def pagina_planilla() -> None:
    from planilla import pagina as planilla

    planilla.mostrar()


def pagina_comercial() -> None:
    from comercial import pagina as propuestas  # se carga recién al abrir la pestaña

    propuestas.mostrar()


PAGINAS = [
    st.Page(pagina_guionado, title="Analista online", url_path="guionado", default=True),
    st.Page(pagina_contenidos, title="Contenidos", url_path="contenidos"),
    st.Page(pagina_planilla, title="Planilla", url_path="planilla"),
    st.Page(pagina_comercial, title="Comercial (Propuestas)", url_path="comercial"),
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


cabecera()
actual.run()
