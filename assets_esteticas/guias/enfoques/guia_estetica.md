# Enfoques — Guía estética

Ciclo de encuentros con CEOs que reemplaza a Ámbito Debate (antes "MIRADAS"). Se presenta como "Un encuentro de Ámbito Conecta". Concepto: **la mirada en foco**, la sala oscura, dos puntos de vista que se cruzan. Es una variante de registro dentro de la familia de Ámbito: el kit de reels de noticias no cambia.

---

## 1. Paleta (vigente, 03/12/2026)
Solo los cinco azules de Ámbito y el blanco. Imágenes en **duotono azul profundo + blanco**.

| Nombre | HEX | Uso |
|---|---|---|
| Azul profundo | `#022AAA` | Fondo dominante ("sala oscura"), textos sobre blanco |
| **Azul Ámbito (principal)** | `#0088CD` | Ojo del Lente, líneas, acentos, botones |
| Celeste | `#55B3D8` | Filetes, reglas (56×3 px), detalles |
| Celeste claro | `#7FCDE5` | Volantas (eyebrow), cargos, datos |
| Hielo | `#BFE6EF` | Textos secundarios y de cuerpo sobre azul |
| Blanco | `#FFFFFF` | Títulos sobre azul, fondo "papel" |
| Línea divisoria | `rgba(191,230,239,.3)` | Filetes de tablas y columnas |

Fondo alternativo: `radial-gradient(90% 80% at 85% 0%, rgba(0,136,205,.45), transparent 65%), #022AAA`.

**Líneas de temática (zócalo):** Economía `#0088CD` · Energía `#55B3D8` · Industria `#7FCDE5` · Agro `#BFE6EF`.

**Subtítulos (excepción):** caja `#07142B` al 62 %, esquinas 6 px, texto claro.

> Valores del kit piloto (01/12, en `plantillas_premiere/LEEME.txt` y los `.jsx`): texto `#F1F0EC`, cargo `#BFD3E6`, temáticas Energía `#F5EF42`, Agro `#BFE5EE`, Industria `#E8735A`. Quedaron reemplazados por la paleta de arriba; ajustar los MOGRT antes de producción.

## 2. Tipografías
Archivos en `fuentes/` (Google Fonts).

| Uso | Spec |
|---|---|
| Marca del ciclo "ENFOQUES" | Lato Light, mayúsculas, tracking 0,42 em |
| Nombres, citas, títulos | Source Serif 4 Semibold (600) |
| Destacados en cursiva | Source Serif 4 Italic 400 |
| Volantas | Lato Bold 24 px, tracking 0,2 em, `#7FCDE5` |
| Cuerpo / subtítulos | Lato Regular (38 px vertical, 34 px horizontal, interlínea 1,35) |
| Cargo del zócalo | Lato Bold 22 px (vert.) / 20 px (horiz.), MAYÚSCULAS, tracking 200 |
| Presentaciones | h1 Source Serif 4 600 96/1,04 · h2 64/1,08 · cuerpo Lato 30/1,45 · small 24/1,45 |

## 3. Márgenes y posiciones
- **Presentaciones 16:9:** padding 128 px; textos alineados a la izquierda.
- **Zócalo vertical (1080×1920):** x 80, línea 72×4 px en y 1236; nombre Source Serif 62 px 16 px debajo de la línea; cargo 12 px debajo.
- **Zócalo horizontal (1920×1080):** x 88, línea 60×4 px en y 704; nombre 52 px 14 px debajo; cargo 10 px debajo.
- **Subtítulo vertical:** centrado, caja desde y 1448, ancho máx. 800 px, padding 24/14 px. **Horizontal:** caja desde y 916, ancho máx. 1240 px, padding 22/10 px.
- **Carruseles:** 1080×1440 (piloto v5).

## 4. Logo / isologo
- **Isologo "Lente":** dos círculos que se cruzan y forman un ojo; el ojo en `#0088CD`, trazos de 10/310 del ancho, punto central blanco.
- Variantes en `logos/`: sobre oscuro (trazo blanco), sobre blanco (trazo `#022AAA`), sobre fondo azul profundo, firma horizontal (Lente + ENFOQUES) y original.
- **Firma horizontal:** Lente a la izquierda + "ENFOQUES" en Lato Light espaciada; endoso chico en Source Serif Italic: "Un encuentro de Ámbito Conecta".
- **Mosca:** arriba a la derecha; alterna la firma de Enfoques con la "á" de Ámbito (`video_in_out/ENFOQUES_mosca_lente_a_ambito_alpha.mov`, con alfa).
- **Avatar:** Lente sobre círculo `#0088CD` con ojo en `#022AAA`.
- Ámbito aparece solo en apertura y outro (una sola marca de Ámbito por pieza).

## 5. Tipos de pieza y layouts
| Pieza | Descripción |
|---|---|
| Portada / key visual | Mirada nítida en primer plano, resto fuera de foco, nombre del ciclo y logo de Ámbito (`portada/`, 3840×2160) |
| Reel: entrada | 10,4 s: titular + ventana con las 5 miradas + ENFOQUES; termina en fundido a azul |
| Reel: salida | 4,6 s: dos líneas que se encuentran y se abren en ENFOQUES |
| Zócalo "quién habla" | Una vez, 4-6 s: línea de temática que crece desde la izquierda (0,15-0,55 s), nombre y cargo con máscara (hasta 1,05 s); sin rebote ni sonido. Ya no se usa la placa con círculo azul |
| Entrevista horizontal / vertical | Video con zócalo y subtítulos en caja |
| Retrato / cita | Persona en duotono + cita en serif |
| Carruseles (8 modelos) | F1 Papel, F1 Visor (portada MP4 de 12 s en loop), F2 Editorial, F2 Incógnita, F3 Sala oscura, F3 Sala oscura "Lo que dijo", F3 Foto de diario, F3 Foto de diario "Lo que dijo" |
| Slides de presentación | Portada a sangre, idea (texto + imagen), sistema (paleta y tipos), isologos (grilla 3×2), mapa de piezas, movimiento, cierre centrado |

**Movimiento:** curvas ease-out suaves, nada supera el 104 % de escala, sin rebote.

## 6. Contenido de esta carpeta
- `logos/` · `fuentes/` · `plantillas_premiere/` (script MOGRT v1 y v3 + LEEME) · `video_in_out/` · `referencias/` (zócalo y subtítulo) · `carruseles_v5/` (PNG + portada animada) · `portada/`
- `presentacion_fuente/` y `propuesta_visual_fuente/`: HTML fuente de las presentaciones (se ven completas en los links).
- Presentación "Sala oscura": https://claude.ai/artifact/23mPS6texXMZW6tavxvZyL · Propuesta visual: https://claude.ai/artifact/9dmJUfAGxgUZG2zy9sQkEy · Propuesta (doc): https://claude.ai/artifact/RsUEUtovckC9Wm2DeXLKjn
- No incluidos por peso (100-130 MB c/u): pilotos `ENFOQUES_piloto_horizontal_v8.mp4` y `ENFOQUES_piloto_vertical_v10.mp4`, en `CLAUDIO/KIT_ENFOQUES/` de la PC.
- Las miradas de CEOs del intro son referencia: para publicar hacen falta derechos o material propio.
