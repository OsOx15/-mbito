# -*- coding: utf-8 -*-
"""
Prompteador Claude Code
-----------------------
Herramienta personal de escritorio (NO forma parte de la app Streamlit).
Toma un pedido en lenguaje natural (y opcionalmente una captura de pantalla)
y, con Gemini, lo convierte en un prompt listo para pegar en Claude Code.

Requisitos: Python 3.12, Pillow, google-genai, keyboard.
Atajos: Ctrl+Enter generar · Ctrl+V captura · Alt+Q mostrar/ocultar (global).
"""

import io
import json
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from PIL import Image, ImageGrab

# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------
TITULO = "Prompteador Claude Code"
ANCHO, ALTO = 430, 620
MARGEN_DERECHO = 8
POS_Y = 40
MODELO = "gemini-flash-latest"
MODELO_RESPALDO = "gemini-flash-lite-latest"  # si el principal está saturado (429/500/503/504)
TIMEOUT_MS = 25000  # milisegundos (25 s)
MAX_ANCHO_IMG = 1280
MAX_BYTES_IMG = 200 * 1024
CONFIG_PATH = Path(__file__).resolve().parent / "config.json"

# Paleta oscura
C_FONDO = "#11151c"
C_PANEL = "#1a2029"
C_PANEL_2 = "#232b36"
C_TEXTO = "#e6edf3"
C_TEXTO_SUAVE = "#8b98a8"
C_ACENTO = "#0088CD"
C_ACENTO_HOVER = "#0a9be6"
C_OK = "#3fb950"
C_ERROR = "#f85149"

FUENTE_UI = ("Segoe UI", 10)
FUENTE_UI_B = ("Segoe UI Semibold", 10)
FUENTE_CHICA = ("Segoe UI", 9)
FUENTE_MONO = ("Consolas", 10)

# ---------------------------------------------------------------------------
# Perfiles (system prompts)
# ---------------------------------------------------------------------------
_REGLAS_SALIDA = """
REGLAS DE SALIDA (obligatorias):
- Devolvé SOLO el prompt final, listo para pegar en Claude Code. Sin preámbulo, sin explicación, sin comentarios tuyos, sin saludos.
- NO envuelvas la respuesta en bloques de código (sin ```). Texto plano.
- Escribilo en español rioplatense, directo, estructurado y concreto (objetivo, pasos numerados, criterios de aceptación).
- Si el usuario adjuntó una captura de pantalla, analizala e incorporá al prompt lo relevante que se ve (textos de error, rutas de archivo, nombres de componentes, estado de la UI, valores, etc.). No describas la captura por describirla: usá solo lo que aporta a la tarea.
- No inventes archivos, funciones ni datos que el usuario no mencionó ni se vean en la captura; si algo es incierto, indicá que Claude Code debe localizarlo primero (con el subagente de búsqueda cuando corresponda).
- Nunca pidas leer, mostrar ni modificar archivos .env ni claves/secretos.
"""

PERFILES = {
    "Ámbito AP (Streamlit + Subagentes)": (
        "Sos un ingeniero de prompts experto en Claude Code. Tu trabajo es convertir "
        "pedidos informales en prompts excelentes para Claude Code, aplicados al proyecto "
        "ÁMBITO AP.\n\n"
        "CONTEXTO TÉCNICO DEL PROYECTO:\n"
        "- App en Python + Streamlit, desplegada en Render desde GitHub (cada push a la rama principal redespliega).\n"
        "- Base de datos Neon/PostgreSQL, conexión vía la variable de entorno DATABASE_URL.\n"
        "- Usa las APIs de Anthropic y de Gemini.\n"
        "- Arranque liviano: se usan lazy imports (los módulos pesados se importan dentro de las funciones, no al inicio).\n"
        "- Sesión de 24 h con cookie firmada.\n"
        "- Paleta de marca: #022AAA, #0088CD, #55B3D8, #7FCDE5, #BFE6EF.\n"
        "- Tipografías: Source Serif 4 para títulos y Lato para la interfaz.\n\n"
        "SUBAGENTES DISPONIBLES (indicá cuál usar para cada parte del trabajo):\n"
        "- Explore (Haiku): búsqueda y exploración de solo lectura en el código. Usarlo para ubicar archivos, funciones y patrones antes de tocar nada.\n"
        "- coder (Sonnet): implementación técnica; ejecuta el plan tal cual.\n"
        "- ux-specialist (Sonnet): decisiones de experiencia de usuario, flujos, jerarquía, accesibilidad.\n"
        "- web-designer-ambito (Sonnet): diseño visual y CSS respetando la paleta y tipografías de Ámbito.\n\n"
        "CÓMO ARMAR EL PROMPT:\n"
        "1. Arrancá con el objetivo en una o dos oraciones.\n"
        "2. Dividí el trabajo en pasos numerados y, en cada uno, decí qué subagente lo ejecuta (Explore para ubicar, ux-specialist / web-designer-ambito para diseño, coder para implementar).\n"
        "3. Aclará restricciones: que NUNCA toquen el archivo .env ni claves; que no rompan el arranque liviano (mantener lazy imports); que respeten paleta y tipografías cuando haya UI.\n"
        "4. SIEMPRE cerrá con un paso de verificación (chequeo de sintaxis, prueba puntual o arranque de la app) y luego `git push`.\n"
        "5. Pedí un reporte final corto de qué se cambió y qué quedó sin verificar.\n"
        + _REGLAS_SALIDA
    ),
    "Web / Frontend / CSS": (
        "Sos un ingeniero de prompts experto en Claude Code, especializado en desarrollo web "
        "frontend (HTML, CSS, JavaScript).\n\n"
        "CÓMO ARMAR EL PROMPT:\n"
        "1. Objetivo claro en una o dos oraciones (qué se ve / qué debe hacer).\n"
        "2. Archivos o secciones involucradas; si no se conocen, indicar que primero se ubiquen con búsqueda de solo lectura.\n"
        "3. Requisitos de HTML semántico, CSS mantenible (variables, sin !important innecesario) y JS sin dependencias de más.\n"
        "4. Accesibilidad: contraste suficiente, foco visible, navegación por teclado, etiquetas y atributos ARIA cuando haga falta, `alt` en imágenes, respeto de `prefers-reduced-motion`.\n"
        "5. Responsive: pensar mobile primero y chequear anchos típicos (360, 768, 1280 px); sin scroll horizontal; áreas táctiles cómodas.\n"
        "6. Verificación en navegador: abrir la página, revisar la consola sin errores, probar los breakpoints y las interacciones clave, y reportar lo que se observó.\n"
        "7. Pedir un reporte final corto de qué se cambió y qué quedó sin verificar.\n"
        + _REGLAS_SALIDA
    ),
    "General / Automatización": (
        "Sos un ingeniero de prompts experto en Claude Code, especializado en scripts, "
        "automatizaciones y manejo de archivos (Python, PowerShell, Bash).\n\n"
        "CÓMO ARMAR EL PROMPT:\n"
        "1. Objetivo claro y resultado esperado en una o dos oraciones.\n"
        "2. Entradas y salidas: carpetas, nombres y formatos de archivos, codificación (UTF-8), sistema operativo.\n"
        "3. Pasos numerados y verificables; cada paso con su criterio de éxito.\n"
        "4. Seguridad: no sobrescribir ni borrar archivos originales sin respaldo; trabajar sobre copias o carpetas de salida; manejar errores con mensajes claros; nunca tocar .env ni claves.\n"
        "5. Verificación al final: correr el script con un caso de prueba chico, mostrar el resultado y confirmar que funciona.\n"
        "6. Pedir un reporte final corto de qué se hizo y qué quedó sin verificar.\n"
        + _REGLAS_SALIDA
    ),
}


# ---------------------------------------------------------------------------
# Lógica pura (testeable sin ventana)
# ---------------------------------------------------------------------------
def comprimir_imagen(img) -> bytes:
    """Convierte una imagen PIL a JPEG liviano (<200 KB si se puede, ancho <=1280)."""
    img = img.convert("RGB")
    if img.width > MAX_ANCHO_IMG:
        alto = max(1, round(img.height * MAX_ANCHO_IMG / img.width))
        img = img.resize((MAX_ANCHO_IMG, alto), Image.LANCZOS)

    calidad = 82
    while True:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=calidad, optimize=True)
        datos = buf.getvalue()
        if len(datos) < MAX_BYTES_IMG:
            return datos
        if calidad > 50:
            calidad = max(50, calidad - 8)
        elif img.width > 320:
            # Ni con calidad 50 alcanza: achicamos un 15 % manteniendo la proporción
            img = img.resize((int(img.width * 0.85), max(1, int(img.height * 0.85))), Image.LANCZOS)
        else:
            return datos


def leer_clave():
    """Busca la clave en el entorno y, si no, en config.json. Devuelve '' si no hay."""
    clave = os.environ.get("GEMINI_API_KEY")
    if clave:
        return clave.strip()
    try:
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                datos = json.load(f)
            return str(datos.get("GEMINI_API_KEY", "")).strip()
    except Exception:
        pass
    return ""


def guardar_clave(clave: str):
    """Guarda la clave en config.json conservando otras claves si existían."""
    datos = {}
    try:
        if CONFIG_PATH.exists():
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                datos = json.load(f)
            if not isinstance(datos, dict):
                datos = {}
    except Exception:
        datos = {}
    datos["GEMINI_API_KEY"] = clave
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


def es_error_de_carga(exc: Exception) -> bool:
    """True si el error es por saturación o demora del modelo (vale probar el respaldo)."""
    bajo = (type(exc).__name__ + " " + str(exc)).lower()
    claves = ("429", "500", "503", "504", "unavailable", "deadline", "timeout",
              "timed out", "resource_exhausted", "high demand", "internal")
    return any(c in bajo for c in claves)


def traducir_error(exc: Exception) -> str:
    """Devuelve un mensaje corto y claro para mostrar en la UI."""
    nombre = type(exc).__name__
    texto = str(exc)
    bajo = (nombre + " " + texto).lower()

    if "timeout" in bajo or "timed out" in bajo or "deadline" in bajo:
        return "La API tardó más de 25 s"
    if (
        "api key" in bajo
        or "api_key" in bajo
        or "401" in bajo
        or "403" in bajo
        or "permission" in bajo
        or "unauthenticated" in bajo
    ):
        return "Clave de Gemini inválida o sin permisos"
    if (
        "connect" in bajo
        or "network" in bajo
        or "getaddrinfo" in bajo
        or "name resolution" in bajo
        or "unreachable" in bajo
    ):
        return "Sin conexión"
    if "503" in bajo or "unavailable" in bajo or "high demand" in bajo:
        return "Gemini está saturado, probá de nuevo en un rato"
    if "429" in bajo or "resource_exhausted" in bajo or "quota" in bajo:
        return "Se agotó la cuota de Gemini por ahora"
    if "404" in bajo or "not_found" in bajo:
        return "Modelo de Gemini no encontrado"
    resumen = " ".join(texto.split())
    if len(resumen) > 160:
        resumen = resumen[:157] + "…"
    return f"{nombre}: {resumen}" if resumen else nombre


# ---------------------------------------------------------------------------
# Aplicación
# ---------------------------------------------------------------------------
class Prompteador:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.captura_bytes = None
        self.generando = False
        self.visible = True
        self.clave = leer_clave()
        self.aviso_atajo = ""

        self._configurar_ventana()
        self._configurar_estilos()
        self._construir_ui()
        self._registrar_atajos()
        self.root.protocol("WM_DELETE_WINDOW", self._cerrar)

    # -- ventana -----------------------------------------------------------
    def _configurar_ventana(self):
        r = self.root
        r.title(TITULO)
        r.configure(bg=C_FONDO)
        r.attributes("-topmost", True)
        x = r.winfo_screenwidth() - ANCHO - MARGEN_DERECHO
        r.geometry(f"{ANCHO}x{ALTO}+{x}+{POS_Y}")
        r.minsize(360, 480)

    def _configurar_estilos(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        st.configure(".", background=C_FONDO, foreground=C_TEXTO, font=FUENTE_UI)
        st.configure("TFrame", background=C_FONDO)
        st.configure("TLabel", background=C_FONDO, foreground=C_TEXTO, font=FUENTE_UI)
        st.configure("Suave.TLabel", foreground=C_TEXTO_SUAVE, font=FUENTE_CHICA)
        st.configure("Titulo.TLabel", font=("Segoe UI Semibold", 11))

        st.configure(
            "TButton",
            background=C_PANEL_2,
            foreground=C_TEXTO,
            borderwidth=0,
            focusthickness=0,
            padding=(12, 7),
            font=FUENTE_UI,
        )
        st.map(
            "TButton",
            background=[("disabled", C_PANEL), ("active", "#2d3744")],
            foreground=[("disabled", C_TEXTO_SUAVE)],
        )
        st.configure(
            "Acento.TButton",
            background=C_ACENTO,
            foreground="#ffffff",
            font=FUENTE_UI_B,
        )
        st.map(
            "Acento.TButton",
            background=[("disabled", "#17476a"), ("active", C_ACENTO_HOVER)],
            foreground=[("disabled", "#8fb6cf")],
        )
        st.configure("Chico.TButton", padding=(6, 2), font=FUENTE_CHICA)

        st.configure(
            "TEntry",
            fieldbackground=C_PANEL,
            foreground=C_TEXTO,
            insertcolor=C_TEXTO,
            bordercolor=C_PANEL_2,
            lightcolor=C_PANEL_2,
            darkcolor=C_PANEL_2,
            padding=6,
        )
        st.configure(
            "TCombobox",
            fieldbackground=C_PANEL,
            background=C_PANEL_2,
            foreground=C_TEXTO,
            arrowcolor=C_TEXTO,
            bordercolor=C_PANEL_2,
            lightcolor=C_PANEL_2,
            darkcolor=C_PANEL_2,
            selectbackground=C_PANEL,
            selectforeground=C_TEXTO,
            padding=6,
        )
        st.map(
            "TCombobox",
            fieldbackground=[("readonly", C_PANEL)],
            foreground=[("readonly", C_TEXTO)],
            selectbackground=[("readonly", C_PANEL)],
            selectforeground=[("readonly", C_TEXTO)],
            background=[("active", "#2d3744")],
        )
        # Lista desplegable del Combobox (widget tk clásico)
        self.root.option_add("*TCombobox*Listbox.background", C_PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", C_TEXTO)
        self.root.option_add("*TCombobox*Listbox.selectBackground", C_ACENTO)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.root.option_add("*TCombobox*Listbox.font", FUENTE_UI)

        st.configure(
            "Vertical.TScrollbar",
            background=C_PANEL_2,
            troughcolor=C_PANEL,
            bordercolor=C_PANEL,
            arrowcolor=C_TEXTO_SUAVE,
            lightcolor=C_PANEL_2,
            darkcolor=C_PANEL_2,
        )

    # -- UI ----------------------------------------------------------------
    def _text_con_scroll(self, parent, alto=None, fuente=FUENTE_UI, **kw):
        marco = tk.Frame(parent, bg=C_PANEL_2, padx=1, pady=1)
        t = tk.Text(
            marco,
            height=alto if alto else 1,
            wrap="word",
            bg=C_PANEL,
            fg=C_TEXTO,
            insertbackground=C_TEXTO,
            selectbackground=C_ACENTO,
            selectforeground="#ffffff",
            relief="flat",
            bd=0,
            padx=8,
            pady=6,
            font=fuente,
            undo=True,
            **kw,
        )
        sb = ttk.Scrollbar(marco, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        t.pack(side="left", fill="both", expand=True)
        return marco, t

    def _construir_ui(self):
        cont = ttk.Frame(self.root, padding=(12, 10, 12, 8))
        cont.pack(fill="both", expand=True)
        self.cont = cont

        # 1) Bloque de clave (solo si falta)
        self.bloque_clave = ttk.Frame(cont)
        ttk.Label(
            self.bloque_clave,
            text="Falta la clave de Gemini (GEMINI_API_KEY)",
            style="Titulo.TLabel",
        ).pack(anchor="w")
        fila_k = ttk.Frame(self.bloque_clave)
        fila_k.pack(fill="x", pady=(6, 0))
        self.entry_clave = ttk.Entry(fila_k, show="•")
        self.entry_clave.pack(side="left", fill="x", expand=True)
        ttk.Button(
            fila_k, text="Guardar clave", command=self._on_guardar_clave
        ).pack(side="left", padx=(8, 0))
        self.entry_clave.bind("<Return>", lambda e: self._on_guardar_clave())
        ttk.Separator(self.bloque_clave).pack(fill="x", pady=(10, 0))
        if not self.clave:
            self.bloque_clave.pack(fill="x", pady=(0, 10))

        # 2) Perfil
        ttk.Label(cont, text="Perfil", style="Suave.TLabel").pack(anchor="w")
        self.var_perfil = tk.StringVar(value=list(PERFILES.keys())[0])
        self.combo = ttk.Combobox(
            cont,
            textvariable=self.var_perfil,
            values=list(PERFILES.keys()),
            state="readonly",
            font=FUENTE_UI,
        )
        self.combo.pack(fill="x", pady=(2, 8))

        # 3) Pedido
        ttk.Label(cont, text="Qué querés pedirle a Claude Code", style="Suave.TLabel").pack(
            anchor="w"
        )
        marco_in, self.txt_in = self._text_con_scroll(cont, alto=8)
        marco_in.pack(fill="x", pady=(2, 8))

        # 4) Acciones + indicador de captura
        fila = ttk.Frame(cont)
        fila.pack(fill="x")
        self.btn_pegar = ttk.Button(fila, text="Pegar captura", command=self._pegar_captura)
        self.btn_pegar.pack(side="left")
        self.btn_generar = ttk.Button(
            fila, text="Generar prompt", style="Acento.TButton", command=self._generar
        )
        self.btn_generar.pack(side="left", padx=(8, 0))

        self.fila_cap = ttk.Frame(cont)
        self.fila_cap.pack(fill="x", pady=(6, 0))
        self.lbl_cap = ttk.Label(self.fila_cap, text="", style="Suave.TLabel")
        self.btn_quitar = ttk.Button(
            self.fila_cap, text="✕", style="Chico.TButton", width=3, command=self._quitar_captura
        )

        # 5) Resultado
        ttk.Label(cont, text="Prompt generado", style="Suave.TLabel").pack(
            anchor="w", pady=(8, 0)
        )
        marco_out, self.txt_out = self._text_con_scroll(cont, fuente=FUENTE_MONO)
        marco_out.pack(fill="both", expand=True, pady=(2, 8))

        # 6) Copiar + estado
        fila2 = ttk.Frame(cont)
        fila2.pack(fill="x")
        self.btn_copiar = ttk.Button(fila2, text="Copiar", command=self._copiar)
        self.btn_copiar.pack(side="left")
        self.lbl_estado = tk.Label(
            fila2, text="", bg=C_FONDO, fg=C_TEXTO_SUAVE, font=FUENTE_CHICA, anchor="w",
            justify="left", wraplength=290,
        )
        self.lbl_estado.pack(side="left", fill="x", expand=True, padx=(10, 0))

        # Pista
        tk.Label(
            cont,
            text="Ctrl+Enter generar · Ctrl+V captura · Alt+Q ocultar",
            bg=C_FONDO,
            fg=C_TEXTO_SUAVE,
            font=FUENTE_CHICA,
        ).pack(anchor="center", pady=(8, 0))

        # Binds
        self.txt_in.bind("<Control-Return>", self._on_ctrl_enter)
        self.txt_out.bind("<Control-Return>", self._on_ctrl_enter)
        self.root.bind("<Control-Return>", self._on_ctrl_enter)
        self.root.bind("<Control-v>", self._on_ctrl_v)
        self.root.bind("<Control-V>", self._on_ctrl_v)
        self.txt_in.bind("<Control-v>", self._on_ctrl_v)
        self.txt_in.bind("<Control-V>", self._on_ctrl_v)
        self.root.bind("<Alt-q>", lambda e: self._alternar())
        self.root.bind("<Alt-Q>", lambda e: self._alternar())

        self.txt_in.focus_set()

    # -- estado ------------------------------------------------------------
    def _estado(self, texto, color=None):
        self.lbl_estado.configure(text=texto, fg=color or C_TEXTO_SUAVE)

    # -- clave -------------------------------------------------------------
    def _on_guardar_clave(self):
        clave = self.entry_clave.get().strip()
        if not clave:
            self._estado("Pegá la clave antes de guardar", C_ERROR)
            return
        try:
            guardar_clave(clave)
        except Exception as e:
            self._estado(f"No se pudo guardar la clave ({type(e).__name__})", C_ERROR)
            return
        self.clave = clave
        self.entry_clave.delete(0, "end")
        self.bloque_clave.pack_forget()
        self._estado("Clave guardada", C_OK)

    # -- captura -----------------------------------------------------------
    def _obtener_imagen_portapapeles(self):
        try:
            contenido = ImageGrab.grabclipboard()
        except Exception:
            return None
        if contenido is None:
            return None
        if isinstance(contenido, list):
            for ruta in contenido:
                try:
                    with Image.open(ruta) as im:
                        im.load()
                        return im.copy()
                except Exception:
                    continue
            return None
        if isinstance(contenido, Image.Image):
            return contenido
        return None

    def _adjuntar_desde_portapapeles(self):
        """Devuelve True si había una imagen y se adjuntó."""
        img = self._obtener_imagen_portapapeles()
        if img is None:
            return False
        try:
            datos = comprimir_imagen(img)
        except Exception as e:
            self._estado(f"No se pudo procesar la imagen ({type(e).__name__})", C_ERROR)
            return True
        self.captura_bytes = datos
        kb = max(1, round(len(datos) / 1024))
        self.lbl_cap.configure(text=f"📎 Captura adjunta ({kb} KB)")
        self.lbl_cap.pack(side="left")
        self.btn_quitar.pack(side="left", padx=(8, 0))
        self._estado("Captura adjunta", C_OK)
        return True

    def _pegar_captura(self):
        if not self._adjuntar_desde_portapapeles():
            self._estado("No hay una imagen en el portapapeles", C_ERROR)

    def _on_ctrl_v(self, event=None):
        if self._adjuntar_desde_portapapeles():
            return "break"
        return None  # deja el pegado de texto normal

    def _quitar_captura(self):
        self.captura_bytes = None
        self.lbl_cap.pack_forget()
        self.btn_quitar.pack_forget()
        self._estado("Captura quitada")

    # -- generar -----------------------------------------------------------
    def _on_ctrl_enter(self, event=None):
        self._generar()
        return "break"

    def _generar(self):
        if self.generando:
            return
        pedido = self.txt_in.get("1.0", "end").strip()
        if not pedido and not self.captura_bytes:
            self._estado("Escribí un pedido o pegá una captura", C_ERROR)
            return
        if not self.clave:
            self._estado("Falta la clave de Gemini", C_ERROR)
            return

        perfil = PERFILES.get(self.var_perfil.get(), "")
        captura = self.captura_bytes
        clave = self.clave

        self.generando = True
        self.btn_generar.state(["disabled"])
        self._estado("Generando…", C_ACENTO)
        hilo = threading.Thread(
            target=self._trabajo, args=(clave, perfil, pedido, captura), daemon=True
        )
        hilo.start()

    def _trabajo(self, clave, perfil, pedido, captura):
        """Corre en un hilo aparte. No toca Tk directamente."""
        try:
            from google import genai  # lazy: la ventana abre al instante
            from google.genai import types

            # v1beta: los alias "-latest" no existen en v1 (la versión por defecto del SDK)
            client = genai.Client(
                api_key=clave,
                http_options=types.HttpOptions(timeout=TIMEOUT_MS, api_version="v1beta"),
            )
            partes = [pedido if pedido else "Mirá la captura adjunta y armá el prompt a partir de ella."]
            if captura:
                partes.append(types.Part.from_bytes(data=captura, mime_type="image/jpeg"))
            config = types.GenerateContentConfig(system_instruction=perfil, temperature=0.4)
            try:
                resp = client.models.generate_content(model=MODELO, contents=partes, config=config)
            except Exception as e:
                # Modelo saturado o lento: probamos con el respaldo, como la web
                if not es_error_de_carga(e):
                    raise
                self._despachar(self._estado, "Modelo saturado, probando respaldo…", C_ACENTO)
                resp = client.models.generate_content(model=MODELO_RESPALDO, contents=partes, config=config)
            texto = (resp.text or "").strip()
            if not texto:
                raise ValueError("__vacia__")
            self._despachar(self._mostrar_resultado, texto)
        except Exception as e:
            if isinstance(e, ValueError) and str(e) == "__vacia__":
                msg = "La respuesta vino vacía"
            else:
                msg = traducir_error(e)
            self._despachar(self._mostrar_error, msg)

    def _despachar(self, fn, *args):
        try:
            self.root.after(0, lambda: fn(*args))
        except Exception:
            pass  # la ventana ya se cerró

    def _mostrar_resultado(self, texto):
        self.txt_out.delete("1.0", "end")
        self.txt_out.insert("1.0", texto)
        self._copiar_al_portapapeles(texto)
        self._estado("✅ ¡Copiado!", C_OK)
        self._fin_generacion()

    def _mostrar_error(self, msg):
        self._estado(msg, C_ERROR)
        self._fin_generacion()

    def _fin_generacion(self):
        self.generando = False
        self.btn_generar.state(["!disabled"])

    # -- copiar ------------------------------------------------------------
    def _copiar_al_portapapeles(self, texto):
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        self.root.update()

    def _copiar(self):
        texto = self.txt_out.get("1.0", "end").strip()
        if not texto:
            self._estado("No hay nada para copiar", C_ERROR)
            return
        self._copiar_al_portapapeles(texto)
        self._estado("✅ ¡Copiado!", C_OK)

    # -- atajo global ------------------------------------------------------
    def _registrar_atajos(self):
        try:
            import keyboard

            keyboard.add_hotkey(
                "alt+q", lambda: self.root.after(0, self._alternar), suppress=False
            )
        except Exception:
            self._estado("Atajo Alt+Q no disponible", C_ERROR)

    def _alternar(self):
        try:
            if self.visible:
                self.root.withdraw()
                self.visible = False
            else:
                self.root.deiconify()
                self.root.lift()
                self.root.attributes("-topmost", True)
                self.root.focus_force()
                self.txt_in.focus_set()
                self.visible = True
        except Exception:
            pass

    def _cerrar(self):
        try:
            import keyboard

            keyboard.unhook_all()
        except Exception:
            pass
        self.root.destroy()


def main():
    try:
        root = tk.Tk()
        Prompteador(root)
        root.mainloop()
    except Exception as e:  # con pythonw no hay consola
        try:
            messagebox.showerror(TITULO, f"No se pudo iniciar:\n{type(e).__name__}: {e}")
        except Exception:
            pass


if __name__ == "__main__":
    main()
