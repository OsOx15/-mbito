# Ámbito Financiero · General — Guía estética

Marca madre. Encabeza todo el sistema (Conecta, Impulsa y Enfoques cuelgan de ella). Firma lo periodístico: notas, coberturas, reels de noticias, Jueves de CEO, Acá se hace.
**Regla de oro: una sola marca de Ámbito por pieza** (nunca logo + ícono + marca de agua juntos).

---

## 1. Paleta

### 1.1 Paleta principal vigente (desde 03/12/2026)
Son los únicos colores para piezas nuevas. Color principal: **#0088CD**. Ver `referencias_y_documentos/paleta_principal_ambito_2026.jpeg`.

| Nombre | HEX | Uso |
|---|---|---|
| Azul profundo | `#022AAA` | Fondos oscuros, textos sobre blanco, cierres |
| **Azul Ámbito (principal)** | `#0088CD` | Fondos de marca, logo, líneas, acentos |
| Celeste | `#55B3D8` | Filetes, detalles, gráficos |
| Celeste claro | `#7FCDE5` | Volantas, cargos, datos destacados |
| Hielo | `#BFE6EF` | Textos secundarios, fondos de notas de color |
| Blanco | `#FFFFFF` | Fondos claros y texto sobre azul |

**Única excepción:** los subtítulos de video siguen como estaban: caja oscura con texto blanco.
Los colores "noche" y "papel" anteriores ya no se usan.

### 1.2 Paleta del kit de reels "Ámbito · Reels" (heredada, sigue en los archivos del kit)
Sigue escrita en `kit_reels_y_youtube/tokens/ambito.css` y `design-system/tokens.json`. Al armar piezas nuevas, reemplazar por la 1.1.

| Token | HEX | Uso en el kit |
|---|---|---|
| azul | `#0084CD` | Zócalo, ícono 50, logo |
| celeste-feed | `#0088CC` | Placas de noticia general |
| azul-oscuro | `#032AAB` | Política, firmas, citas |
| rojo-alerta | `#D62327` | Urgente, mercados |
| amarillo-resaltador | `#F5EF42` | Resaltador (siempre con texto negro) |
| celeste-claro | `#BFE5EE` | Notas de color |
| negro-texto | `#121212` | Texto sobre claro |
| cemento | `#E3E3E3` | Fondo de la outro |
| placa-secundario | `#87899F` | Fecha/sección de la placa de noticia |
| grilla azul (fondo / línea) | `#08002A` / `#3E3D64` | Explicativo: mapas y personas |
| grilla gris (fondo / línea) | `#D8D8D8` / `#C7C6C8` | Explicativo: objetos |
| papel-podcast | `#F0E4D8` | Intro del podcast |

### 1.3 Textos
- Sobre azul: blanco `#FFFFFF` (texto grande: blanco sobre #0088CD da ~4:1, usar ≥ 24 px bold o ≥ 32 px regular).
- Sobre blanco: `#022AAA`.
- Secundarios sobre azul: `#BFE6EF`.

## 2. Tipografías
Lato de **Google Fonts** (la misma de InDesign; no la 2.015 de latofonts.com). Archivos en `fuentes/`.

| Uso | Spec |
|---|---|
| Titular de placa / portada YouTube | Lato Black, mayúsculas, interlínea 0,98 |
| Volanta | Lato Bold 28 px |
| Bajada | Lato Regular, interlínea 1,32 |
| Subtítulo reel | Lato Bold 80/100, minúscula con puntuación hablada |
| Énfasis | Lato Black Italic 112/118, tracking -0,04 em |
| Zócalo nombre / cargo | Lato Bold 72/79 · Lato Italic 46/60 |
| Cierre | Lato Black 96, mayúsculas |
| Serif (citas, nombres en piezas institucionales) | Source Serif 4 Semibold/Italic (ver Enfoques) |

## 3. Márgenes y zonas seguras
- **Reel 9:16 (1080×1920):** texto solo entre y 220 y y 1580, y antes de x 940 (botones de Instagram). Placa de noticia x 78, y 220, 922×234 · Subtítulo x 90, y 1130, base 1190 · Zócalo x 150, y 1370, 790×165 · Énfasis x 60, y 1010.
- **YouTube 16:9 (1920×1080):** margen 72 px. Dejar libre la esquina inferior derecha (220×90 px) para la duración de YouTube.
- **Presentaciones 16:9 (1920×1080):** margen interior 128 px; todo alineado a la izquierda con el mismo margen.

## 4. Logo
- Vigente: **"ámbito FINANCIERO"** (azul, blanco, negro) e isotipo **"á"**. PNG en `logos/vigentes/`, vectores `.ai` en `logos/vectores_ai/`.
- Azul sobre blanco/claro; blanco sobre azul, foto u oscuro. No deformar, rotar, recolorear ni agregar sombras o contornos.
- El logo de los **50 años quedó discontinuado** (03/12/2026): los PNG del kit están en `logos/discontinuados_50_aniversario/` solo como referencia de posiciones.
- Posiciones:
  - Reel: marca chica arriba a la derecha, caja x 860, y 340, 140×135. Logo completo solo en la outro.
  - YouTube entrevista: logo blanco al 60 %, x 1551, y 63, 296 px de ancho, entra a los 4,5 s.
  - YouTube explicativo: x 1596, y 168, 126 px.
  - Portada YouTube: arriba a la izquierda dentro del margen de 72 px, sobre la placa azul.
  - Presentaciones: arriba a la izquierda (300 px de ancho en portada; 260 px en firma).

## 5. Layouts y tipos de pieza
| Pieza | Formato | Estructura |
|---|---|---|
| Reel noticia | 1080×1920 | Hook 2 s + placa de noticia + subtítulos + énfasis + outro 2,1 s (tapa 1976 → logo) |
| Reel entrevista | 1080×1920 | Planos de 4,5 s, zócalo los primeros 4 s, sin cortar a mitad de frase |
| YouTube entrevista | 1920×1080 | Logo de agua + zócalo de texto, sin subtítulos ni outro |
| YouTube explicativo | 1920×1080 | Marca, subtítulos, fondos de grilla, dato destacado, outro |
| Podcast "Lo que se dice en las mesas" | 1920×1080 | Intro collage ~27 s, placa fija, fundido a negro 1 s |
| Portada YouTube (ej. Parque industrial) | 1920×1080 | Placa azul profundo con borde diagonal a la izquierda (x 1000 arriba → 885 abajo), titular Lato Black con una línea destacada en celeste, foto partida en dos paneles a la derecha con filete celeste |
| Placa Instagram 4:5 | 1080×1350 | Foto arriba (~55 %), caja de color con titular Lato blanco, logo |
| Carrusel | 1080×1350 | Portada color de temática, interiores blancos, cierre azul profundo; contador "doblada" abajo a la derecha |

## 6. Movimiento
Corte directo. Jump cut 100/112 %. Punch in 100→115 % en 3 cuadros. Pop de íconos 0→115→100 %. Archivo en B/N con `assets/lut/ambito_archivo_BN.cube`. Sin disolvencias largas, barridos ni 3D. Sin emojis. Lema: "El valor de la información".

## 7. Contenido de esta carpeta
- `logos/` vigentes, vectores .ai, discontinuados.
- `kit_reels_y_youtube/` kit completo: tokens CSS/JSON, design system, guía HTML, gráficos, LUT, plantillas de zonas seguras, referencias.
- `premiere/` guía PDF del kit y estilo de texto `.prtextstyle`.
- `piezas_de_muestra/` portada YouTube y vertical de Parque industrial (PNG, PSD editables y scripts) y material de Jueves de CEO.
- `referencias_y_documentos/` paleta oficial, catálogo de animaciones y propuesta gráfica de Acá se hace. Mosca y outros (propuesta): https://claude.ai/artifact/9Sgy4rE5Krgsb9FCD5vYeJ
- Design system en línea: https://claude.ai/artifact/MG7Nkk5N4S8XTms6ydPy8Q
