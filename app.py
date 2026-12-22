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
import logging
import os
import re
import time
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

import momentos_entrevista as me
import iconos  # diccionario de íconos SVG (uno solo para toda la plataforma)
import mr_ambito as mr  # liviano: lo pesado se carga recién cuando alguien le escribe
import sesion
import ui_comun  # liviano: solo Streamlit (la IA y la memoria se cargan al analizar)
from services import ai_client  # liviano: el SDK y requests se cargan recién al pedir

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
history.pushState=function(){const r=_ps.apply(this,arguments);window.ambNavT=Date.now();fade();return r;};
addEventListener('popstate',()=>{window.ambNavT=Date.now();fade()});
window.ambTemaAplicar=aplicar;aplicar();
// Julito: abrir y cerrar sin viaje al servidor (data-mr="1" en <html>; el panel y el lanzador siempre están en la página).
// El clic se atiende en captura y no le llega a Streamlit, así no hay rerun. Queda guardado para volver a abrirlo al navegar o recargar.
const KM='ambito-mr',R=document.documentElement;
const mr=(abrir)=>{if(abrir)R.dataset.mr='1';else delete R.dataset.mr;try{sessionStorage.setItem(KM,abrir?'1':'0')}catch(e){}
 if(abrir)setTimeout(()=>{const i=document.querySelector('.st-key-mr_panel [data-testid="stTextInput"] input');if(i)i.focus()},60);};
try{if(sessionStorage.getItem(KM)==='1')R.dataset.mr='1'}catch(e){}
document.addEventListener('click',e=>{const t=e.target;if(!t||!t.closest)return;
 if(t.closest('.st-key-mr_lanzador button')||t.closest('.amb-nav-julito')){e.stopPropagation();e.preventDefault();mr(true);}
 else if(t.closest('.st-key-mr_cerrar button')){e.stopPropagation();e.preventDefault();mr(false);}},true);
// Globito de Julito: a los 10 s aparece al lado del botón una frase según la sección, queda 10 s y vuelve cada 90 s
// mientras el chat esté cerrado. Tocarlo abre el chat; la ✕ lo silencia por esta sesión del navegador.
if(!window.ambGlobo){window.ambGlobo=1;
 const KG='ambito-globo-off',GEN=['Eu, estoy acá para que me preguntes o me pidas lo que necesites.','¿Querés que cargue algo por vos o revisemos números?'];
 const FR={agenda:['¿Querés que te agende un evento o busque qué hay esta semana?'],contenidos:['Pedime que cree una pieza, cambie estados o revise qué queda pendiente.'],
  planilla:['Pedime que cree una pieza, cambie estados o revise qué queda pendiente.'],cerebro:['Pegame un título, copy o link acá y te digo cómo rinde.']};
 let g=null,vez=0,oculto=0;
 const apagado=()=>{try{return sessionStorage.getItem(KG)==='1'}catch(e){return false}};
 const seccion=()=>(location.pathname.split('/').filter(Boolean).pop()||'');
 const ocultar=()=>{if(!g)return;g.classList.remove('amb-globo-on');clearTimeout(oculto)};
 const armarG=()=>{if(g)return g;g=document.createElement('div');g.id='amb-globo';g.className='amb-globo';g.setAttribute('role','status');
  g.innerHTML='<button type="button" class="amb-globo-tx"></button><button type="button" class="amb-globo-x" aria-label="No mostrar más en esta sesión">✕</button>';
  g.addEventListener('click',e=>{if(e.target.closest('.amb-globo-x')){try{sessionStorage.setItem(KG,'1')}catch(x){}ocultar();return}ocultar();mr(true)});
  document.body.appendChild(g);return g};
 const mostrarG=()=>{const lz=document.querySelector('.st-key-mr_lanzador button');
  if(apagado()||R.dataset.mr==='1'||!lz||!lz.offsetParent)return;
  const lista=(FR[seccion()]||[]).concat(GEN),frase=lista[vez%lista.length];vez++;
  const el=armarG(),r=lz.getBoundingClientRect();el.querySelector('.amb-globo-tx').textContent=frase;
  el.style.right=(innerWidth-r.left+12)+'px';el.style.bottom=(innerHeight-r.bottom+4)+'px';
  el.classList.remove('amb-globo-on');void el.offsetWidth;el.classList.add('amb-globo-on');
  clearTimeout(oculto);oculto=setTimeout(ocultar,10000)};
 // cuenta desde que aparece el botón de Julito (en la pantalla de ingreso no está): 10 s y después cada 90 s
 let visto=0,ultimo=0;
 setInterval(()=>{const lz=document.querySelector('.st-key-mr_lanzador button'),ahora=Date.now();
  if(!lz||!lz.offsetParent){visto=0;return}if(!visto)visto=ahora;
  const pri=window.ambGloboPrueba||10000;
  if(!ultimo&&ahora-visto>=pri||ultimo&&ahora-ultimo>=(window.ambGloboCada||90000)){ultimo=ahora;mostrarG()}},1000);
 new MutationObserver(()=>{if(R.dataset.mr==='1')ocultar()}).observe(R,{attributes:true,attributeFilter:['data-mr']});
}
// Aviso de demora o reconexión: si Streamlit sigue procesando más de 14 s aparece un cartel que pide NO recargar (eso
// cortaba el proceso); solo si se corta la conexión más de 8 s ofrece «Actualizar página». Se va solo apenas termina. No aparece si hay una barra de progreso
// a la vista (esa espera ya se explica sola). Se instala una sola vez por pestaña.
if(!window.ambLento){window.ambLento=1;
 const LIM=14000;  // window.ambLentoPrueba (ms) acorta la espera para probarlo
 let desde=0,desc=0,cerrado=0,cartel=null;
 const armar=()=>{if(cartel)return cartel;cartel=document.createElement('div');cartel.id='amb-lento';cartel.setAttribute('role','status');cartel.setAttribute('aria-live','polite');
  cartel.innerHTML='<svg class="amb-ico" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg><span class="amb-lento-tx"></span><button type="button" class="amb-lento-bt"><svg class="amb-ico" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19.5 7v4.5H15"/><path d="M19 11.5A7.5 7.5 0 1 0 17.8 16"/></svg> Actualizar página</button><button type="button" class="amb-lento-x" aria-label="Cerrar aviso">✕</button>';
  cartel.addEventListener('click',e=>{if(e.target.closest('.amb-lento-x')){cerrado=Date.now();cartel.hidden=true;return}
   if(cartel.dataset.modo==='caido'&&e.target.closest('.amb-lento-bt'))location.reload()});
  document.body.appendChild(cartel);return cartel};
 setInterval(()=>{const ahora=Date.now(),app=document.querySelector('[data-testid="stApp"]'),est=app?app.getAttribute('data-test-script-state')||'':'',
   con=app?app.getAttribute('data-test-connection-state')||'':'',corre=est==='running'||est==='rerunRequested',caido=!!con&&con!=='CONNECTED',
   barra=!!document.querySelector('[data-testid="stMain"] [data-testid="stProgress"]');
  desde=corre?(desde||ahora):0;desc=caido?(desc||ahora):0;
  const lim=window.ambLentoPrueba||LIM,cortado=!!desc&&ahora-desc>8000,lento=!!desde&&ahora-desde>lim&&!barra&&!caido,
   mostrar=(cortado||lento)&&ahora-cerrado>60000;
  if(mostrar){const c=armar(),modo=cortado?'caido':'lento';if(c.dataset.modo!==modo){c.dataset.modo=modo;
    c.querySelector('.amb-lento-tx').textContent=cortado?'Se perdió la conexión con el servidor. Si no vuelve sola en unos segundos, actualizá la página.'
     :'Sigue trabajando: algunas tareas de IA tardan hasta un minuto. No recargues la página, que se corta el proceso.'}
   c.hidden=false}else if(cartel){cartel.hidden=true}},1000);
}
// Carga global («salvador de ansiosos»): a los 250 ms de que la app empieza a procesar aparece, en un único velo fijo
// a pantalla completa (desenfoque transparente, sin caja), el diario ámbito con una hoja que pasa sola y, debajo,
// en una sola línea: ruedita, porcentaje 1 % → 98 % (avance suave), estado y barra fina; cierra en 100 % y se va.
// Una tarea de IA la marca la página con <span class="amb-carga-ia" data-btn="Texto del botón" data-msgs="Etapa 1|…">:
// si lo que se tocó fue ese botón, avanza más lento y nombra cada etapa. Si ya hay una barra propia a la vista
// (Comercial, Audio, Cerebro), no se duplica. Más de 14 s: además aparece el aviso de «Actualizar página».
if(!window.ambCarga){window.ambCarga=1;
 let t0=0,pct=0,el=null,fin=0,visto=0,clic='',clicT=0;
 document.addEventListener('click',e=>{const b=e.target.closest&&e.target.closest('button');if(b){clic=b.innerText.trim();clicT=Date.now()}},true);
 const CALMA=['Cargando…','Ordenando los datos…','Acomodando la vista…','Ya casi…'];
 // diario ámbito abierto: la hoja derecha se levanta y pasa sola de derecha a izquierda (animación en estilos_ambito.css)
 const DIARIO='<div class="ambito-loader-wrap"><svg width="110" height="84" viewBox="0 0 110 84" fill="none" xmlns="http://www.w3.org/2000/svg" class="amb-c-dib ambito-newspaper-svg" aria-hidden="true"><g class="paper-body"><rect x="14" y="12" width="82" height="60" rx="4" fill="#F8F5EE" stroke="#0F172A" stroke-width="1.75"/><line x1="55" y1="12" x2="55" y2="72" stroke="#CBD5E1" stroke-width="1.25"/><text x="20" y="25" fill="#004B93" font-family="Georgia, serif" font-weight="700" font-size="10.5">ámbito</text><line x1="20" y1="29" x2="50" y2="29" stroke="#004B93" stroke-width="1.4"/><rect x="20" y="34" width="30" height="14" rx="1.5" fill="#BAE6FD"/><line x1="20" y1="53" x2="50" y2="53" stroke="#334155" stroke-width="1.5" stroke-linecap="round"/><line x1="20" y1="58" x2="46" y2="58" stroke="#64748B" stroke-width="1.5" stroke-linecap="round"/><line x1="20" y1="63" x2="42" y2="63" stroke="#64748B" stroke-width="1.5" stroke-linecap="round"/><line x1="60" y1="22" x2="89" y2="22" stroke="#0F172A" stroke-width="1.6" stroke-linecap="round"/><line x1="60" y1="28" x2="84" y2="28" stroke="#64748B" stroke-width="1.4" stroke-linecap="round"/><rect x="60" y="34" width="29" height="15" rx="1.5" fill="#E0F2FE"/><line x1="60" y1="55" x2="89" y2="55" stroke="#334155" stroke-width="1.5" stroke-linecap="round"/><line x1="60" y1="61" x2="81" y2="61" stroke="#64748B" stroke-width="1.5" stroke-linecap="round"/><g class="turning-sheet"><path d="M55 12 H92 C94.2 12 96 13.8 96 16 V68 C96 70.2 94.2 72 92 72 H55 V12 Z" fill="#FDFBF7" stroke="#0F172A" stroke-width="1.6"/><path d="M87 12 L96 21 H89 C87.9 21 87 20.1 87 19 V12 Z" fill="#E2E8F0" stroke="#0F172A" stroke-width="1.2" stroke-linejoin="round"/><line x1="61" y1="24" x2="82" y2="24" stroke="#004B93" stroke-width="1.5" stroke-linecap="round"/><line x1="61" y1="31" x2="89" y2="31" stroke="#334155" stroke-width="1.5" stroke-linecap="round"/><line x1="61" y1="37" x2="86" y2="37" stroke="#64748B" stroke-width="1.4" stroke-linecap="round"/><line x1="61" y1="43" x2="89" y2="43" stroke="#64748B" stroke-width="1.4" stroke-linecap="round"/><rect x="61" y="49" width="28" height="14" rx="1.5" fill="#BAE6FD"/></g></g></svg></div>';
 const armarC=()=>{if(el)return el;el=document.createElement('div');el.id='amb-carga';el.setAttribute('role','progressbar');
  el.setAttribute('aria-valuemin','0');el.setAttribute('aria-valuemax','100');
  el.innerHTML='<div class="amb-c-centro">'+DIARIO+'<div class="amb-c-fila"><span class="amb-c-rueda" aria-hidden="true"></span><span class="amb-c-cuerpo"><span class="amb-c-tx"><b class="amb-c-pct">1%</b> <span class="amb-c-msg">Cargando…</span></span><span class="amb-c-barra"><i></i></span></span></div></div>';
  document.body.appendChild(el);return el};
 const pintar=(p,msg)=>{const e=armarC();e.querySelector('.amb-c-pct').textContent=p+'%';e.querySelector('.amb-c-msg').textContent=msg;
  e.querySelector('.amb-c-barra i').style.width=p+'%';e.setAttribute('aria-valuenow',String(p));e.setAttribute('aria-valuetext',p+'% · '+msg)};
 setInterval(()=>{const app=document.querySelector('[data-testid="stApp"]');if(!app)return;
  const est=app.getAttribute('data-test-script-state')||'',corre=est==='running'||est==='rerunRequested',ahora=Date.now();
  const barraPropia=!!document.querySelector('[data-testid="stMain"] [data-testid="stProgress"]');
  if(corre){if(!t0){t0=ahora;pct=0;fin=0}const t=(ahora-t0)/1000;
   const ia=[...document.querySelectorAll('[data-testid="stMain"] .amb-carga-ia')].find(x=>clic&&t0-clicT<3000&&(x.dataset.btn||'').split('|').some(b=>b&&clic.includes(b)));
   if(t<0.25||barraPropia){if(el)el.classList.remove('ver');return}
   const tau=ia?18:3.5;
   pct=Math.max(pct,Math.min(98,1+Math.round(97*(1-Math.exp(-t/tau)))));
   let msg;if(ia){const m=(ia.dataset.msgs||'').split('|').filter(Boolean);msg=m.length?m[Math.min(m.length-1,Math.floor(pct/(99/m.length)))]:'Trabajando…'}
   else{const sp=document.querySelector('[data-testid="stMain"] [data-testid="stSpinner"]');msg=sp&&sp.innerText.trim()?sp.innerText.trim().slice(0,70):(ahora-(window.ambNavT||0)<4000&&t0-(window.ambNavT||0)<1500?'Pasando a la sección…':CALMA[Math.min(3,Math.floor(pct/25))])}
   pintar(pct,msg);const e=armarC();e.classList.add('ver');visto=1}
  else{if(t0&&visto&&el){pintar(100,'Listo');fin=ahora}t0=0;visto=0;
   if(el&&fin&&ahora-fin>450){el.classList.remove('ver');fin=0}}},100);
}
// pantalla de carga propia de Ámbito (Service Worker; solo existe cuando corre servidor.py)
if(location.search.includes('despierto=')){const u=new URL(location.href);u.searchParams.delete('despierto');history.replaceState(history.state,'',u);}
if('serviceWorker' in navigator){navigator.serviceWorker.register('/sw.js',{scope:'/'}).catch(()=>{});}
})();`;
D.head.appendChild(s);
})();
</script>"""


def _entrar(marco, usuario: dict) -> None:
    st.session_state.usuario = usuario
    st.session_state.autenticado = True
    st.session_state.sesion_nueva = sesion.crear(usuario["email"])  # la cabecera la guarda como cookie
    marco.empty()
    st.rerun()


def acceso() -> bool:
    """Iniciar sesión o solicitar acceso. Cada persona entra con su email; el admin aprueba los pedidos."""
    from services import auth_manager as am

    try:
        am.asegurar_admins()
    except Exception as error:  # sin base un momento: se reintenta en la próxima vuelta
        print(f"usuarios: no se pudieron preparar los admins ({type(error).__name__})")
    actual = st.session_state.get("usuario")
    if actual:  # se revalida (con caché corta): un admin pudo suspender la cuenta o cambiar permisos
        u = am.usuario_activo(actual["email"])
        if u:
            st.session_state.usuario = {k: v for k, v in u.items() if k not in ("hash", "semilla")}
            return True
        st.session_state.pop("usuario", None)
        st.session_state.pop("autenticado", None)
    email = sesion.usuario(st.context.cookies.get(sesion.COOKIE))  # entró en las últimas 24 h desde este navegador
    u = am.usuario_activo(email) if email else None
    if u:
        st.session_state.usuario = {k: v for k, v in u.items() if k not in ("hash", "semilla")}
        st.session_state.autenticado = True
        return True
    # todo el acceso va en un solo lugar: al entrar se vacía antes de volver a correr la app,
    # así la tarjeta no queda visible mientras se dibuja el panel (Streamlit deja lo anterior en pantalla)
    marco = st.empty()
    with marco.container():
        with st.container(key="amb_scripts"):  # scripts sin alto: fuera del flujo, no dejan hueco
            components.html(TEMA_JS, height=0)
        _, centro, _ = st.columns([1, 1.15, 1])
    with centro:
        st.markdown(
            f'<div class="amb-acceso-logo"><img src="data:image/png;base64,{logo_b64()}" alt="ámbito"></div>'
            '<div class="amb-lema">El valor de la información</div>',
            unsafe_allow_html=True,
        )
        if not (os.getenv("SESSION_SECRET") or os.getenv("APP_PASSWORD")):
            st.error("La herramienta está cerrada: falta configurar SESSION_SECRET (o APP_PASSWORD) en el servidor.")
            return False
        equipo = am.modo_equipo()
        ingreso, pedido = st.tabs(["Iniciar sesión", "Solicitar acceso"])
        with ingreso:
            with st.form("acceso", border=True):
                st.markdown('<div class="amb-login-titulo">Iniciar sesión</div>'
                            '<div class="amb-login-texto">Entrá con tu email y tu contraseña. La sesión queda abierta '
                            '24 horas en este navegador.</div>', unsafe_allow_html=True)
                mail = st.text_input("Email", placeholder="nombre@ambito.com", autocomplete="email")
                clave = st.text_input("Contraseña", type="password", autocomplete="current-password")
                entrar = st.form_submit_button("Entrar", type="primary", use_container_width=True)
            if equipo:
                st.caption("Todavía no hay administradores configurados: también se puede entrar dejando el email "
                           "vacío y escribiendo la contraseña del equipo.")
                st.caption(f"Diagnóstico: {am.diagnostico()}")
            if entrar:
                if equipo and not mail.strip() and hmac.compare_digest(clave.encode("utf-8"),
                                                                        os.getenv("APP_PASSWORD", "").encode("utf-8")):
                    _entrar(marco, am.cuenta_equipo())
                try:
                    _entrar(marco, am.ingresar(mail, clave))
                except am.ErrorAcceso as error:
                    st.error(str(error))
                except Exception as error:
                    print(f"usuarios: ingreso falló ({type(error).__name__}: {error})")
                    st.error("No se pudo verificar el acceso ahora. Probá de nuevo en un momento.")
        with pedido:
            with st.form("registro", border=True, clear_on_submit=False):
                st.markdown('<div class="amb-login-titulo">Solicitar acceso</div>'
                            '<div class="amb-login-texto">Completá tus datos. El administrador aprueba el pedido y '
                            'te habilita las secciones que uses.</div>', unsafe_allow_html=True)
                nombre = st.text_input("Nombre y apellido")
                mail_n = st.text_input("Email", key="reg_mail", placeholder="nombre@ambito.com", autocomplete="email")
                area = st.selectbox("Área", am.AREAS_REGISTRO, index=None, placeholder="Elegí tu área")
                clave_n = st.text_input("Contraseña (mínimo 8 caracteres)", type="password", key="reg_clave",
                                        autocomplete="new-password")
                pedir = st.form_submit_button("Solicitar acceso", type="primary", use_container_width=True)
            if pedir:
                try:
                    am.registrar(nombre, mail_n, area or "", clave_n)
                    st.success("Listo: tu pedido quedó registrado. Cuando el administrador lo apruebe vas a poder "
                               "entrar con tu email y contraseña.")
                except am.ErrorAcceso as error:
                    st.error(str(error))
                except Exception as error:
                    print(f"usuarios: registro falló ({type(error).__name__}: {error})")
                    st.error("No se pudo registrar el pedido ahora. Probá de nuevo en un momento.")
    return False


# ---------------------------------------------------------------- estado y archivos

def iniciar_estado() -> None:
    for clave, valor in {"resultado": None, "bloques": None, "transcripcion": "",
                         "nombre": "", "base": None, "chat": [], "subida": 0, "rev": 0,
                         "enfoque": "", "audio_chat_history": {}, "bajada_activa": {}}.items():
        st.session_state.setdefault(clave, valor)


def explicar_error(error: Exception) -> str:
    """El error en palabras del equipo: qué pasó y qué hacer (el detalle técnico va aparte)."""
    t = str(error).lower()
    if isinstance(error, ai_client.MotorNoDisponible):
        return str(error)
    if "ningún servicio" in t:  # Deepgram y Whisper fallaron: el mensaje ya trae el diagnóstico del archivo
        return (str(error).replace("No se pudo transcribir con ningún servicio", "No se pudo transcribir el audio")
                + ". Revisá que se escuche bien y probá de nuevo en unos minutos.")
    if "deepgram" in t or "listen" in t:
        return "Deepgram no pudo transcribir el audio. Revisá que el archivo se escuche bien y probá de nuevo."
    if "timeout" in t or "timed out" in t:
        return "El análisis tardó demasiado. Probá de nuevo; si se repite, usá un audio más corto."
    return ai_client.MENSAJE_FALLA


def mostrar_error(titulo: str, error: Exception) -> None:
    logging.error("%s %s", titulo, error, exc_info=error)  # el detalle técnico va al registro, no a la pantalla
    st.warning(f"**{titulo}** {explicar_error(error)}")


def guardar(base: Path) -> None:
    """Persiste el análisis actual (JSON con el chat, Markdown y Word)."""
    s = st.session_state
    datos = {"audio": s.nombre, "chat": s.chat, "enfoque": s.enfoque,
             "acotaciones": s.audio_chat_history.get(base.name, []),
             "bajada_activa": s.bajada_activa.get(base.name) or {}, **s.resultado}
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
    s.enfoque = datos.get("enfoque", "")
    s.audio_chat_history[base.name] = datos.get("acotaciones", [])
    if datos.get("bajada_activa"):
        s.bajada_activa[base.name] = datos["bajada_activa"]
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
    limpio = me.nombre_limpio(archivo.name)  # «nota.mp3.mpeg» → «nota»
    tipo = me.detect_audio_mime(datos[:16], getattr(archivo, "type", "") or "", archivo.name)  # formato real
    tallo = re.sub(r"[^\w\-]+", "_", limpio).strip("_") or "audio"
    base = me.SALIDAS / f"{tallo}_{huella}"
    audio = SUBIDAS / f"{tallo}_{huella}{me.EXT_POR_MIME.get(tipo, '.mp3')}"
    logging.info("Analista Audio: %s → %s (%s)", archivo.name, f"{limpio}{me.EXT_POR_MIME.get(tipo, '')}", tipo)

    barra = st.progress(0, text="Preparando el audio…")
    try:
        SUBIDAS.mkdir(exist_ok=True)
        me.SALIDAS.mkdir(exist_ok=True)
        limpiar_subidas()

        json_dg = base.with_name(base.name + "_deepgram.json")
        audio.write_bytes(datos)  # para Deepgram y para recortar los fragmentos; se borra al final (finally)
        if json_dg.exists():
            barra.progress(40, text="Este audio ya estaba transcripto: reutilizo la transcripción de Deepgram.")
            dg = json.loads(json_dg.read_text(encoding="utf-8"))
        else:
            barra.progress(10, text="Paso 1 de 2 · Transcribiendo con Deepgram (nova-3, con hablantes)…")
            dg = me.transcribir_con_respaldo(audio, tipo, lambda txt: barra.progress(15, text=txt))
            if dg.get("sin_hablantes"):
                ai_client.anotar_respaldo(2, "Groq Whisper (sin separar hablantes)")
            json_dg.write_text(json.dumps(dg, ensure_ascii=False, indent=1), encoding="utf-8")

        bloques = me.intervenciones(dg)
        texto = me.transcripcion_como_texto(bloques)
        base.with_name(base.name + "_transcripcion.txt").write_text(texto, encoding="utf-8")

        enfoque = " ".join(str(st.session_state.get("enfoque_input", "")).split())
        memoria = ui_comun.memoria_para("audio")
        # mismo audio + mismas reglas + mismo enfoque = mismo pedido: se reutiliza el análisis sin volver a Gemini
        huella_an = hashlib.sha1(f"{me.sistema(memoria)}\n{texto}\n{enfoque}".encode("utf-8")).hexdigest()[:12]
        cache_an = base.with_name(f"{base.name}_analisis_{huella_an}.json")
        if cache_an.exists():
            barra.progress(80, text="Este audio ya estaba analizado con las mismas reglas y el mismo enfoque: lo reutilizo.")
            resultado = json.loads(cache_an.read_text(encoding="utf-8"))
        else:
            barra.progress(55, text=f"Paso 2 de 2 · Analizando la entrevista con Gemini ({len(bloques)} intervenciones)…")
            resultado = me.analizar(bloques, memoria,
                                    lambda: barra.progress(55, text=ai_client.ESPERA_MOTOR), enfoque=enfoque)
            cache_an.write_text(json.dumps(resultado, ensure_ascii=False), encoding="utf-8")
        me.revisar(resultado["cortes"], bloques, ui_comun.reglas_cache("audio"))
        barra.progress(90, text="Recortando cada fragmento para escucharlo…")
        try:
            me.recortar_fragmentos(audio, base, resultado["cortes"])
        except Exception:  # sin recortes la tarjeta no muestra reproductor; el análisis sigue
            logging.exception("Analista Audio: no se pudieron recortar los fragmentos")

        s = st.session_state
        s.update(resultado=resultado, bloques=bloques, transcripcion=texto,
                 nombre=f"{limpio}{me.EXT_POR_MIME.get(tipo, '')}", base=base, chat=[], rev=s.rev + 1,
                 enfoque=enfoque)
        s.audio_chat_history[base.name] = []  # análisis nuevo: la charla de acotaciones arranca de cero
        s.bajada_activa.pop(base.name, None)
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
    nombre = st.session_state.nombre if st.session_state.nombre else "Subí una entrevista para empezar"
    st.markdown(
        iconos.barra("Mejores momentos de entrevistas", nombre, "audio"),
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
    except Exception:
        logging.exception("Analista Audio: no se pudo guardar la edición")
        st.toast(ai_client.MENSAJE_FALLA)  # en un callback no hay dónde dibujar un aviso: va como toast


def guardar_como_ejemplo(numero: int) -> None:
    try:
        st.toast("Guardado como ejemplo Ámbito" if _guardar_ejemplos(numero, CAMPOS_EDITABLES)
                 else "Todavía no cambiaste nada de este corte respecto de la propuesta.")
    except Exception:
        logging.exception("Analista Audio: no se pudo guardar el ejemplo")
        st.toast(ai_client.MENSAJE_FALLA)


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
        base = st.session_state.get("base")
        fragmento = me.ruta_fragmento(base, c) if base else None
        if fragmento is not None and fragmento.exists():
            st.audio(str(fragmento), format="audio/mp4")  # solo este tramo: arranca en el inicio del corte
        elif base:
            st.caption(":material/volume_off: Sin audio de este tramo: subí de nuevo la entrevista para escucharlo acá.")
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
        with st.status("Aplicando el cambio…", expanded=False) as estado:
            try:
                r = me.refinar(pedido, s.bloques, s.resultado, s.chat[:-1], ui_comun.memoria_para("audio"),
                               lambda: estado.update(label=ai_client.ESPERA_MOTOR))
            except Exception as error:
                logging.exception("Analista Audio: no se pudo aplicar el cambio del chat")
                s.chat.append({"rol": "assistant", "texto": f"No pude aplicar el cambio. {explicar_error(error)}"})
                st.rerun()
            estado.update(label="Listo", state="complete")
    respuesta = r["respuesta"].strip()
    if r["reglas_actualizadas"].strip():
        try:
            import memoria_ia

            memoria_ia.guardar_reglas("audio", r["reglas_actualizadas"], origen=f"chat: {pedido[:200]}")
            ui_comun.reglas_cache.clear()
            respuesta += "\n\n**Regla guardada en «Reglas y criterio Ámbito».** Se va a aplicar en todos los análisis."
        except Exception:
            logging.exception("Analista Audio: no se pudo guardar la regla del chat")
            respuesta += "\n\n**No pude guardar la regla.** Probá de nuevo o editala a mano."
    s.resultado = {"resumen": r["resumen"], "cortes": r["cortes"]}
    s.rev += 1  # los cortes cambiaron: las tarjetas editables se dibujan de cero
    me.revisar(s.resultado["cortes"], s.bloques, ui_comun.reglas_cache("audio"))
    s.chat.append({"rol": "assistant", "texto": respuesta})
    guardar(s.base)
    st.rerun()


# ---------------------------------------------------------------- mini chat de acotaciones

def _id_audio() -> str:
    """Identificador del audio actual (nombre + huella del archivo): la charla queda ligada a ese audio."""
    base = st.session_state.base
    return base.name if base else (st.session_state.nombre or "audio")


def _pedir_acotacion(texto: str) -> None:
    st.session_state.acotar_pendiente = texto


def _accion_rapida(clave: str) -> None:
    s = st.session_state
    if clave == "buscar":
        s.acotar_buscar = True  # pide el tema en una línea antes de mandar
        return
    _pedir_acotacion(me.ACCIONES_RAPIDAS[clave])


def _buscar_tema() -> None:
    s = st.session_state
    tema = " ".join(str(s.get("acotar_tema", "")).split())
    if tema:
        _pedir_acotacion(me.ACCIONES_RAPIDAS["buscar"].format(tema=tema))
        s.acotar_buscar = False
        s.acotar_tema = ""


def _fijar_bajada(id_audio: str, titular: str, bajada: str) -> None:
    s = st.session_state
    s.bajada_activa[id_audio] = {"tit": titular, "baj": bajada}
    try:
        guardar(s.base)
    except Exception:
        logging.exception("Analista Audio: no se pudo guardar la bajada activa")
    st.toast("Bajada fijada: va a viajar a Contenidos.")


def _limpiar_acotaciones(id_audio: str) -> None:
    s = st.session_state
    s.audio_chat_history[id_audio] = []
    s.acotar_buscar = False
    try:
        guardar(s.base)
    except Exception:
        logging.exception("Analista Audio: no se pudo guardar al limpiar el chat")


def _bajada_activa(id_audio: str) -> dict:
    """Lo que viaja a Contenidos: la última bajada fijada con «Usar esta bajada» o, si no hay, el resumen del análisis."""
    s = st.session_state
    fijada = s.bajada_activa.get(id_audio)
    if fijada:
        return {"tit": fijada.get("tit", ""), "baj": fijada.get("baj", ""), "fijada": True}
    return {"tit": "", "baj": (s.resultado or {}).get("resumen", ""), "fijada": False}


def _pedir_armado_audio(k_plantilla: str, k_tema: str, k_pieza: str) -> None:
    s = st.session_state
    from analista_editorial import armado

    plantilla = s.get(k_plantilla) or armado.PLANTILLAS[0]
    s.audio_armar = {"plantilla": plantilla,
                     "tema": s.get(k_pieza) if plantilla == "Jueves de CEOs" else s.get(k_tema)}


def _ejecutar_armado_audio(pedido: dict, id_audio: str) -> None:
    """Crea (o actualiza) la pieza en la Planilla como «En edición», deja la precarga para Contenidos con la bajada
    activa y cambia de pestaña. Si algo falla no navega."""
    import uuid

    from analista_editorial import armado, ia as ia_editorial

    s = st.session_state
    plantilla, tema = pedido["plantilla"], pedido["tema"]
    if not tema:
        return
    activa = _bajada_activa(id_audio)
    clave = armado.CLAVE_PLANTILLA[plantilla]
    titulo = armado.sin_comillas(re.sub(r"[()\[\]]", "", activa["tit"])) or (s.nombre or "Audio")
    notas_pieza = f"Desde Analista de Audio · {s.nombre}\n{activa['baj']}".strip()
    serie = tema if clave == "redes" else "Jueves de CEOs"
    clave_handoff = f"audio_handoff_{id_audio}"
    try:
        previo = s.get(clave_handoff)
        if previo:  # ya se había creado desde este audio: se actualiza, no se duplica
            id_pieza = previo
            ia_editorial.actualizar_en_planilla(id_pieza, titulo, notas_pieza, serie)
        else:
            id_pieza = ia_editorial.enviar_a_planilla("PLACA", titulo, notas_pieza, estado=1, serie=serie)
        s[clave_handoff] = id_pieza
    except Exception:
        logging.exception("Analista Audio: no se pudo crear la pieza en la Planilla")
        st.warning(ai_client.MENSAJE_FALLA)
        return
    prefill = {"nonce": uuid.uuid4().hex, "plantilla": clave, "tema": tema, "formato": "PLACA",
               "planilla_id": id_pieza, "url": ""}
    if clave == "redes":
        prefill["textos"] = {"cin2": "", "tit": activa["tit"], "baj": activa["baj"]}
    else:
        cita = armado.sin_comillas(re.sub(r"[()\[\]]", "", activa["tit"]))
        prefill["pieza"] = armado.PIEZAS_JUEVES[tema]
        prefill["textos"] = {"cita": cita, "texto": activa["baj"], "nombre": "", "cargo": "", "empresa": "",
                             "doc": f"PLACA 1\n“{cita}”\n{activa['baj']}".strip()}
    s["contenido_prefill"] = prefill
    s["contenidos_herramienta"] = armado.HERRAMIENTA[clave]
    st.toast(f"Pieza {id_pieza} en curso en la Planilla · Abriendo Contenidos…")
    destino = (s.get("amb_paginas") or {}).get("contenidos")
    if destino is None:
        st.info(f"La pieza {id_pieza} quedó en la Planilla. Abrí Contenidos para armarla.")
        return
    st.switch_page(destino)


def _popover_armar(id_audio: str) -> None:
    from analista_editorial import armado

    s = st.session_state
    with st.popover("Armar en Contenidos", icon=":material/palette:", width="stretch"):
        k_plantilla, k_tema, k_pieza = (f"au_arm_plantilla_{id_audio}", f"au_arm_tema_{id_audio}",
                                        f"au_arm_pieza_{id_audio}")
        st.markdown("**Paso 1 · Plantilla**")
        plantilla = st.segmented_control("Plantilla", armado.PLANTILLAS, key=k_plantilla,
                                         default=armado.PLANTILLAS[0],
                                         label_visibility="collapsed") or armado.PLANTILLAS[0]
        if plantilla == "General redes":
            st.markdown("**Paso 2 · Temática**")
            tema = st.selectbox("Temática", list(armado.TEMAS_REDES), index=None, placeholder="Elegí la temática",
                                key=k_tema, label_visibility="collapsed")
        else:
            st.markdown("**Paso 2 · Pieza**")
            piezas = list(armado.PIEZAS_JUEVES)
            tema = st.selectbox("Pieza", piezas, index=piezas.index("Placa con cita"), key=k_pieza,
                                label_visibility="collapsed")
        st.button("Abrir pieza lista →", type="primary", width="stretch", disabled=not tema,
                  key=f"au_arm_ir_{id_audio}", on_click=_pedir_armado_audio, args=(k_plantilla, k_tema, k_pieza))
        st.caption("Se crea la pieza en la Planilla y se abre en Contenidos con la bajada activa.")


@st.fragment
def panel_acotaciones() -> None:
    """Mini chat de acotaciones y consulta editorial sobre la transcripción ya hecha. Es un fragmento: mandar un
    mensaje o limpiar la charla no recarga la página, el reproductor, la transcripción ni el análisis."""
    s = st.session_state
    id_audio = _id_audio()
    historial = s.audio_chat_history.setdefault(id_audio, [])
    pedido_armado = s.pop("audio_armar", None)

    with st.container(border=True, key="amb_acotar"):
        st.markdown('<div class="amb-seccion">'+iconos.svg("chat", 20)+' Acotar o consultar sobre este audio</div>', unsafe_allow_html=True)
        st.caption("Responde solo con lo que dice el audio, con minuto y textual. No cambia los cortes.")
        with st.container(horizontal=True, gap="small"):
            st.button("Extraer textuales clave", icon=":material/format_quote:", key="acotar_textuales", on_click=_accion_rapida,
                      args=("textuales",))
            st.button("Resumir en 3 claves para redes", icon=":material/content_cut:", key="acotar_claves", on_click=_accion_rapida,
                      args=("claves",))
            st.button("Buscar menciones a un tema", icon=":material/search:", key="acotar_buscar_btn", on_click=_accion_rapida,
                      args=("buscar",))
        if s.get("acotar_buscar"):
            c_tema, c_ir = st.columns([3, 1], vertical_alignment="bottom")
            c_tema.text_input("Tema a buscar", key="acotar_tema", placeholder="Ej.: tarifas, inflación, YPF",
                              on_change=_buscar_tema)
            c_ir.button("Buscar", key="acotar_tema_ir", on_click=_buscar_tema, use_container_width=True)

        caja = st.container(height=300, border=True)
        if not historial:
            caja.caption("Probá una acción rápida o escribí abajo: aclarar contexto, pedir otro enfoque o "
                         "consultar un tramo.")
        for i, m in enumerate(historial):
            with caja.chat_message(m["rol"], avatar=icono() if m["rol"] == "assistant" else None):
                st.markdown(m["texto"])
                if m["rol"] == "assistant" and (m.get("titular") or m.get("bajada")):
                    st.markdown(f"**Propuesta** · {html.escape(m.get('titular', ''))}  \n"
                                f"<span style='color:var(--amb-gris,#5b6472)'>{html.escape(m.get('bajada', ''))}</span>",
                                unsafe_allow_html=True)
                    st.button("Usar esta bajada para armar en Contenidos", icon=":material/push_pin:", key=f"acotar_pin_{id_audio}_{i}",
                              type="tertiary", on_click=_fijar_bajada,
                              args=(id_audio, m.get("titular", ""), m.get("bajada", "")))

        pendiente = s.pop("acotar_pendiente", None)
        escrito = st.chat_input("Aclarar contexto, pedir otro enfoque o consultar un tramo del audio...",
                                key="acotar_input")
        pedido = pendiente or escrito
        if pedido:
            historial.append({"rol": "user", "texto": pedido})
            caja.chat_message("user").markdown(pedido)
            with caja.chat_message("assistant", avatar=icono()):
                with st.status("Consultando el audio…", expanded=False) as estado:
                    try:
                        r = me.acotar(pedido, s.bloques, s.resultado, historial[:-1], s.enfoque,
                                      ui_comun.memoria_para("audio"),
                                      lambda: estado.update(label=ai_client.ESPERA_MOTOR))
                        historial.append({"rol": "assistant", "texto": r["respuesta"], "titular": r["titular"],
                                          "bajada": r["bajada"]})
                    except Exception as error:
                        logging.exception("Analista Audio: falló el mini chat de acotaciones")
                        historial.append({"rol": "assistant", "texto": f"No pude responder. {explicar_error(error)}"})
            try:
                guardar(s.base)
            except Exception:
                logging.exception("Analista Audio: no se pudo guardar la charla de acotaciones")
            st.rerun(scope="fragment")

        activa = _bajada_activa(id_audio)
        origen = "fijada en el chat" if activa["fijada"] else "por ahora, el resumen del análisis"
        texto_activa = " · ".join(x for x in (activa["tit"], activa["baj"]) if x)
        st.markdown(f'<div class="amb-cat" style="margin-top:6px">Bajada activa <small>({origen})</small></div>'
                    f'<div class="amb-resumen">{html.escape(texto_activa[:400])}</div>', unsafe_allow_html=True)
        c_armar, c_limpiar = st.columns([3, 1], vertical_alignment="center")
        with c_armar:
            _popover_armar(id_audio)
        c_limpiar.button("Limpiar chat", key=f"acotar_limpiar_{id_audio}", type="tertiary",
                         disabled=not historial, on_click=_limpiar_acotaciones, args=(id_audio,),
                         use_container_width=True)
        if pedido_armado:
            _ejecutar_armado_audio(pedido_armado, id_audio)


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
            archivo = st.file_uploader(
                "Audio de la entrevista (.mp3, .wav, .m4a, .ogg, .aac o .webm, hasta 200 MB)",
                type=["mp3", "wav", "m4a", "ogg", "mpeg", "mp4", "aac", "webm"], key=f"audio_{st.session_state.subida}",
                help="También acepta audios de WhatsApp (.mpeg / .mp4) y archivos con doble extensión "
                     "(nota.mp3.mpeg): el formato real se detecta solo, no hace falta renombrarlos.")
        with col_boton:
            analizar = st.button("Analizar entrevista", type="primary", use_container_width=True,
                                 disabled=archivo is None)
        st.text_input("Contexto o enfoque específico para este audio (opcional)", key="enfoque_input",
                      max_chars=400,
                      placeholder="Ej.: es un CEO de energía; priorizá lo que dice sobre tarifas e inversiones",
                      help="Se suma como directiva puntual para este análisis. Las reglas fijas del medio siguen "
                           "valiendo.")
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
            panel_acotaciones()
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


MODOS_AUDIO = (":material/description: Desgrabación y Notas", ":material/movie_edit: Escaleta de Edición para Video (PDF Ámbito)")


def pagina_guionado() -> None:
    """Analista Audio: mejores momentos de entrevistas, o escaleta de edición para video."""
    encabezado()
    modo = st.segmented_control("Modo", MODOS_AUDIO, default=MODOS_AUDIO[0], key="audio_modo",
                                label_visibility="collapsed") or MODOS_AUDIO[0]
    if modo == MODOS_AUDIO[1]:
        import audio_escaleta

        audio_escaleta.mostrar()
        return
    panel_analisis()
    ui_comun.expander_reglas("audio")  # al pie de la vista


def pagina_editorial() -> None:
    from analista_editorial import pagina as analista_editorial  # se carga recién al abrir la pestaña

    st.markdown(iconos.barra("Analista Editorial", "Placas · carrusel · dato duro · copy", "editorial"),
                unsafe_allow_html=True)
    analista_editorial.mostrar()


def pagina_contenidos() -> None:
    from contenidos import pagina as herramientas_contenidos

    st.markdown(iconos.barra("Contenidos para redes", "Placas · carruseles · portadas", "contenidos"),
                unsafe_allow_html=True)
    herramientas_contenidos.mostrar()


def pagina_planilla() -> None:
    from planilla import pagina as planilla

    st.markdown(iconos.barra("Planillas del equipo", "Audiovisual · Redes · Redacción", "planillas"),
                unsafe_allow_html=True)
    planilla.mostrar(st.session_state.get("usuario"))


def pagina_cerebro() -> None:
    from cerebro import pagina as cerebro  # se carga recién al abrir la pestaña

    st.markdown(iconos.barra("Cerebro Editorial", "Qué funciona hoy y cómo mejorar cada pieza", "cerebro"),
                unsafe_allow_html=True)
    cerebro.mostrar(st.session_state.get("usuario"))


def pagina_pipeline() -> None:
    from cerebro import pipeline  # se carga recién al abrir la pestaña

    st.markdown(iconos.barra("Marfeel → Redes", "Nota · propuestas con puntaje · ajuste · Contenidos", "cerebro"),
                unsafe_allow_html=True)
    pipeline.mostrar(st.session_state.get("usuario"))


def pagina_agenda() -> None:
    from agenda_editorial import pagina as agenda  # se carga recién al abrir la pestaña

    st.markdown(iconos.barra("Agenda", "Lo que viene para la redacción, en cuatro calendarios", "agenda"),
                unsafe_allow_html=True)
    agenda.mostrar(st.session_state.get("usuario"))


@st.cache_resource(show_spinner=False)
def _agenda_programada() -> bool:
    """Una vez por proceso: arranca el radar de las 00:00, 07:00 y 12:00 ART (si servidor.py no lo hizo ya) y recupera el
    turno que haya quedado pendiente mientras el servidor dormía. Nunca demora la página."""
    try:
        from services import agenda_editorial

        if not agenda_editorial.iniciar_programador():
            agenda_editorial.recuperar_pendiente_en_segundo_plano()
        return True
    except Exception:
        logging.exception("agenda: no arrancó el programador")
        return False


def pagina_comercial() -> None:
    from comercial import pagina as propuestas  # se carga recién al abrir la pestaña

    propuestas.mostrar()


def pagina_recorte() -> None:
    from audiovisual import pagina as audiovisual  # se carga recién al abrir la pestaña

    audiovisual.recorte()


def pagina_proyectos() -> None:
    from audiovisual import pagina as audiovisual

    audiovisual.proyectos()


def pagina_mediakits() -> None:
    from audiovisual import pagina as audiovisual

    audiovisual.media_kits()


def pagina_cms() -> None:
    from enfoques_cms import panel as cms  # se carga recién al abrir la pestaña

    cms.pagina()


def pagina_admin() -> None:
    from services import panel_admin

    st.markdown(iconos.barra("Panel Admin", "Usuarios · permisos · solicitudes", "admin"),
                unsafe_allow_html=True)
    panel_admin.mostrar(st.session_state.usuario)


def sin_secciones() -> None:
    estado_vacio(iconos.svg("candado", 30), "Todavía no tenés secciones habilitadas",
                 "Tu cuenta está aprobada, pero el administrador todavía no te asignó secciones. Pedile que te "
                 "habilite las que necesites.")


# (función, título, ruta, sección que hace falta). El orden es el del menú: la primera habilitada es la de inicio.
SECCIONES_APP = [
    (pagina_agenda, "Agenda", "agenda", "agenda"),
    (pagina_planilla, "Planillas", "planilla", "planillas"),
    (pagina_cerebro, "Cerebro Editorial", "cerebro", "cerebro"),
    (pagina_pipeline, "Marfeel → Redes", "marfeel-a-redes", "editorial"),
    (pagina_editorial, "Analista Editorial", "analista-editorial", "editorial"),
    (pagina_contenidos, "Contenidos", "contenidos", "contenidos"),
    (pagina_comercial, "Comercial", "comercial", "presentaciones"),
    (pagina_recorte, "Recorte rápido", "recorte", "audio"),
    (pagina_guionado, "Analista Audio", "guionado", "audio"),
    (pagina_proyectos, "Proyectos", "proyectos", "audio"),
    (pagina_mediakits, "Media Kits", "media-kits", "audio"),
    (pagina_cms, "CMS", "cms", "cms"),
    (pagina_admin, "Panel Admin", "admin", "admin"),
]

# Menú en 5 pestañas. Cada una agrupa rutas que ya existían (siguen funcionando los links y Julito):
# (clave, etiqueta, ícono, rutas en orden de subpestaña, línea que explica la sección)
GRUPOS = [
    ("planificacion", "Planificación", ":material/event_note:", ["agenda", "planilla"],
     "Eventos clave del año y las planillas de trabajo de cada área."),
    ("editorial", "Editorial", ":material/article:", ["cerebro", "marfeel-a-redes", "analista-editorial"],
     "Qué notas rinden hoy y cómo convertir una nota en placas, carrusel y copy."),
    ("contenidos", "Contenidos", ":material/palette:", ["contenidos"],
     "Armá placas, carruseles y portadas con el sistema gráfico de Ámbito."),
    ("comercial", "Comercial", ":material/slideshow:", ["comercial"],
     "Presentaciones, documentos oficiales y la landing de Enfoques 2027."),
    ("audiovisual", "Audiovisual", ":material/smart_display:", ["recorte", "guionado", "proyectos", "media-kits"],
     "Recortes asistidos, análisis de entrevistas, proyectos y kits de cada sección."),
    ("cms", "CMS", ":material/newspaper:", ["cms"],
     "Cargá, publicá y ordená las notas del sitio de Enfoques, sin depender de otro sistema."),
]
GRUPO_DE = {r: g[0] for g in GRUPOS for r in g[3]}
# subpestañas: (etiqueta, ícono)
SUBMENU = {
    "agenda": ("Agenda", ":material/calendar_month:"),
    "planilla": ("Planillas", ":material/table_chart:"),
    "cerebro": ("Cerebro", ":material/neurology:"),
    "marfeel-a-redes": ("Marfeel → Redes", ":material/conversion_path:"),
    "analista-editorial": ("Analista de notas", ":material/edit_note:"),
    "recorte": ("Recorte rápido", ":material/content_cut:"),
    "guionado": ("Analista de audio", ":material/graphic_eq:"),
    "proyectos": ("Proyectos", ":material/folder_open:"),
    "media-kits": ("Media Kits", ":material/layers:"),
}
MENU = {"admin": ("Panel Admin", ":material/tune:")}  # el Panel Admin va a la derecha, con la sesión


def _paginas_permitidas() -> list:
    from services import auth_manager as am

    u = st.session_state.usuario
    lista = [(f, t, r) for f, t, r, sec in SECCIONES_APP if am.puede(u, sec)]
    if not lista:
        return [st.Page(sin_secciones, title="Sin secciones", url_path="sin-secciones", default=True)]
    return [st.Page(f, title=t, url_path=r, default=(i == 0), icon=(SUBMENU.get(r) or MENU.get(r) or ("", None))[1])
            for i, (f, t, r) in enumerate(lista)]


_agenda_programada()
PAGINAS = _paginas_permitidas()  # solo las secciones habilitadas: las demás no existen para esta sesión
RUTA_INICIO = next((r for f, t, r, sec in SECCIONES_APP if PAGINAS[0].title == t), "sin-secciones")
actual = st.navigation(PAGINAS, position="hidden")
RUTA = actual.url_path or RUTA_INICIO  # la página de inicio no tiene ruta propia en la URL
st.session_state["amb_paginas"] = {p.url_path or RUTA_INICIO: p for p in PAGINAS}  # para st.switch_page / page_link desde otras vistas

# la línea que explica cada pestaña principal, centrada debajo del menú (el Panel Admin tiene la suya)
INCISOS = {g[0]: g[4] for g in GRUPOS}
INCISOS["admin"] = "Aprobá pedidos de acceso y definí qué secciones usa cada persona."
# en Editorial cada subpestaña dice para quién es, así periodistas y redes no se mezclan
INCISOS_SUB = {
    "cerebro": "Para toda la redacción: qué notas rinden hoy y cómo mejorar cada pieza antes de publicarla.",
    "marfeel-a-redes": "Para CMs y jefe de redes: de lo más leído en Marfeel a carruseles y placas con puntaje.",
    "analista-editorial": "Para periodistas: pegá tu nota y salen placas, carrusel, dato duro y copy.",
}


def _link_menu(pagina) -> None:
    ruta = pagina.url_path or RUTA_INICIO
    etiqueta, icono = MENU.get(ruta, (pagina.title, None))
    activo = pagina.url_path == actual.url_path
    with st.container(key=f"amb_nav_{ruta.replace('-', '_')}" + ("_activo" if activo else ""), width="content"):
        st.page_link(pagina, label=etiqueta, icon=icono, width="content")


def _link_grupo(grupo, paginas: list) -> None:
    """Pestaña principal: abre la última subpestaña que la persona usó en ese grupo (o la primera habilitada)."""
    clave, etiqueta, icono = grupo[0], grupo[1], grupo[2]
    ultima = st.session_state.setdefault("amb_ultima_sub", {}).get(clave)
    destino = next((p for p in paginas if (p.url_path or RUTA_INICIO) == ultima), paginas[0])
    activo = GRUPO_DE.get(RUTA) == clave
    with st.container(key=f"amb_nav_{clave}" + ("_activo" if activo else ""), width="content"):
        st.page_link(destino, label=etiqueta, icon=icono, width="content")


def _submenu(paginas: list) -> None:
    """Subpestañas livianas del grupo abierto (solo si tiene más de una habilitada)."""
    if len(paginas) < 2:
        return
    with st.container(key="amb_sub", horizontal=True, gap=None, vertical_alignment="center"):
        for p in paginas:
            ruta = p.url_path or RUTA_INICIO
            etiqueta, icono = SUBMENU.get(ruta, (p.title, None))
            activo = ruta == RUTA
            with st.container(key=f"amb_subnav_{ruta.replace('-', '_')}" + ("_activo" if activo else ""), width="content"):
                st.page_link(p, label=etiqueta, icon=icono, width="content")


def _cambiar_mi_clave() -> None:
    """Cambio de contraseña propio desde el menú del usuario: pide la actual, la nueva y la confirmación."""
    from services import auth_manager as am

    s = st.session_state
    u = s.get("usuario") or {}
    actual, nueva, conf = s.get("yo_actual", ""), s.get("yo_nueva", ""), s.get("yo_conf", "")
    s["yo_actual"] = s["yo_nueva"] = s["yo_conf"] = ""
    if not (actual and nueva and conf):
        s["yo_msg"] = ("error", "Completá la contraseña actual, la nueva y la confirmación.")
        return
    if nueva != conf:
        s["yo_msg"] = ("error", "La contraseña nueva y la confirmación no coinciden.")
        return
    try:
        am.ingresar(u.get("email", ""), actual)
    except am.ErrorAcceso as e:
        s["yo_msg"] = ("error", "La contraseña actual no es correcta." if "correctos" in str(e) else str(e))
        return
    try:
        am.actualizar(u["email"], clave=nueva)
    except am.ErrorAcceso as e:
        s["yo_msg"] = ("error", str(e))
        return
    except Exception:
        logging.exception("No se pudo cambiar la contraseña propia")
        s["yo_msg"] = ("error", "No se pudo guardar la contraseña ahora. Probá de nuevo en un momento.")
        return
    s["yo_msg"] = ("ok", "Contraseña actualizada. La próxima vez entrá con la nueva.")


def _usuario_menu() -> None:
    """Bloque derecho: la persona es el elemento principal; al tocarla se abre su menú con nombre, email y rol,
    el cambio de contraseña y «Cerrar sesión» (ese botón lo atiende el script de la página)."""
    import iconos
    from services import auth_manager as am

    u = st.session_state.get("usuario") or {}
    nombre = (u.get("nombre") or u.get("email") or "").strip()
    email = (u.get("email") or "").strip()
    corto = nombre.split("@")[0].split()[0] if nombre else "Cuenta"
    rol = "Admin" if u.get("rol") == "admin" else ("Diseñadora" if am.es_disenadora(u) else "Usuario")
    equipo = email == am.CUENTA_EQUIPO
    with st.container(key="amb_nav_yo", width="content"):
        with st.popover(corto, icon=":material/account_circle:", width="content"):
            st.html(f'''<div class="amb-yo-ficha"><b>{html.escape(nombre or "Equipo")}</b>
<span>{html.escape("" if equipo else email)}</span><em>{html.escape(rol)}</em></div>''')
            if not equipo:
                st.markdown("**Cambiar contraseña**")
                with st.form("yo_clave", border=False):
                    st.text_input("Contraseña actual", type="password", key="yo_actual", autocomplete="current-password")
                    st.text_input("Contraseña nueva", type="password", key="yo_nueva", placeholder="Mínimo 8 caracteres",
                                  autocomplete="new-password")
                    st.text_input("Repetí la contraseña nueva", type="password", key="yo_conf", autocomplete="new-password")
                    st.form_submit_button("Guardar contraseña", icon=":material/key:", type="primary",
                                          on_click=_cambiar_mi_clave, width="stretch")
                if m := st.session_state.pop("yo_msg", None):
                    (st.success if m[0] == "ok" else st.error)(m[1])
            st.html(f'''<button type="button" class="amb-nav-salir amb-yo-salir" title="Cerrar sesión">{iconos.svg("salir", 17)}<span>Cerrar sesión</span></button>''')


def cabecera() -> None:
    """Header simétrico en dos filas. Arriba, grilla 1fr · auto · 1fr: columna vacía, el logo ámbito centrado y, a la
    derecha, Panel Admin (discreto) y la persona con su menú de cuenta. Abajo, solo las secciones de trabajo, centradas
    sobre el mismo eje que el logo. A Julito se lo abre con su botón flotante. Si la ventana es angosta, la barra de
    secciones se desliza de costado."""
    por_ruta = {p.url_path or RUTA_INICIO: p for p in PAGINAS}
    grupos = [(g, [por_ruta[r] for r in g[3] if r in por_ruta]) for g in GRUPOS]
    grupos = [(g, ps) for g, ps in grupos if ps]  # solo las pestañas con alguna sección habilitada
    sueltas = [p for r, p in por_ruta.items() if r not in GRUPO_DE and r != "admin"]  # «Sin secciones»
    if RUTA in GRUPO_DE:
        st.session_state.setdefault("amb_ultima_sub", {})[GRUPO_DE[RUTA]] = RUTA
    with st.container(key="amb_top", horizontal=True, gap=None, vertical_alignment="center"):
        st.markdown(f'<div class="amb-logo"><img src="data:image/png;base64,{logo_b64()}" alt="ámbito"></div>',
                    unsafe_allow_html=True)
        with st.container(key="amb_cuenta", horizontal=True, gap=None, width="content", vertical_alignment="center"):
            if "admin" in por_ruta:
                _link_menu(por_ruta["admin"])
            _usuario_menu()
    with st.container(key="amb_menu", horizontal=True, gap=None, vertical_alignment="center"):
        for g, ps in grupos:
            _link_grupo(g, ps)
        for pagina in sueltas:
            _link_menu(pagina)
    _submenu(next((ps for g, ps in grupos if g[0] == GRUPO_DE.get(RUTA)), []))
    global AVISO_RESPALDO
    AVISO_RESPALDO = st.empty()  # se llena al final de la corrida si respondió un motor de respaldo
    inciso = INCISOS_SUB.get(RUTA) or INCISOS.get(GRUPO_DE.get(RUTA, RUTA))  # una línea por pestaña
    if RUTA == "comercial" and st.session_state.get("com_modo") == "Landing Enfoques 2027":
        inciso = None  # la línea de Comercial habla de presentaciones: en la landing sobra
    if inciso:
        st.markdown(f'<p class="amb-inciso">{html.escape(inciso)}</p>', unsafe_allow_html=True)
    mr.aviso_destino(RUTA)  # qué cambió Julito en esta vista, si la trajo él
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
if(window.ambSalir)return;window.ambSalir=1;
// el botón de salir está en el menú (bloque derecho); se atiende acá para no pasar por Streamlit
document.addEventListener('click',async e=>{const b=e.target.closest&&e.target.closest('.amb-nav-salir');if(!b)return;
 e.preventDefault();e.stopPropagation();b.disabled=true;try{await fetch('/api/salir',{method:'POST',credentials:'same-origin'})}catch(_){}location.replace('/');},true);
})();`;
D.head.appendChild(s);s.remove();
})();
</script>"""


def contexto_mr() -> dict:
    """Lo que Julito necesita saber de Analista Audio (se calcula solo cuando alguien le escribe)."""
    return {"analisis_cargado": st.session_state.get("nombre", "") if st.session_state.get("resultado") else "",
            "analisis_guardados": list(analisis_anteriores())}


def _latido() -> None:
    """Panel Admin → «Conexión»: anota que la persona está activa, como mucho una vez por minuto por sesión, para no
    cargar la base en cada clic. Si la base no responde, la app sigue igual."""
    from services import auth_manager as am

    u = st.session_state.get("usuario") or {}
    ahora = time.time()
    if not u.get("email") or ahora - st.session_state.get("_latido", 0) < 60:
        return
    st.session_state["_latido"] = ahora
    try:
        am.registrar_actividad_usuario(u["email"])
    except Exception:
        logging.warning("presencia: no se pudo registrar la actividad", exc_info=True)


AVISO_RESPALDO = None


def aviso_respaldo() -> None:
    """Badge discreto bajo el menú si en los últimos 10 minutos respondió un motor de respaldo (nivel 2: otro
    modelo de Google; nivel 3: reglas locales). No interrumpe nada."""
    r = st.session_state.get("_ia_respaldo")
    if AVISO_RESPALDO is None or not r or time.time() - r.get("cuando", 0) > 600:
        return
    if r.get("nivel") == 3:
        txt = "Modo respaldo activo · la IA no respondió y se usaron reglas locales: revisá el resultado"
    else:
        txt = f"Modo respaldo activo · respondió un motor alternativo ({html.escape(str(r.get('motor', '')))})"
    AVISO_RESPALDO.markdown(f'<div class="amb-respaldo"><i></i>{txt}</div>', unsafe_allow_html=True)


mr.aplicar_pendientes()  # antes de cualquier widget: lo que Julito dejó prellenado
_latido()
cabecera()
try:
    actual.run()  # st.navigation: solo corre el código de la pestaña abierta
    aviso_respaldo()
except Exception as error:  # ScriptControlException (rerun/stop) es BaseException: no pasa por acá
    if type(error).__module__.startswith("streamlit.runtime.scriptrunner"):
        raise
    import sys
    import traceback

    print(traceback.format_exc(), file=sys.stderr, flush=True)
    st.error("Esta sección tuvo un problema y no se pudo mostrar. Probá de nuevo o cambiá de pestaña; "
             "el resto de la app sigue funcionando.")
st.markdown('<div class="amb-pie-espacio" aria-hidden="true"></div>', unsafe_allow_html=True)
# al final, en su fragmento: no demora ni corre el contenido de la pestaña
st.html(mr.estilo_julito())  # colores, sello y papel de diario que eligió la Diseñadora
mr.panel(RUTA, st.session_state["amb_paginas"], contexto_mr)
