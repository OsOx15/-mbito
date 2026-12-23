/* Edición directa sobre la placa (General redes y Jueves de CEOs). Lo inyecta contenidos/pagina.py después de ordenar.js.
   - Arrastrar con el mouse cualquier elemento de la placa (foto, texto, logos, comillas) y agrandarlo desde la esquina.
   - Capas: mostrar/ocultar, bloquear, adelante/atrás (foto), reemplazar y quitar, con X, Y y Escala exactos.
   - Deshacer / Rehacer (Ctrl+Z / Ctrl+Y) y «Restablecer diseño» de la placa que está en pantalla.
   La placa se sigue dibujando con el mismo código de cada plantilla: este archivo solo mide dónde quedó cada
   elemento (envolviendo sus funciones de dibujo) y cambia los mismos valores que ya mueven los controles del panel.
   Durante el arrastre no hay transiciones ni reconstrucción del panel: se redibuja una vez por cuadro (rAF) y los
   controles se sincronizan recién al soltar. */
(function () {
  'use strict';
  var D = document, W = window;
  var cv = D.getElementById('cv');
  if (!cv || W.__lienzo) return;
  W.__lienzo = 1;
  var ctx = cv.getContext('2d');
  var TIPO = D.getElementById('pre') ? 'jueves' : 'redes';
  var ICO = function (n, t) { return W.ico ? W.ico(n, t || 15) : ''; };
  var clamp = function (v, a, b) { return Math.max(a, Math.min(b, v)); };
  var r1 = function (v) { return Math.round(v * 10) / 10; };

  /* ================= 1. medir dónde se dibuja cada elemento ================= */
  var PILA = [], CAJAS = {}, ACTUAL = null;
  function marcar(x0, y0, x1, y1) {
    if (!PILA.length || !(x1 > x0) || !(y1 > y0)) return;
    var m = ctx.getTransform(), xs = [], ys = [];
    [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].forEach(function (p) {
      xs.push(m.a * p[0] + m.c * p[1] + m.e); ys.push(m.b * p[0] + m.d * p[1] + m.f);
    });
    var b = [Math.min.apply(0, xs), Math.min.apply(0, ys), Math.max.apply(0, xs), Math.max.apply(0, ys)];
    PILA.forEach(function (t) { t.b = t.b ? union(t.b, b) : b; });
  }
  function union(a, b) { return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])]; }
  function cortar(b, c) { var r = [Math.max(b[0], c[0]), Math.max(b[1], c[1]), Math.min(b[2], c[2]), Math.min(b[3], c[3])]; return r[2] > r[0] && r[3] > r[1] ? r : null; }
  var oFT = ctx.fillText, oDI = ctx.drawImage, oFR = ctx.fillRect, oMT = ctx.measureText;
  ctx.fillText = function (t, x, y) {
    if (PILA.length && t) {
      var m = oMT.call(ctx, String(t));
      marcar(x - (m.actualBoundingBoxLeft || 0), y - (m.actualBoundingBoxAscent || 0), x + (m.actualBoundingBoxRight || m.width), y + (m.actualBoundingBoxDescent || 0));
    }
    return oFT.apply(ctx, arguments);
  };
  ctx.drawImage = function (im) {
    if (PILA.length) {
      var a = arguments, n = a.length, w, h, x, y;
      if (n >= 9) { x = a[5]; y = a[6]; w = a[7]; h = a[8]; }
      else if (n >= 5) { x = a[1]; y = a[2]; w = a[3]; h = a[4]; }
      else { x = a[1]; y = a[2]; w = im.videoWidth || im.width; h = im.videoHeight || im.height; }
      marcar(x, y, x + w, y + h);
    }
    return oDI.apply(ctx, arguments);
  };
  ctx.fillRect = function (x, y, w, h) { if (PILA.length) marcar(x, y, x + w, y + h); return oFR.apply(ctx, arguments); };

  // envuelve una función de dibujo de la plantilla: mide lo que dibuja y permite ocultarla
  function envolver(nombre, id, o) {
    var f = W[nombre];
    if (typeof f !== 'function' || f.__lz) return;
    o = o || {};
    var w = function () {
      var a = arguments;
      if (o.ignorar && o.ignorar(a)) return f.apply(this, a);
      if (oculto(id) && (!o.ocultable || o.ocultable(a))) return o.siOculto ? o.siOculto(a) : undefined;
      var t = { b: null };
      PILA.push(t);
      try { return f.apply(this, a); }
      finally {
        PILA.pop();
        var b = o.caja ? o.caja(a) : t.b;
        if (b && o.recorte) b = o.recorte(a, b);
        if (b) b = cortar(b, [0, 0, cv.width, cv.height]);
        if (b) {
          var c = CAJAS[id] || (CAJAS[id] = { rects: [], u: null, meta: null });
          c.rects.push(b); c.u = c.u ? union(c.u, b) : b;
          if (o.meta) c.meta = o.meta(a, b);
        }
      }
    };
    w.__lz = 1;
    W[nombre] = w;
  }
  // cada dibujo de página empieza con las cajas en blanco (también las miniaturas: la última es la que se ve)
  function envolverPagina(nombre, alEmpezar) {
    var f = W[nombre];
    if (typeof f !== 'function' || f.__lzp) return;
    var w = function () { CAJAS = {}; if (alEmpezar) alEmpezar(arguments); return f.apply(this, arguments); };
    w.__lzp = 1;
    W[nombre] = w;
  }

  /* ================= 2. adaptadores de cada plantilla ================= */
  // Cada elemento: n (nombre), mover(s,dx,dy,o), escalar(s,f,o), lock (candado de la plantilla), campos (X/Y/Escala).
  // s = valores al empezar el arrastre; o = true si es la Diseñadora moviendo un elemento con candado (cambia la plantilla).
  // Una herramienta nueva puede traer su propio adaptador (acasehace.html); Jueves de CEOs y General redes usan los de acá.
  var AD = typeof W.LIENZO_ADAPTADOR === 'function'
    ? W.LIENZO_ADAPTADOR({ envolver: envolver, envolverPagina: envolverPagina, clamp: clamp, r1: r1, plano: plano, asignar: asignar })
    : TIPO === 'jueves' ? adaptadorJueves() : adaptadorRedes();
  var bloqAD = function (id) { return !!(AD.bloq && AD.bloq(id)); }; // elemento fijado por la plantilla (solo si el adaptador lo define)

  function adaptadorJueves() {
    var pag = function () { try { var L = paginas(); return L[clamp(st.page, 0, L.length - 1)]; } catch (e) { return null; } };
    var P = function () { var g = pag(); return g && g.p; };
    // cuerpo (px del lienzo) y ancho de caja de cada texto: los calcula y los guarda la plantilla (tamsDe, fijarTam, anchoDe, fijarAncho)
    var fm = function () { var g = pag(); return g ? g.fmt : '4x5'; };
    var cuerpo = function (t) { return tamsDe(P(), fm())[t] || { px: 0, base: 1 }; };
    var tamTx = function (t) {
      return { get: function () { return r1(cuerpo(t).px); }, set: function (v) { if (!fijarTam(P(), t, v, fm())) aviso('El tamaño lo define la plantilla: sacá el candado de «Tamaños y márgenes» para cambiarlo.'); },
        min: function () { return rangoTam(cuerpo(t).base)[0]; }, max: function () { return rangoTam(cuerpo(t).base)[1]; }, lock: 'estilos' };
    };
    var anchoTx = function (t) { return { get: function () { return anchoDe(P(), t, fm()); }, set: function (v) { fijarAncho(P(), t, v, fm()); } }; };
    var tamFirma = function (k, i, of) { // nombre y cargo guardan un % de su medida de plantilla; se muestra y se edita en px
      var base = function () { return FIRMA_P(fm())[i]; };
      return { get: function () { return r1(base() * of(P()).e / 100); }, set: function (v) { bolsa(P(), k).e = clamp(v / base() * 100, 50, 250); },
        min: function () { return Math.round(base() * 0.5); }, max: function () { return Math.round(base() * 2.5); }, lock: 'estilos' };
    };
    var campoTam = function (t) { return { k: 'Cuerpo (px)', get: t.get, set: t.set, lock: 'estilos' }; };
    var campoAncho = function (t) { return { k: 'Ancho (px)', get: function () { return anchoTx(t).get().an; }, set: anchoTx(t).set, lock: 'estilos' }; };
    var bolsa = function (p, k) { return p ? (p[k] || (p[k] = {})) : {}; };
    envolverPagina('dibujar', function (a) { ACTUAL = a[0] && a[0].p; });
    envolver('ponerFoto', 'foto', {
      ocultable: function () { return true; },
      meta: function (a) { return { p: a[0], k: a[6] || 1 }; },
      recorte: function (a, b) {
        var p = a[0], f = p.foto; if (p.caja === 'libre') return b;
        if (p.caja === 'marco') return cortar(b, a[8] || a[1]);
        if (f && !f.recorte && a[1]) return cortar(b, a[1]);
        if (f && f.recorte && a[5] != null) return cortar(b, [0, 0, 99999, a[5]]);
        return b;
      }
    });
    envolver('bloque', 'marco');
    ['cajasCitaC', 'cajasCita', 'escribir'].forEach(function (n) { envolver(n, 'texto'); });
    envolver('escribirB', 'bajada');
    envolver('nomTxt', 'nombre');
    envolver('carTxt', 'cargo', { siOculto: function (a) { return a[4]; } }); // oculto: la firma sigue midiendo su alto
    envolver('comillas', 'comillas', { caja: function (a) { return [a[1], a[2], a[1] + a[3], a[2] + a[3] * 66 / 83]; } });
    envolver('logoCliente', 'logo_empresa');
    envolver('logoProg', 'logo_programa');
    function oculto(id) { var p = ACTUAL || P(); if (id === 'marco') return !!p && p.bloque === false; return !!(p && p._oc && p._oc[id]); }
    var lpOf2 = function () { return lpOf(); };
    var E = {
      foto: {
        n: 'Foto', ocultar: true, reemplazar: true, quitar: true, orden: true,
        hay: function () { var p = P(); return !!(p && p.foto); },
        ini: function () { var p = P(), c = CAJAS.foto; return { dx: p.dx || 0, dy: p.dy || 0, zoom: p.zoom || 1, k: (c && c.meta && c.meta.k) || 1 }; },
        capa: true,
        // una foto de una pieza de antes (sin caja elegida) quedaba encerrada: al moverla pasa a estar libre
        mover: function (s, dx, dy) { var p = P(); if (p.foto && (p.foto.recorte ? p.caja !== 'marco' : !p.caja && p.fit === 'entera')) p.caja = 'libre'; p.dx = s.dx + dx / s.k; p.dy = s.dy + dy / s.k; },
        escalar: function (s, f) { var p = P(); p.zoom = clamp(s.zoom * f, 0.1, 3); },
        campos: [
          { k: 'X (px)', get: function () { return Math.round(P().dx || 0); }, set: function (v) { P().dx = v; } },
          { k: 'Y (px)', get: function () { return Math.round(P().dy || 0); }, set: function (v) { P().dy = v; } },
          { k: 'Escala (%)', get: function () { return Math.round((P().zoom || 1) * 100); }, set: function (v) { P().zoom = clamp(v, 10, 300) / 100; }, min: 10, max: 300 }
        ]
      },
      texto: {
        n: 'Texto', lock: 'texto_y', editar: true,
        nombre: function () { var p = P(); return { portada: 'Frase', cita: 'Cita', cierre: 'Título' }[p && p.tipo] || 'Texto'; },
        ancho: anchoTx('texto'), tamPlantilla: true,
        estilo: {
          tam: tamTx('texto'),
          b: function () { var p = P(); return p && p.tipo === 'portada' ? { get: function () { return !!P().fb; }, set: function (v) { P().fb = v; } } : null; },
          i: function () { var p = P(); return p && p.tipo === 'portada' ? { get: function () { return !!P().fi; }, set: function (v) { if (v) P().fi = true; else delete P().fi; } } : null; },
          al: { get: function () { return alOf(P()); }, set: function (v) { P().al = v; } },
          cols: function () { var p = P(); return p && p.tipo === 'portada' ? { blanco: ['Blanco', BLA], celeste: ['Celeste', CEL] } : null; },
          col: { get: function () { return P().fcol || 'blanco'; }, set: function (v) { if (v === 'blanco') delete P().fcol; else P().fcol = v; } }
        },
        hay: function () { return true; },
        ini: function () { var p = P(); return { ty: p.ty == null ? CF().ty : p.ty, cty: CF().ty, alRaw: p.al, cal: CF().al, px: cuerpo('texto').px }; },
        mover: function (s, dx, dy, o, cx) {
          var p = P();
          if (o) CF().ty = Math.round(s.cty + dy); else p.ty = Math.round(clamp(s.ty + dy, -400, 400));
          // la x del texto la da la alineación: llevándolo bien a un costado (o al medio), se alinea ahí
          var al = cx != null && Math.abs(dx) > 120 && Math.abs(dx) > 2 * Math.abs(dy) ? (cx < cv.width * 0.38 ? 'izq' : cx > cv.width * 0.62 ? 'der' : 'cen') : null; // solo si el gesto es claramente horizontal
          if (LK('alineacion')) { if (o) CF().al = al || s.cal; } else p.al = al || s.alRaw;
        },
        escalar: function (s, f) { fijarTam(P(), 'texto', s.px * f, fm()); },
        bloqEscala: function () { return LK('estilos') && !PUEDE; },
        campos: [
          { k: 'Y (px)', get: function () { return Math.round(tyOf(P()) - CF().my); }, set: function (v, o) { if (o) CF().ty = v; else P().ty = clamp(v, -400, 400); }, lock: 'texto_y' },
          campoTam(tamTx('texto')), campoAncho('texto')
        ]
      },
      marco: {
        n: 'Cuadro celeste', lock: 'cuadro', ocultar: true, orden: true, capa: true,
        nombre: function () { var p = P(); return p && p.tipo === 'cierre' ? 'Banda celeste' : 'Cuadro celeste'; },
        hay: function () { var p = P(); return !!p && (p.tipo === 'portada' || p.tipo === 'contexto' || p.tipo === 'cierre'); },
        ver: function () { var p = P(); p.bloque = p.bloque === false; },
        movible: function () { var p = P(); return !LK('cuadro') || !!p && p.tipo === 'portada'; }, // la plantilla solo define el de la portada
        fijo: 'El cuadro está bloqueado por Diseño.',
        ini: function () { var p = P(), K = CF().caja; return { x: p.mdx || 0, y: p.mdy || 0, cx: K.dx, cy: K.dy, k: fm() === '9x16' ? 640 / 523 : 1 }; },
        mover: function (s, dx, dy, o) {
          if (o) { CF().caja.dx = Math.round(s.cx + dx / s.k); CF().caja.dy = Math.round(s.cy + dy / s.k); return; }
          var p = P(); p.mdx = Math.round(s.x + dx); p.mdy = Math.round(s.y + dy);
        },
        campos: [
          { k: 'X (px)', get: function () { return marcoDe(P()).x; }, set: function (v, o) { if (o) CF().caja.dx = v; else P().mdx = v; }, lock: 'cuadro' },
          { k: 'Y (px)', get: function () { return marcoDe(P()).y; }, set: function (v, o) { if (o) CF().caja.dy = v; else P().mdy = v; }, lock: 'cuadro' }
        ]
      },
      bajada: null, // se completa abajo: es como «texto», con su propio cuerpo y ancho
      nombre: {
        n: 'Nombre y apellido', ocultar: true,
        hay: function () { var p = P(); return !!(p && p.tipo === 'portada' && ficha().nombre); },
        estilo: {
          tam: tamFirma('fn', 0, fnOf),
          b: function () { return { get: function () { return fnOf(P()).b !== false; }, set: function (v) { bolsa(P(), 'fn').b = v; } }; },
          i: function () { return { get: function () { return !!fnOf(P()).i; }, set: function (v) { bolsa(P(), 'fn').i = v; } }; },
          al: { get: function () { return LK('alineacion') ? alOf(P()) : (fnOf(P()).al || alOf(P())); }, set: function (v) { bolsa(P(), 'fn').al = v; } },
          cols: function () { return { tinta: ['Tinta', TX], azul: ['Azul Ámbito', AZ] }; },
          col: { get: function () { return fnOf(P()).col || 'tinta'; }, set: function (v) { if (v === 'tinta') delete bolsa(P(), 'fn').col; else bolsa(P(), 'fn').col = v; } }
        },
        ini: function () { var o = fnOf(P()); return { dx: o.dx, dy: o.dy, e: o.e }; },
        mover: function (s, dx, dy) { var o = bolsa(P(), 'fn'); o.dx = Math.round(clamp(s.dx + dx, -900, 900)); o.dy = Math.round(clamp(s.dy + dy, -900, 900)); },
        escalar: function (s, f) { bolsa(P(), 'fn').e = Math.round(clamp(s.e * f, 50, 250)); },
        bloqEscala: function () { return LK('estilos') && !PUEDE; },
        campos: [
          { k: 'X (px)', get: function () { return fnOf(P()).dx; }, set: function (v) { bolsa(P(), 'fn').dx = clamp(v, -900, 900); } },
          { k: 'Y (px)', get: function () { return fnOf(P()).dy; }, set: function (v) { bolsa(P(), 'fn').dy = clamp(v, -900, 900); } },
          campoTam(tamFirma('fn', 0, fnOf))
        ]
      },
      cargo: {
        n: 'Cargo / Empresa', ocultar: true,
        hay: function () { var p = P(), f = ficha(); return !!(p && p.tipo === 'portada' && (f.cargo || f.empresa)); },
        estilo: {
          tam: tamFirma('fc', 1, fcOf),
          b: function () { return { get: function () { return fcOf(P()).b === true; }, set: function (v) { bolsa(P(), 'fc').b = v; } }; },
          i: function () { return { get: function () { return !!fcOf(P()).i; }, set: function (v) { bolsa(P(), 'fc').i = v; } }; },
          al: { get: function () { return LK('alineacion') ? alOf(P()) : (fcOf(P()).al || alOf(P())); }, set: function (v) { bolsa(P(), 'fc').al = v; } },
          cols: function () { return { tinta: ['Tinta', TX], azul: ['Azul Ámbito', AZ] }; },
          col: { get: function () { return fcOf(P()).col || 'tinta'; }, set: function (v) { if (v === 'tinta') delete bolsa(P(), 'fc').col; else bolsa(P(), 'fc').col = v; } }
        },
        ini: function () { var o = fcOf(P()); return { dx: o.dx, dy: o.dy, e: o.e }; },
        mover: function (s, dx, dy) { var o = bolsa(P(), 'fc'); o.dx = Math.round(clamp(s.dx + dx, -900, 900)); o.dy = Math.round(clamp(s.dy + dy, -900, 900)); },
        escalar: function (s, f) { bolsa(P(), 'fc').e = Math.round(clamp(s.e * f, 50, 250)); },
        bloqEscala: function () { return LK('estilos') && !PUEDE; },
        campos: [
          { k: 'X (px)', get: function () { return fcOf(P()).dx; }, set: function (v) { bolsa(P(), 'fc').dx = clamp(v, -900, 900); } },
          { k: 'Y (px)', get: function () { return fcOf(P()).dy; }, set: function (v) { bolsa(P(), 'fc').dy = clamp(v, -900, 900); } },
          campoTam(tamFirma('fc', 1, fcOf))
        ]
      },
      comillas: {
        n: 'Comillas', lock: 'comillas', ocultar: true,
        hay: function () { return true; },
        movible: function () { var p = P(); return p && p.tipo === 'portada'; },
        ini: function () { var p = P(); return { sx: p.csx || 0, sy: p.csy || 0, csx: CF().com.sx, csy: CF().com.sy, ce: CF().com.e }; },
        mover: function (s, dx, dy, o, cx, x0) {
          var p = P(), lado = x0 < cv.width / 2 ? -1 : 1; // la izquierda se abre hacia la izquierda; la derecha, hacia la derecha
          if (o) { CF().com.sx = Math.round(clamp(s.csx + lado * dx, -80, 200)); CF().com.sy = Math.round(clamp(s.csy + dy, -150, 150)); }
          else { p.csx = Math.round(clamp(s.sx + lado * dx, -80, 200)); p.csy = Math.round(clamp(s.sy + dy, -150, 150)); }
        },
        escalar: function (s, f, o) { if (o) CF().com.e = Math.round(clamp(s.ce * f, 50, 200)); },
        bloqEscala: function () { return !PUEDE; },
        campos: [
          { k: 'Separación (px)', get: function () { return P().csx || 0; }, set: function (v) { P().csx = clamp(v, -80, 200); } },
          { k: 'Vertical (px)', get: function () { return P().csy || 0; }, set: function (v) { P().csy = clamp(v, -150, 150); } }
        ]
      },
      logo_empresa: {
        n: 'Logo de la empresa', lock: 'logo_empresa', ocultar: true, reemplazar: true, quitar: true,
        hay: function () { return !!st.logo; },
        ini: function () { var L = leOf(); return { x: L.x, y: L.y, e: L.e }; },
        mover: function (s, dx, dy, o) {
          var L = o ? CF().logoEmp : st.logoL;
          L.x = r1(clamp(s.x + dx / cv.width * 100, 0, 100)); L.y = r1(clamp(s.y + dy / cv.height * 100, 0, 100));
          if (o) Object.assign(st.logoL, CF().logoEmp); else { st.logoL.on = true; st.lpTocado = true; }
        },
        escalar: function (s, f, o) { var L = o ? CF().logoEmp : st.logoL; L.e = Math.round(clamp(s.e * f, 20, 300)); if (o) Object.assign(st.logoL, CF().logoEmp); },
        campos: [
          { k: 'X (%)', get: function () { return leOf().x; }, set: function (v, o) { (o ? CF().logoEmp : st.logoL).x = clamp(v, 0, 100); }, min: 0, max: 100 },
          { k: 'Y (%)', get: function () { return leOf().y; }, set: function (v, o) { (o ? CF().logoEmp : st.logoL).y = clamp(v, 0, 100); }, min: 0, max: 100 },
          { k: 'Escala (%)', get: function () { return leOf().e; }, set: function (v, o) { (o ? CF().logoEmp : st.logoL).e = clamp(v, 20, 300); }, min: 20, max: 300 }
        ]
      },
      logo_programa: {
        n: 'Logo del programa', lock: 'logo_programa', marca: true,
        hay: function () { return true; },
        ini: function () { var L = lpOf2(); return { dx: L.dx, dy: L.dy, e: L.e }; },
        mover: function (s, dx, dy, o) {
          var L = o ? CF().logoProg : (st.lp = Object.assign({}, lpOf2()));
          L.dx = Math.round(clamp(s.dx + dx, -300, 700)); L.dy = Math.round(clamp(s.dy + dy, -60, 700));
        },
        escalar: function (s, f, o) { var L = o ? CF().logoProg : (st.lp = Object.assign({}, lpOf2())); L.e = Math.round(clamp(s.e * f, 50, 200)); },
        campos: [
          { k: 'X (px)', get: function () { return lpOf2().dx; }, set: function (v, o) { var L = o ? CF().logoProg : (st.lp = Object.assign({}, lpOf2())); L.dx = clamp(v, -300, 700); } },
          { k: 'Y (px)', get: function () { return lpOf2().dy; }, set: function (v, o) { var L = o ? CF().logoProg : (st.lp = Object.assign({}, lpOf2())); L.dy = clamp(v, -60, 700); } },
          { k: 'Escala (%)', get: function () { return lpOf2().e; }, set: function (v, o) { var L = o ? CF().logoProg : (st.lp = Object.assign({}, lpOf2())); L.e = clamp(v, 50, 200); }, min: 50, max: 200 }
        ]
      }
    };
    E.bajada = {
      n: 'Texto secundario', lock: 'texto_y', editar: true, tamPlantilla: true, ancho: anchoTx('bajada'),
      nombre: function () { var p = P(); return p && p.tipo === 'cierre' ? 'Bajada' : 'Texto secundario'; },
      hay: function () { var p = P(); return !!(p && (p.tipo === 'cita' || p.tipo === 'cierre') && p.texto); },
      estilo: { tam: tamTx('bajada'), b: function () { return null; }, i: function () { return null; }, al: E.texto.estilo.al },
      ini: function () { var s = E.texto.ini(); s.px = cuerpo('bajada').px; return s; },
      mover: E.texto.mover, // la cita y su texto se mueven juntos
      escalar: function (s, f) { fijarTam(P(), 'bajada', s.px * f, fm()); },
      bloqEscala: E.texto.bloqEscala,
      campos: [E.texto.campos[0], campoTam(tamTx('bajada')), campoAncho('bajada')]
    };
    return {
      E: E, oculto: oculto, P: P,
      clave: function () { return P() || null; },
      orden: function () { var p = P(); var o = ['logo_empresa', 'logo_programa', 'nombre', 'cargo', 'comillas', 'bajada', 'texto'], n = p ? nivelFoto(p) : 1; return n === 2 ? ['foto'].concat(o, 'marco') : o.concat(n === 0 ? ['marco', 'foto'] : ['foto', 'marco']); },
      bolsa: function (k) { return bolsa(P(), k); },
      fijas: function () { // capas de la plantilla que solo se prenden y apagan (ya existían como casillas en la placa)
        var p = P(); if (!p || p.tipo === 'cita') return [];
        var trama = { n: 'Trama de fondo', on: p.trama !== false, set: function (v) { p.trama = v; } };
        if (p.tipo === 'video') return [trama];
        return [trama]; // el cuadro celeste es un elemento más: se mueve, se ordena y se oculta
      },
      // orden: la foto tiene tres lugares (detrás del cuadro, entre el cuadro y los textos, delante de todo); el cuadro, dos
      nivel: function (id) { var n = nivelFoto(P()); return id === 'marco' ? (n === 0 ? 1 : 0) : n; },
      tope: function (id) { return id === 'marco' ? 1 : 2; },
      piso: function (id) { return id === 'foto' && !E.marco.hay() ? 1 : 0; },
      subir: function (id, d) {
        var p = P(), n = clamp(this.nivel(id) + d, this.piso(id), this.tope(id));
        ponerNivel(p, id === 'marco' ? (n ? 0 : 1) : n);
        if (nivelFoto(p) === 0 && p.foto && p.caja === 'marco' && p.bloque !== false) aviso('El cuadro tapa la foto porque está recortada a él: apagá «Recortar al marco» para que se vea.');
      },
      recorte: { get: function () { return recortada(P()); }, set: function (v) { P().caja = v ? 'marco' : 'libre'; } },
      dibujarRapido: function () { draw(); },
      sincronizar: function (oficial) { if (oficial && PUEDE) estudioUI(); ui(); logoUI(); draw(); },
      editarTexto: function (id) {
        var cards = D.querySelectorAll('#pages .pg'), c = D.querySelector('#pages .pg.on') || cards[clamp(st.page, 0, cards.length - 1)] || cards[0];
        var t = c && ((id === 'bajada' && c.querySelector('textarea[data-f="texto"]')) || c.querySelector('textarea[data-f]')); abrirGrupo(t); return t;
      },
      reemplazar: function (id, f) {
        if (id === 'logo_empresa') return leerArchivo(f).then(prepararFoto).then(function (im) { if (im) { st.logo = im; ui(); draw(); } });
        var p = P(); if (!p) return;
        var keep = []; // el encuadre se conserva en cada formato
        cadaFormato(p, function (x) { keep.push([x, { zoom: x.zoom, dx: x.dx, dy: x.dy, fit: x.fit, caja: x.caja }]); });
        return Promise.resolve(subirFoto(p, f)).then(function () { if (!/^video\//.test(f.type) && p.foto) { keep.forEach(function (x) { Object.assign(x[0], x[1]); }); ui(); draw(); } });
      },
      aceptar: function (id) { var p = P(); return id === 'foto' ? (p && p.tipo === 'video' ? 'video/*' : 'image/*,video/*') : 'image/*'; },
      quitar: function (id) {
        if (id === 'logo_empresa') { D.getElementById('logoClear').click(); return; }
        var p = P(); if (!p) return; try { genReset(p); } catch (e) {} p.fotoOrig = null; p.foto = null; ui(); draw();
      },
      restablecer: function () {
        var p = P(); if (!p) return;
        ['ty', 'al', 'csx', 'csy', '_oc', 'fotoArriba', 'marcoArriba', 'mdx', 'mdy', 'fn', 'fc', 'fb', 'fi', 'fcol', 'cpx', 'cpy', 'tamT', 'tamB', 'anT', 'anB'].forEach(function (k) { delete p[k]; });
        if (p.fit === 'entera' && p.foto && !p.foto.video) p.caja = 'libre'; else delete p.caja; // como recién subida
        p.zoom = 1; p.dx = 0; p.dy = 0; p.escala = 1;
        st.lp = null; st.lpTocado = false; st.logoL = Object.assign({}, CF().logoEmp, { on: true });
      },
      // lo que se guarda para deshacer: el estado de la herramienta + la ficha del entrevistado
      estado: function () { return { st: plano(st, { gen: 1 }), dom: valoresDom(), cfg: PUEDE ? plano(CFG) : null }; },
      aplicar: function (e) {
        asignar(st, plano(e.st));
        if (e.cfg && PUEDE) CFG = plano(e.cfg);
        ponerDom(e.dom);
        ui(); logoUI(); if (PUEDE) estudioUI(); draw();
      }
    };
  }

  function adaptadorRedes() {
    var main = function (a) { var o = a[4] || {}; return o.img === undefined && o.fy == null; };
    var P = function () { return st; };
    envolverPagina('draw');
    envolver('photo', 'foto', {
      ignorar: function (a) { return !main(a); },
      meta: function (a) { return { x: a[0], y: a[1], w: a[2], h: a[3] }; },
      recorte: function (a, b) { return st.caja === 'libre' ? b : cortar(b, [a[0], a[1], a[0] + a[2], a[1] + a[3]]); }
    });
    envolver('headline', 'texto');
    envolver('logoAmb', 'logo');
    function oculto(id) { return !!(st._oc && st._oc[id]); }
    var v = function (id) { return +D.getElementById(id).value; };
    var pon = function (id, x) { D.getElementById(id).value = String(Math.round(x)); };
    var E = {
      foto: {
        n: 'Foto', ocultar: true, reemplazar: true, quitar: true,
        hay: function () { return typeof photoImg !== 'undefined' && !!photoImg; },
        ini: function () { var c = CAJAS.foto, m = (c && c.meta) || { w: cv.width, h: cv.height }; return { x: v('phX'), y: v('phY'), z: v('phZ'), w: m.w, h: m.h }; },
        mover: function (s, dx, dy) { pon('phX', clamp(s.x + dx / s.w * 100, -100, 200)); pon('phY', clamp(s.y + dy / s.h * 100, -100, 200)); },
        escalar: function (s, f) { pon('phZ', clamp(s.z * f, 10, 300)); },
        campos: [
          { k: 'X (%)', get: function () { return v('phX'); }, set: function (x) { pon('phX', clamp(x, -100, 200)); }, min: -100, max: 200 },
          { k: 'Y (%)', get: function () { return v('phY'); }, set: function (x) { pon('phY', clamp(x, -100, 200)); }, min: -100, max: 200 },
          { k: 'Escala (%)', get: function () { return v('phZ'); }, set: function (x) { pon('phZ', clamp(x, 10, 300)); }, min: 10, max: 300 }
        ]
      },
      texto: {
        n: 'Titular', lock: 'texto_y', editar: true,
        hay: function () { return true; },
        ini: function () { return { ty: AJ('ty'), cty: CFG.ty, alRaw: st.aj.al, cal: CFG.al, tit: AJ('tit'), ctit: CFG.tit }; },
        mover: function (s, dx, dy, o, cx) {
          if (o) CFG.ty = Math.round(s.cty + dy); else st.aj.ty = Math.round(clamp(s.ty + dy, -400, 400));
          var al = cx != null && Math.abs(dx) > 120 && Math.abs(dx) > 2 * Math.abs(dy) ? (cx < cv.width * 0.38 ? 'izq' : cx > cv.width * 0.62 ? 'der' : 'cen') : null; // solo si el gesto es claramente horizontal
          if (LK('alineacion')) { if (o) CFG.al = al || s.cal; } else if (al) st.aj.al = al; else if (s.alRaw == null) delete st.aj.al; else st.aj.al = s.alRaw;
        },
        escalar: function (s, f, o) { if (LK('estilos')) { if (o) CFG.tit = Math.round(clamp(s.ctit * f, 70, 140)); return; } st.aj.tit = Math.round(clamp(s.tit * f, 70, 140)); },
        bloqEscala: function () { return LK('estilos') && !PUEDE; },
        campos: [
          { k: 'Y (px)', get: function () { return AJ('ty'); }, set: function (x, o) { if (o) CFG.ty = x; else st.aj.ty = clamp(x, -400, 400); }, lock: 'texto_y' },
          { k: 'Tamaño (%)', get: function () { return AJ('tit'); }, set: function (x, o) { if (LK('estilos')) { if (o) CFG.tit = clamp(x, 70, 140); } else st.aj.tit = clamp(x, 70, 140); }, lock: 'estilos', min: 70, max: 140 }
        ]
      },
      logo: {
        n: 'Logo de Ámbito', lock: 'logo_programa', marca: true,
        hay: function () { return true; },
        ini: function () { var L = AJ('logo'); return { dx: L.dx, dy: L.dy, e: L.e }; },
        mover: function (s, dx, dy, o) { var L = o ? CFG.logo : (st.aj.logo = Object.assign({}, AJ('logo'))); L.dx = Math.round(clamp(s.dx + dx, -50, 800)); L.dy = Math.round(clamp(s.dy + dy, -1200, 40)); },
        escalar: function (s, f, o) { var L = o ? CFG.logo : (st.aj.logo = Object.assign({}, AJ('logo'))); L.e = Math.round(clamp(s.e * f, 50, 200)); },
        campos: [
          { k: 'X (px)', get: function () { return AJ('logo').dx; }, set: function (x, o) { var L = o ? CFG.logo : (st.aj.logo = Object.assign({}, AJ('logo'))); L.dx = clamp(x, -50, 800); } },
          { k: 'Y (px)', get: function () { return AJ('logo').dy; }, set: function (x, o) { var L = o ? CFG.logo : (st.aj.logo = Object.assign({}, AJ('logo'))); L.dy = clamp(x, -1200, 40); } },
          { k: 'Escala (%)', get: function () { return AJ('logo').e; }, set: function (x, o) { var L = o ? CFG.logo : (st.aj.logo = Object.assign({}, AJ('logo'))); L.e = clamp(x, 50, 200); }, min: 50, max: 200 }
        ]
      }
    };
    // al reemplazar la foto se conservan la escala, la posición y el ajuste que ya tenía
    var conservar = false, fr = W.fotoReset;
    if (typeof fr === 'function') W.fotoReset = function (fit) { if (conservar) { conservar = false; fotoUI(); return; } return fr.apply(this, arguments); };
    return {
      E: E, oculto: oculto, P: P,
      clave: function () { return st.fmt + ':' + st.sec + ':' + st.page; },
      orden: function () { return ['logo', 'texto', 'foto']; },
      bolsa: function (k) { return st[k] || (st[k] = {}); },
      fijas: function () { return []; },
      dibujarRapido: function () { draw(undefined, st.page); },
      sincronizar: function (oficial) { if (oficial && PUEDE) estudioUI(); fotoUI(); ajUI(); draw(); },
      editarTexto: function () { var t = D.getElementById('tit'); abrirGrupo(t); return t; },
      reemplazar: function (id, f) { if (typeof photoImg !== 'undefined' && photoImg) conservar = true; cargarFoto(f); },
      aceptar: function () { return 'image/*'; },
      quitar: function () { D.getElementById('phClear').click(); },
      restablecer: function () { st.aj = {}; delete st._oc; conservar = false; fotoReset(); },
      estado: function () { return { st: plano(st), dom: valoresDom(), foto: typeof photoImg !== 'undefined' ? photoImg : null, cfg: PUEDE ? plano(CFG) : null }; },
      aplicar: function (e) {
        asignar(st, plano(e.st));
        if (e.cfg && PUEDE) CFG = plano(e.cfg);
        try { photoImg = e.foto; } catch (er) {}
        ponerDom(e.dom);
        ui(); fotoUI(); ajUI(); if (PUEDE) estudioUI(); draw();
      }
    };
  }
  function oculto(id) { return AD && AD.oculto(id); }
  // nombres que cambian según la placa (p. ej. «Frase» en la portada, «Texto» en las demás)
  Object.keys(AD.E).forEach(function (id) { var e = AD.E[id]; if (e.nombre) Object.defineProperty(e, 'n', { get: e.nombre, configurable: true }); });

  /* ================= 3. copias del estado (deshacer / rehacer) ================= */
  // Copia profunda de objetos y listas comunes; las imágenes, videos y lienzos quedan por referencia (no se duplican).
  function plano(o, saltear) {
    if (Array.isArray(o)) return o.map(function (x) { return plano(x, saltear); });
    if (o && typeof o === 'object' && Object.getPrototypeOf(o) === Object.prototype) {
      var r = {}; for (var k in o) if (!(saltear && saltear[k])) r[k] = plano(o[k], saltear); return r;
    }
    return o;
  }
  function asignar(dest, src) { Object.keys(dest).forEach(function (k) { if (!(k in src) && k !== 'gen') delete dest[k]; }); Object.keys(src).forEach(function (k) { dest[k] = src[k]; }); }
  function controles() {
    return Array.prototype.filter.call(D.querySelectorAll('.pan input[id],.pan textarea[id],.pan select[id]'), function (el) {
      return el.type !== 'file' && !el.closest('#estudioB') && !el.closest('.lz-capas');
    });
  }
  function valoresDom() { var o = {}; controles().forEach(function (el) { o[el.id] = el.type === 'checkbox' || el.type === 'radio' ? el.checked : el.value; }); return o; }
  function ponerDom(o) { controles().forEach(function (el) { if (!(el.id in o)) return; if (el.type === 'checkbox' || el.type === 'radio') el.checked = o[el.id]; else el.value = o[el.id]; }); }
  var IDS = new WeakMap(), nId = 0;
  function firma(e) {
    return JSON.stringify(e, function (k, x) {
      if (x && typeof x === 'object' && !Array.isArray(x) && Object.getPrototypeOf(x) !== Object.prototype) { if (!IDS.has(x)) IDS.set(x, ++nId); return '#' + IDS.get(x); }
      if (typeof x === 'string' && x.length > 400) return 'S' + x.length + x.slice(0, 40) + x.slice(-40);
      return x;
    });
  }
  var HIST = [], IDX = -1, ULT = '', tReg = 0;
  function registrar() {
    clearTimeout(tReg); tReg = 0;
    var e; try { e = AD.estado(); } catch (er) { return; }
    var f = firma(e); if (f === ULT) return;
    HIST = HIST.slice(0, IDX + 1); HIST.push(e);
    if (HIST.length > 80) HIST.shift();
    IDX = HIST.length - 1; ULT = f; botones();
  }
  function programar() { clearTimeout(tReg); tReg = setTimeout(registrar, 350); botones(); }
  function irA(i) {
    if (tReg) registrar();
    if (i < 0 || i >= HIST.length || i === IDX) return;
    IDX = i;
    try { AD.aplicar(HIST[i]); } catch (er) { console.warn('lienzo: no se pudo volver', er); }
    ULT = firma(AD.estado()); clearTimeout(tReg); tReg = 0;
    if (SEL && !(AD.E[SEL].hay() && CAJAS[SEL])) SEL = null;
    botones(); pintar(); capas(true);
  }
  var deshacer = function () { irA(IDX - 1); }, rehacer = function () { irA(IDX + 1); };

  /* ================= 4. selección, arrastre y teclado ================= */
  var SEL = null, HOV = null, ARR = null, raf = 0, ultimo = null;
  var lk = function (id) { var e = AD.E[id]; return !!(e && e.lock && LK(e.lock)); }; // candado de la plantilla (Estudio)
  var lkLocal = function (id) { return !!AD.bolsa('_lk')[id]; };                         // «Bloquear» de la capa
  var movible = function (id) { var e = AD.E[id]; return !!e && (!e.movible || e.movible()) && !lkLocal(id) && (!lk(id) || PUEDE); };
  var oficial = function (id) { return lk(id) && PUEDE; };
  function aLienzo(ev) { var r = cv.getBoundingClientRect(); return { x: (ev.clientX - r.left) * cv.width / r.width, y: (ev.clientY - r.top) * cv.height / r.height, k: cv.width / r.width }; }
  function dentro(b, p, m) { return p.x >= b[0] - m && p.x <= b[2] + m && p.y >= b[1] - m && p.y <= b[3] + m; }
  function tocar(p) {
    var orden = AD.orden(), m = 6 * (cv.width / cv.getBoundingClientRect().width);
    for (var i = 0; i < orden.length; i++) {
      var id = orden[i], c = CAJAS[id];
      if (!c || !AD.E[id] || !AD.E[id].hay()) continue;
      for (var j = 0; j < c.rects.length; j++) if (dentro(c.rects[j], p, m)) return id;
    }
    return null;
  }
  function seleccionar(id) { if (SEL === id) return; SEL = id; pintar(); capas(true); }
  window.elegirEnLienzo = function (id) { if (AD.E[id] && AD.E[id].hay()) { SEL = null; seleccionar(id); } }; // la foto recién insertada queda elegida, lista para arrastrar
  function aviso(t) {
    var a = D.querySelector('.lz-aviso'); if (!a) return;
    a.textContent = t; a.classList.add('ver'); clearTimeout(a._t); a._t = setTimeout(function () { a.classList.remove('ver'); }, 2600);
  }
  function aplicarCuadro() {
    raf = 0; if (!ARR || !ultimo) return;
    var dx = ultimo.x - ARR.p0.x, dy = ultimo.y - ARR.p0.y;
    if (ARR.eje) { if (Math.abs(dx) > Math.abs(dy)) dy = 0; else dx = 0; }
    var e = AD.E[ARR.id], o = oficial(ARR.id);
    if (ARR.modo === 'ancho') { e.ancho.set(ARR.a.an + dx * ARR.a.k); }
    else if (ARR.modo === 'escala') {
      var c = ARR.centro, d0 = Math.hypot(ARR.p0.x - c[0], ARR.p0.y - c[1]) || 1, d1 = Math.hypot(ultimo.x - c[0], ultimo.y - c[1]);
      e.escalar(ARR.s, Math.max(0.05, d1 / d0), o);
    } else e.mover(ARR.s, dx, dy, o, ARR.cx0 != null ? ARR.cx0 + dx : null, ARR.p0.x);
    ARR.movio = true;
    AD.dibujarRapido(); pintar();
  }
  function empezar(ev, id, modo) {
    var e = AD.E[id];
    if (modo === 'ancho' ? lkLocal(id) : !movible(id)) {
      seleccionar(id);
      aviso(lkLocal(id) ? 'Está bloqueado: tocá el candado para moverlo o cambiarlo.' : e && e.fijo && lk(id) ? e.fijo : e && e.movible && !e.movible() ? 'En esta placa las comillas quedan fijas.' : 'Bloqueado por Diseño: lo define la plantilla oficial.');
      return;
    }
    if (modo !== 'mover' && e.bloqEscala && e.bloqEscala()) { aviso('El tamaño está bloqueado por Diseño.'); return; }
    var p = aLienzo(ev), c = CAJAS[id] && CAJAS[id].u;
    ARR = { id: id, modo: modo, p0: p, s: e.ini(), a: modo === 'ancho' ? e.ancho.get() : null, movio: false,
      of: modo === 'ancho' ? false : modo === 'escala' && e.tamPlantilla ? LK('estilos') && PUEDE : oficial(id), pid: ev.pointerId, eje: false,
      centro: c ? [(c[0] + c[2]) / 2, (c[1] + c[3]) / 2] : [p.x, p.y], cx0: c ? (c[0] + c[2]) / 2 : null };
    try { ev.target.setPointerCapture(ev.pointerId); } catch (er) {}
    D.documentElement.classList.add('lz-arrastrando');
    seleccionar(id);
    ev.preventDefault();
  }
  function terminar() {
    if (!ARR) return;
    var a = ARR; ARR = null; ultimo = null;
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    D.documentElement.classList.remove('lz-arrastrando');
    if (a.movio) { AD.sincronizar(a.of); programar(); if (a.of) aviso('Cambiaste la plantilla oficial: se aplica a todos recién con «Guardar Plantilla Oficial».'); }
    pintar(); capas(false);
  }
  cv.addEventListener('pointerdown', function (ev) {
    if (ev.button !== 0) return;
    var pt = aLienzo(ev), id = tocar(pt), par = { foto: 1, marco: 1 };
    if (SEL !== id && par[SEL] && par[id] && CAJAS[SEL] && CAJAS[SEL].rects.some(function (b) { return dentro(b, pt, 0); })) id = SEL; // foto y cuadro superpuestos: se arrastra el que está elegido
    try { cv.focus({ preventScroll: true }); } catch (er) {}
    if (!id) { if (SEL) { SEL = null; pintar(); capas(true); } return; }
    empezar(ev, id, 'mover');
  });
  function mover(ev) {
    if (ARR && ev.pointerId === ARR.pid) {
      ultimo = aLienzo(ev); ARR.eje = ev.shiftKey;
      if (!raf) raf = requestAnimationFrame(aplicarCuadro);
      return;
    }
    if (ev.target !== cv) return;
    var h = tocar(aLienzo(ev));
    cv.style.cursor = h ? (movible(h) ? 'move' : 'not-allowed') : '';
    if (h !== HOV) { HOV = h; pintar(); }
  }
  D.addEventListener('pointermove', mover);
  D.addEventListener('pointerup', terminar);
  D.addEventListener('pointercancel', terminar);
  cv.addEventListener('pointerleave', function () { if (!ARR && HOV) { HOV = null; cv.style.cursor = ''; pintar(); } });
  cv.addEventListener('lostpointercapture', terminar);
  cv.addEventListener('dblclick', function (ev) {
    var id = tocar(aLienzo(ev)); if (!id) return;
    var e = AD.E[id];
    if (e.editar) { var t = AD.editarTexto(id); if (t) { t.scrollIntoView({ block: 'center' }); t.focus(); try { t.setSelectionRange(t.value.length, t.value.length); } catch (er) {} } }
    else if (e.reemplazar) elegirArchivo(id);
  });
  cv.setAttribute('tabindex', '0');
  cv.setAttribute('aria-label', 'Placa: tocá un elemento para seleccionarlo y arrastralo para moverlo. Flechas: 1 px; Mayús + flechas: 10 px.');

  var esCampo = function (el) { return el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) && !(el.type === 'range' || el.type === 'checkbox' || el.type === 'radio' || el.type === 'button'); };
  D.addEventListener('keydown', function (ev) {
    var mod = ev.ctrlKey || ev.metaKey, k = ev.key;
    if (mod && !ev.altKey && (k === 'z' || k === 'Z' || k === 'y' || k === 'Y')) {
      if (esCampo(ev.target) && !ev.target.closest('.lz-capas')) return; // dentro de un texto, el deshacer del navegador
      ev.preventDefault();
      if ((k === 'z' || k === 'Z') && !ev.shiftKey) deshacer(); else rehacer();
      return;
    }
    if (esCampo(ev.target) || mod || ev.altKey || !SEL) return;
    if (k === 'Escape') { SEL = null; pintar(); capas(true); return; }
    var paso = ev.shiftKey ? 10 : 1, dx = 0, dy = 0;
    if (k === 'ArrowLeft') dx = -paso; else if (k === 'ArrowRight') dx = paso; else if (k === 'ArrowUp') dy = -paso; else if (k === 'ArrowDown') dy = paso;
    var esc = k === '+' || k === '=' ? 1.05 : k === '-' ? 1 / 1.05 : 0;
    if (!dx && !dy && !esc) return;
    if (ev.target !== cv && ev.target !== D.body && !ev.target.closest('.lz-capas,.mid')) return;
    ev.preventDefault();
    var e = AD.E[SEL];
    if (!movible(SEL)) { aviso('Bloqueado: no se puede mover.'); return; }
    if (esc && e.bloqEscala && e.bloqEscala()) return;
    var o = oficial(SEL);
    if (esc) e.escalar(e.ini(), esc, o); else e.mover(e.ini(), dx, dy, o, null, (CAJAS[SEL] && CAJAS[SEL].u[0]) || 0);
    AD.dibujarRapido(); pintar(); clearTimeout(mover._t); mover._t = setTimeout(function () { AD.sincronizar(o); pintar(); capas(false); }, 300);
    programar();
  });

  /* ================= 5. capa visual sobre la placa ================= */
  var box = cv.parentElement, capa = D.createElement('div');
  capa.className = 'lz-capa';
  capa.innerHTML = '<div class="lz-hov"></div><div class="lz-sel"><span class="lz-et"></span><i class="lz-h" title="Arrastrá para agrandar o achicar"></i><i class="lz-w" title="Arrastrá para ensanchar o achicar la caja de texto"></i></div><div class="lz-aviso" role="status" aria-live="polite"></div>';
  box.appendChild(capa);
  var eHov = capa.querySelector('.lz-hov'), eSel = capa.querySelector('.lz-sel'), eEt = capa.querySelector('.lz-et'), eH = capa.querySelector('.lz-h'), eW = capa.querySelector('.lz-w');
  /* barra de estilo al tocar un texto (estilo Canva): tamaño − / + / número, negrita, alineación, color y candado */
  var eTb = D.createElement('div');
  eTb.className = 'lz-tb'; eTb.setAttribute('role', 'toolbar'); eTb.setAttribute('aria-label', 'Estilo del texto');
  capa.appendChild(eTb);
  var firmaTb = '';
  var val = function (x) { return typeof x === 'function' ? x() : x; };
  function estiloDe(id) { var e = AD.E[id]; return e && e.estilo; }
  function bloqEstilo(id) { return lkLocal(id) || bloqAD(id) || (LK('estilos') && !PUEDE); }
  function bloqAl(id) { return lkLocal(id) || bloqAD(id) || (LK('alineacion') && !PUEDE); }
  // ---- Negrita e itálica (estilo Canva) ----
  // Con una parte del texto seleccionada en el panel, B / I cambian solo esa parte (marcas **, * y *** en el texto).
  // Sin selección: la frase de portada, el nombre y el cargo cambian todo el bloque; el resto de las placas, todo el campo.
  var SELTX = null; // lo último seleccionado en un campo del panel: {el, s, e}
  function camposDe(id) {
    var d = W.document, c;
    if (id === 'nombre') return [d.getElementById('fNom')].filter(Boolean);
    if (id === 'cargo') return [d.getElementById('fCar'), d.getElementById('fEmp')].filter(Boolean);
    if (id === 'texto' || id === 'bajada') { // «texto» es la cita, frase o título (en contexto, el párrafo); «bajada», el texto secundario
      c = d.querySelector('#pages .pg.on') || d.querySelector('#pages .pg'); if (!c) return [];
      var cita = c.querySelector('textarea[data-f="cita"]'), tx = c.querySelector('textarea[data-f="texto"]');
      return [id === 'bajada' ? cita && tx : cita || tx].filter(Boolean);
    }
    return [];
  }
  function selDe(id) { return SELTX && SELTX.e > SELTX.s && SELTX.el.isConnected && camposDe(id).indexOf(SELTX.el) >= 0 ? SELTX : null; }
  // el texto como letras con su formato (n: negrita, it: itálica); k es la posición en el campo
  function modelo(v) {
    var m = typeof W.marcasFmt === 'function' ? W.marcasFmt(v) : v, ch = [], n = false, it = false, i = 0;
    while (i < m.length) {
      var c = m.charAt(i);
      if (c === '\uE003') { n = !n; it = !it; i += 3; continue; }
      if (c === '\uE002') { n = !n; i += 2; continue; }
      if (c === '\uE001') { it = !it; i += 1; continue; }
      ch.push({ c: v.charAt(i), k: i, n: n, it: it }); i++;
    }
    return ch;
  }
  // de vuelta a texto con marcas; cada letra guarda su nueva posición (o) para volver a seleccionarla
  function armar(ch) {
    var out = '', i = 0, esp = function (x) { return /\s/.test(x.c); };
    while (i < ch.length) {
      var a = ch[i];
      if (esp(a) || (!a.n && !a.it)) { a.o = out.length; out += a.c; i++; continue; }
      var j = i; while (j < ch.length && ch[j].n === a.n && ch[j].it === a.it && ch[j].c !== '\n') j++;
      var k = j; while (k > i && esp(ch[k - 1])) k--;
      var mk = a.n && a.it ? '***' : a.n ? '**' : '*';
      out += mk; for (var q = i; q < k; q++) { ch[q].o = out.length; out += ch[q].c; } out += mk;
      for (q = k; q < j; q++) { ch[q].o = out.length; out += ch[q].c; }
      i = j;
    }
    return out;
  }
  function letras(el, s, e) { return modelo(el.value).filter(function (x) { return x.k >= s && x.k < e; }); }
  function todas(ch, k) { var v = ch.filter(function (x) { return /\S/.test(x.c); }); return v.length > 0 && v.every(function (x) { return x[k]; }); }
  function marcarCampo(el, s, e, k) {
    var ch = modelo(el.value), sel = ch.filter(function (x) { return x.k >= s && x.k < e; });
    if (!sel.length) return;
    var on = !todas(sel, k); sel.forEach(function (x) { x[k] = on; });
    el.value = armar(ch); el.dispatchEvent(new Event('input', { bubbles: true }));
    var a = sel[0].o, b = sel[sel.length - 1].o + 1;
    try { el.setSelectionRange(a, b); } catch (er) { }
    if (SELTX && SELTX.el === el) { SELTX.s = a; SELTX.e = b; }
    programar();
  }
  function prop(id, k) { var es = estiloDe(id); return es && val(es[k === 'n' ? 'b' : 'i']); }
  function campoBase(id) { var c = camposDe(id); return (SELTX && c.indexOf(SELTX.el) >= 0 && SELTX.el) || c.filter(function (x) { return x.value.trim(); })[0] || c[0]; }
  function fmtOn(id, k) {
    var sx = selDe(id), pr; if (sx) return todas(letras(sx.el, sx.s, sx.e), k);
    if ((pr = prop(id, k))) return !!pr.get();
    var el = campoBase(id); return !!el && todas(modelo(el.value), k);
  }
  function fmtCambiar(id, k) {
    var sx = selDe(id), pr;
    if (sx) { marcarCampo(sx.el, sx.s, sx.e, k); return; }
    if ((pr = prop(id, k))) { cambiarEstilo(function () { pr.set(!pr.get()); }); return; }
    var el = campoBase(id); if (el) marcarCampo(el, 0, el.value.length, k);
  }
  var pSel = 0;
  W.document.addEventListener('selectionchange', function () {
    var el = W.document.activeElement; if (!el || !/^(TEXTAREA|INPUT)$/.test(el.tagName)) return;
    var id = ['texto', 'bajada', 'nombre', 'cargo'].filter(function (x) { return AD.E[x] && camposDe(x).indexOf(el) >= 0; })[0]; if (!id) return;
    SELTX = { el: el, s: el.selectionStart, e: el.selectionEnd };
    if (SELTX.e > SELTX.s && !ARR && SEL !== id && AD.E[id].hay()) SEL = id; // al marcar texto en el panel, aparece su barra
    if (!pSel) pSel = requestAnimationFrame(function () { pSel = 0; pintar(); });
  });
  cv.addEventListener('pointerdown', function () { SELTX = null; }, true);
  function barraEstilo() {
    var es = SEL && !ARR && estiloDe(SEL), cs = SEL && CAJAS[SEL];
    if (SEL && !ARR && cs && AD.E[SEL].capa && AD.E[SEL].hay()) { barraCapa(); return; }
    if (!es || !cs || !AD.E[SEL].hay()) { eTb.style.display = 'none'; firmaTb = ''; return; }
    var bN = fmtOn(SEL, 'n'), bI = fmtOn(SEL, 'it'), sx = !!selDe(SEL), cols = val(es.cols), bl = lkLocal(SEL), dE = bloqEstilo(SEL), dA = bloqAl(SEL);
    var f = JSON.stringify([SEL, AD.clave() && st.page, es.tam.get(), AD.E[SEL].ancho && Math.round(AD.E[SEL].ancho.get().an), bN, bI, sx, es.al && es.al.get(), cols && es.col.get(), bl, dE, dA]);
    if (f !== firmaTb) {
      firmaTb = f;
      var al = es.al && es.al.get(), dis = function (x) { return x ? ' disabled' : ''; };
      var h = '<button type="button" data-t="menos" title="Achicar 1 px (con Mayús, 10)" aria-label="Achicar"' + dis(dE) + '>−</button>' +
        '<input type="number" data-t="tam" step="any" min="' + val(es.tam.min) + '" max="' + val(es.tam.max) + '" value="' + es.tam.get() + '" title="Cuerpo de la letra en px" aria-label="Cuerpo de la letra en px"' + dis(dE) + '><span class="lz-tb-u">px</span>' +
        '<button type="button" data-t="mas" title="Agrandar 1 px (con Mayús, 10)" aria-label="Agrandar"' + dis(dE) + '>+</button>';
      if (AD.E[SEL].ancho) { var an = AD.E[SEL].ancho.get();
        h += '<i class="lz-tb-s"></i><span class="lz-tb-u" title="Ancho de la caja de texto">↔</span><input type="number" step="any" data-t="an" min="' + an.min + '" max="' + an.max + '" value="' + Math.round(an.an) + '" title="Ancho de la caja de texto en px" aria-label="Ancho de la caja de texto en px"' + dis(dE) + '><span class="lz-tb-u">px</span>'; }
      var aQue = sx ? ' (lo seleccionado)' : ' (todo el texto)';
      if (!es.sinFormato) h += '<i class="lz-tb-s"></i><button type="button" data-t="neg" class="lz-tb-b' + (bN ? ' on' : '') + '" title="Negrita' + aQue + '" aria-pressed="' + bN + '"' + dis(dE) + '>B</button>' +
        '<button type="button" data-t="ita" class="lz-tb-i' + (bI ? ' on' : '') + '" title="Itálica' + aQue + '" aria-pressed="' + bI + '"' + dis(dE) + '>I</button>';
      if (es.al) h += '<i class="lz-tb-s"></i>' + [['izq', 'al_izq', 'Alinear a la izquierda'], ['cen', 'al_cen', 'Centrar'], ['der', 'al_der', 'Alinear a la derecha']].map(function (a) {
        return '<button type="button" data-t="al" data-v="' + a[0] + '" class="' + (al === a[0] ? 'on' : '') + '" title="' + a[2] + '" aria-label="' + a[2] + '"' + dis(dA) + '>' + ICO(a[1], 15) + '</button>'; }).join('');
      if (cols) h += '<i class="lz-tb-s"></i>' + Object.keys(cols).map(function (k) {
        return '<button type="button" data-t="col" data-v="' + k + '" class="lz-tb-c' + (es.col.get() === k ? ' on' : '') + '" title="' + cols[k][0] + '" aria-label="Color ' + cols[k][0] + '"' + dis(dE) + '><i style="background:' + cols[k][1] + '"></i></button>'; }).join('');
      h += '<i class="lz-tb-s"></i><button type="button" data-t="bloq" class="' + (bl ? 'on' : '') + '" title="' + (bl ? 'Desbloquear' : 'Bloquear: que no se mueva ni cambie') + '" aria-label="' + (bl ? 'Desbloquear' : 'Bloquear') + '">' + ICO(bl ? 'candado' : 'abierto', 15) + '</button>';
      eTb.innerHTML = h;
    }
    ubicarBarraTx(cs);
  }
  function ubicarBarraTx(cs) {
    eTb.style.display = 'flex';
    var rc = cv.getBoundingClientRect(), rb = box.getBoundingClientRect(), k = rc.width / cv.width, u = cs.u;
    // la barra puede salirse de la placa, pero no de la columna de la vista previa (si no, el candado quedaba cortado)
    var mid = cv.closest('.mid'), rm = mid ? mid.getBoundingClientRect() : rb;
    eTb.style.maxWidth = Math.round(rm.width - 8) + 'px';
    var w = eTb.offsetWidth, hh = eTb.offsetHeight, x = rc.left - rb.left + u[0] * k, yAbajo = rc.top - rb.top + u[3] * k + 8;
    var izq = Math.min(4, rm.left - rb.left + 4), der = Math.max(rb.width, rm.right - rb.left) - w - 4;
    var y = yAbajo + hh > rb.height - 4 ? rc.top - rb.top + u[1] * k - hh - 30 : yAbajo;
    eTb.style.transform = 'translate3d(' + Math.round(clamp(x, izq, Math.max(izq, der))) + 'px,' + Math.round(Math.max(4, y)) + 'px,0)';
  }
  // foto y cuadro celeste: recorte al marco, orden de capas y candado
  function barraCapa() {
    var id = SEL, bl = lkLocal(id), no = bl || bloqAD(id), n = AD.nivel(id), rec = id === 'foto' && AD.P().tipo !== 'video', on = rec && AD.recorte.get(), nom = AD.P().tipo === 'cierre' ? 'Recortar a su zona' : 'Recortar al marco';
    var f = JSON.stringify(['capa', id, bl, no, n, rec, on, nom]);
    if (f !== firmaTb) {
      firmaTb = f;
      var d = no ? ' disabled' : '';
      eTb.innerHTML = (rec ? '<button type="button" data-t="recorte" class="lz-tb-t' + (on ? ' on' : '') + '" aria-pressed="' + on + '" title="' + (on ? 'La foto se ve solo dentro del marco. Tocá para dejarla libre en toda la placa.' : 'La foto está libre en toda la placa. Tocá para recortarla.') + '"' + d + '>' + ICO('recortar', 15) + ' ' + nom + '</button><i class="lz-tb-s"></i>' : '') +
        '<button type="button" data-t="sube" class="lz-tb-t" title="Traer adelante"' + (no || n >= AD.tope(id) ? ' disabled' : '') + '>' + ICO('arriba', 15) + ' Adelante</button>' +
        '<button type="button" data-t="baja" class="lz-tb-t" title="Mandar atrás"' + (no || n <= AD.piso(id) ? ' disabled' : '') + '>' + ICO('abajo', 15) + ' Atrás</button>' +
        '<i class="lz-tb-s"></i><button type="button" data-t="bloq" class="' + (bl ? 'on' : '') + '" title="' + (bl ? 'Desbloquear' : 'Bloquear: que no se mueva ni cambie') + '" aria-label="' + (bl ? 'Desbloquear' : 'Bloquear') + '">' + ICO(bl ? 'candado' : 'abierto', 15) + '</button>';
    }
    ubicarBarraTx(CAJAS[id]);
  }
  function cambiarEstilo(fn) {
    var id = SEL; if (!id) return;
    var of = !!AD.E[id].tamPlantilla && LK('estilos') && PUEDE; // con candado, el cuerpo que toca la Diseñadora es el de la plantilla
    fn(estiloDe(id), AD.E[id]); AD.dibujarRapido(); programar(); pintar();
    clearTimeout(cambiarEstilo._t); cambiarEstilo._t = setTimeout(function () { AD.sincronizar(of); pintar(); capas(true); }, 300);
  }
  eTb.addEventListener('pointerdown', function (ev) { ev.stopPropagation(); });
  eTb.addEventListener('click', function (ev) {
    var bt = ev.target.closest('button[data-t]'); if (!bt || bt.disabled) return;
    var t = bt.dataset.t, id = SEL;
    if (t === 'recorte' || t === 'sube' || t === 'baja') {
      if (t === 'recorte') AD.recorte.set(!AD.recorte.get()); else AD.subir(id, t === 'sube' ? 1 : -1);
      AD.sincronizar(false); programar(); pintar(); capas(true); return;
    }
    if (t === 'neg' || t === 'ita') { fmtCambiar(id, t === 'neg' ? 'n' : 'it'); firmaTb = ''; pintar(); return; }
    if (t === 'bloq') { var l = AD.bolsa('_lk'); l[id] = !l[id]; if (!l[id]) delete l[id]; programar(); firmaTb = ''; pintar(); capas(true); aviso(l[id] ? 'Bloqueado: no se mueve ni cambia hasta que lo desbloquees.' : 'Desbloqueado.'); return; }
    cambiarEstilo(function (es) {
      if (t === 'menos' || t === 'mas') { var pz = ev.shiftKey ? 10 : 1, v0 = es.tam.get(); es.tam.set(clamp(t === 'mas' ? Math.floor(v0 + 1e-6) + pz : Math.ceil(v0 - 1e-6) - pz, val(es.tam.min), val(es.tam.max))); }
      else if (t === 'al') es.al.set(bt.dataset.v);
      else if (t === 'col') es.col.set(bt.dataset.v);
    });
  });
  eTb.addEventListener('change', function (ev) {
    var inp = ev.target, an = inp.dataset.t === 'an'; if (!an && inp.dataset.t !== 'tam') return;
    var v = parseFloat(String(inp.value).replace(',', '.'));
    if (isFinite(v)) cambiarEstilo(function (es, e) { if (an) e.ancho.set(v); else es.tam.set(clamp(v, val(es.tam.min), val(es.tam.max))); });
    firmaTb = '';  pintar(); // si se pasó de un tope, el campo vuelve al valor real
  });
  eTb.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' && /^(tam|an)$/.test(ev.target.dataset.t || '')) { ev.preventDefault(); ev.target.blur(); } });
  eH.addEventListener('pointerdown', function (ev) { if (SEL) { ev.stopPropagation(); empezar(ev, SEL, 'escala'); } });
  eW.addEventListener('pointerdown', function (ev) { if (SEL) { ev.stopPropagation(); empezar(ev, SEL, 'ancho'); } });
  function ubicar(el, b) {
    if (!b) { el.style.display = 'none'; return; }
    var rc = cv.getBoundingClientRect(), rb = box.getBoundingClientRect(), s = rc.width / cv.width;
    el.style.display = 'block';
    el.style.transform = 'translate3d(' + (rc.left - rb.left + b[0] * s) + 'px,' + (rc.top - rb.top + b[1] * s) + 'px,0)';
    el.style.width = Math.max(4, (b[2] - b[0]) * s) + 'px'; el.style.height = Math.max(4, (b[3] - b[1]) * s) + 'px';
  }
  function pintar() {
    var cs = CAJAS[SEL], ch = CAJAS[HOV];
    if (SEL && (!cs || !AD.E[SEL].hay())) { ubicar(eSel, null); } else {
      var an = cs && AD.E[SEL].ancho && AD.E[SEL].ancho.get(); // en los textos, el marco muestra la caja entera y no solo las letras
      ubicar(eSel, cs && (an ? [Math.min(an.x0, cs.u[0]), cs.u[1], Math.max(an.x1, cs.u[2]), cs.u[3]] : cs.u));
      if (cs) {
        var e = AD.E[SEL], b = !movible(SEL);
        eSel.classList.toggle('lz-bloq', b);
        eEt.innerHTML = (b ? ICO('candado', 12) + ' ' : '') + e.n + (oficial(SEL) ? ' · plantilla' : '');
        eW.style.display = !an || bloqEstilo(SEL) ? 'none' : ''; eW.classList.toggle('izq', !!an && an.lado === 'izq');
        eH.style.display = b || !e.escalar || (e.bloqEscala && e.bloqEscala()) ? 'none' : '';
      }
    }
    ubicar(eHov, HOV && HOV !== SEL && ch ? ch.u : null);
    barraEstilo();
    if (!ARR) actualizarCampos();
  }
  // después de cada dibujo de la vista previa, la selección sigue al elemento (una vez por cuadro)
  var fDraw = W.draw;
  if (typeof fDraw === 'function') {
    var pDraw = 0;
    var CLAVE = null;
    W.draw = function (A, i) {
      var r = fDraw.apply(this, arguments);
      if (A == null && i == null && !pDraw) pDraw = requestAnimationFrame(function () {
        pDraw = 0;
        var k = AD.clave(), nueva = k !== CLAVE; CLAVE = k;
        if (nueva && !ARR) { SEL = null; HOV = null; }
        if (SEL && !CAJAS[SEL]) SEL = null;
        pintar(); capas(nueva);
      });
      return r;
    };
    W.draw.__lzp = fDraw.__lzp;
  }
  W.addEventListener('resize', function () { pintar(); });
  if (W.ResizeObserver) new ResizeObserver(function () { pintar(); }).observe(cv); // la placa cambió de tamaño: el marco de selección la sigue

  /* ================= 6. panel «Capas» y barra de deshacer ================= */
  var gCap = D.createElement('details');
  gCap.className = 'grp grp-capas lz-capas';
  gCap.open = true;
  gCap.innerHTML = '<summary><b>' + ICO('capas', 16) + ' Capas</b><small>tocá un elemento en la placa para moverlo; doble clic para editarlo</small></summary><div class="grp-b"><div class="lz-lista"></div><div class="lz-insp"></div></div>';
  var lista = gCap.querySelector('.lz-lista'), insp = gCap.querySelector('.lz-insp');
  function ubicarPanel() {
    var pan = D.querySelector('.pan'); if (!pan) return;
    var fijo = pan.querySelector('.grp-fijo');
    if (fijo) fijo.after(gCap); else pan.prepend(gCap);
  }
  var firmaCapas = '';
  function capas(forzar) {
    var ids = Object.keys(AD.E).filter(function (id) { return AD.E[id].hay() && (CAJAS[id] || oculto(id)); });
    if (AD.E.marco) { var ord = AD.orden(); ids.sort(function (a, b) { return ord.indexOf(a) - ord.indexOf(b); }); } // de adelante hacia atrás, como se ven en la placa
    var fij = AD.fijas();
    var f = JSON.stringify([ids, SEL, ids.map(function (id) { return [oculto(id), lkLocal(id), lk(id), movible(id)]; }), fij.map(function (x) { return x.on; }), ids.map(function (id) { return AD.E[id].orden ? AD.nivel(id) : 0; }), PUEDE]);
    if (!forzar && f === firmaCapas) { actualizarCampos(); return; }
    firmaCapas = f;
    var h = '';
    ids.forEach(function (id) {
      var e = AD.E[id], oc = oculto(id), bl = lkLocal(id), cand = lk(id);
      h += '<div class="lz-fila' + (id === SEL ? ' on' : '') + (oc ? ' oc' : '') + '" data-id="' + id + '">' +
        '<button type="button" class="lz-n" data-a="sel">' + e.n + (cand ? ' <span class="lz-cand" title="Bloqueado por Diseño">' + ICO('candado', 12) + '</span>' : '') + (e.marca ? ' <small>marca</small>' : '') + '</button>' +
        (e.ocultar ? '<button type="button" class="lz-i" data-a="ver" title="' + (oc ? 'Mostrar' : 'Ocultar') + '" aria-label="' + (oc ? 'Mostrar ' : 'Ocultar ') + e.n + '">' + ICO(oc ? 'ojo_no' : 'ojo', 15) + '</button>' : '<span class="lz-i lz-vacio"></span>') +
        '<button type="button" class="lz-i' + (bl ? ' act' : '') + '" data-a="bloq" title="' + (bl ? 'Desbloquear' : 'Bloquear para no moverlo sin querer') + '" aria-label="' + (bl ? 'Desbloquear ' : 'Bloquear ') + e.n + '">' + ICO(bl ? 'candado' : 'abierto', 15) + '</button>' +
        (e.orden ? '<button type="button" class="lz-i" data-a="arriba" title="Traer adelante"' + (AD.nivel(id) >= AD.tope(id) ? ' disabled' : '') + '>' + ICO('arriba', 15) + '</button><button type="button" class="lz-i" data-a="abajo" title="Mandar atrás"' + (AD.nivel(id) <= AD.piso(id) ? ' disabled' : '') + '>' + ICO('abajo', 15) + '</button>' : '') +
        (e.reemplazar ? '<button type="button" class="lz-i" data-a="reemp" title="Reemplazar archivo (mantiene posición y tamaño)">' + ICO('reemplazar', 15) + '</button>' : '') +
        (e.quitar ? '<button type="button" class="lz-i lz-x" data-a="quitar" title="Quitar">' + ICO('borrar', 15) + '</button>' : '') +
        '</div>';
    });
    fij.forEach(function (x, i) {
      h += '<div class="lz-fila lz-fija' + (x.on ? '' : ' oc') + '"><button type="button" class="lz-n" data-fija="' + i + '" title="' + (x.on ? 'Ocultar' : 'Mostrar') + '">' + x.n + '</button><button type="button" class="lz-i" data-fija="' + i + '" title="' + (x.on ? 'Ocultar' : 'Mostrar') + '">' + ICO(x.on ? 'ojo' : 'ojo_no', 15) + '</button></div>';
    });
    if (!ids.length && !fij.length) h = '<small class="lz-vacia">Esta placa no tiene elementos para mover.</small>';
    lista.innerHTML = h;
    lista.querySelectorAll('[data-fija]').forEach(function (b) { b.onclick = function () { var x = fij[+b.dataset.fija]; x.set(!x.on); AD.sincronizar(false); programar(); capas(true); }; });
    lista.querySelectorAll('.lz-fila[data-id] button').forEach(function (b) {
      b.onclick = function () {
        var id = b.closest('.lz-fila').dataset.id, a = b.dataset.a;
        if (a === 'sel') { seleccionar(SEL === id ? null : id); return; }
        if (a === 'ver' && AD.E[id].ver) AD.E[id].ver();
        else if (a === 'ver') { var oc = AD.bolsa('_oc'); oc[id] = !oc[id]; if (!oc[id]) delete oc[id]; }
        else if (a === 'bloq') { var l = AD.bolsa('_lk'); l[id] = !l[id]; if (!l[id]) delete l[id]; }
        else if (a === 'arriba' || a === 'abajo') AD.subir(id, a === 'arriba' ? 1 : -1);
        else if (a === 'reemp') { elegirArchivo(id); return; }
        else if (a === 'quitar') { if (SEL === id) SEL = null; AD.quitar(id); programar(); capas(true); return; }
        AD.sincronizar(false); programar(); capas(true); pintar();
      };
    });
    armarInspector();
  }
  var camposVivos = [];
  function armarInspector() {
    camposVivos = [];
    if (!SEL || !AD.E[SEL]) { insp.innerHTML = '<small class="lz-ayuda">' + ICO('mover', 14) + ' Arrastrá en la placa. <b>Mayús</b> mantiene la línea recta; flechas mueven 1 px (con Mayús, 10 px); + y − cambian el tamaño.</small>'; return; }
    var e = AD.E[SEL], o = oficial(SEL), libre = movible(SEL), clave = AD.clave(), selId = SEL;
    var h = '<div class="lz-insp-h"><b>' + e.n + '</b>' + (!libre ? '<span class="lock">' + ICO('candado', 13) + (lkLocal(SEL) ? ' Bloqueada' : ' Bloqueado por Diseño') + '</span>' : o ? '<span class="lz-of">Editás la plantilla oficial</span>' : '') +
      '<button type="button" class="btn g lz-bq" data-bq="1">' + ICO(lkLocal(SEL) ? 'candado' : 'abierto', 14) + (lkLocal(SEL) ? ' Desbloquear' : ' Bloquear') + '</button></div><div class="lz-campos">';
    (e.campos || []).forEach(function (c, i) {
      var dis = !libre || (c.lock && LK(c.lock) && !PUEDE);
      h += '<label class="lz-c"><span>' + c.k + '</span><input type="number" inputmode="decimal" step="1" data-c="' + i + '"' + (c.min != null ? ' min="' + c.min + '"' : '') + (c.max != null ? ' max="' + c.max + '"' : '') + (dis ? ' disabled' : '') + '></label>';
    });
    h += '</div>';
    if (e.reemplazar) h += '<div class="lz-acc"><button type="button" class="btn g" data-r="1">' + ICO('reemplazar', 15) + ' Reemplazar archivo</button><button type="button" class="btn g" data-url="1">Desde un link</button></div><div class="lz-url" hidden><input type="url" placeholder="https://…/foto.jpg" aria-label="Link de la imagen"><button type="button" class="btn g" data-usar="1">Usar</button></div>';
    if (e.editar) h += '<div class="lz-acc"><button type="button" class="btn g" data-ed="1">' + ICO('editar', 15) + ' Editar el texto</button></div>';
    insp.innerHTML = h;
    insp.querySelectorAll('input[data-c]').forEach(function (inp) {
      var c = e.campos[+inp.dataset.c]; camposVivos.push([inp, c]);
      var t = 0;
      var aplicar = function (v) {
        inp._sucio = false;
        if (!isFinite(v) || AD.clave() !== clave || SEL !== selId) return; // otra placa u otro elemento: no se toca
        c.set(v, oficial(selId)); AD.dibujarRapido(); pintar();
        clearTimeout(inp._s); inp._s = setTimeout(function () { AD.sincronizar(oficial(selId)); pintar(); }, 300); programar();
      };
      inp.addEventListener('input', function () { inp._sucio = true; clearTimeout(t); var v = parseFloat(String(inp.value).replace(',', '.')); t = setTimeout(function () { aplicar(v); }, 300); });
      inp.addEventListener('keydown', function (ev) {
        if (ev.key !== 'ArrowUp' && ev.key !== 'ArrowDown') return;
        ev.preventDefault();
        var v = (parseFloat(inp.value) || 0) + (ev.key === 'ArrowUp' ? 1 : -1) * (ev.shiftKey ? 10 : 1);
        if (c.min != null) v = Math.max(c.min, v); if (c.max != null) v = Math.min(c.max, v);
        inp.value = String(Math.round(v * 10) / 10); aplicar(v);
      });
      inp.addEventListener('blur', function () { clearTimeout(t); if (inp._sucio) aplicar(parseFloat(String(inp.value).replace(',', '.'))); });
    });
    var br = insp.querySelector('[data-r]'); if (br) br.onclick = function () { elegirArchivo(SEL); };
    var bu = insp.querySelector('[data-url]'), cu = insp.querySelector('.lz-url');
    if (bu) bu.onclick = function () { cu.hidden = !cu.hidden; if (!cu.hidden) cu.querySelector('input').focus(); };
    var us = insp.querySelector('[data-usar]'); if (us) us.onclick = function () { desdeLink(SEL, cu.querySelector('input').value.trim()); };
    var bq = insp.querySelector('[data-bq]'); if (bq) bq.onclick = function () { var l = AD.bolsa('_lk'); l[selId] = !l[selId]; if (!l[selId]) delete l[selId]; programar(); firmaTb = ''; capas(true); pintar(); };
    var ed = insp.querySelector('[data-ed]'); if (ed) ed.onclick = function () { var tx = AD.editarTexto(selId); if (tx) { tx.scrollIntoView({ block: 'center' }); tx.focus(); } };
    actualizarCampos();
  }
  function actualizarCampos() {
    camposVivos.forEach(function (x) { if (D.activeElement === x[0]) return; try { x[0].value = String(Math.round(+x[1].get() * 10) / 10); } catch (e) {} });
  }

  // reemplazo de archivos: el nuevo ocupa el mismo lugar, tamaño y recorte que el anterior
  var fIn = D.createElement('input');
  fIn.type = 'file'; fIn.hidden = true; D.body.appendChild(fIn);
  function elegirArchivo(id) { fIn.accept = AD.aceptar(id); fIn.dataset.id = id; fIn.value = ''; fIn.click(); }
  fIn.addEventListener('change', function () { var f = fIn.files[0]; if (f) usarArchivo(fIn.dataset.id, f); });
  function usarArchivo(id, f) { Promise.resolve(AD.reemplazar(id, f)).then(function () { setTimeout(function () { programar(); capas(true); pintar(); }, 150); }); }
  function desdeLink(id, url) {
    if (!/^https?:\/\//i.test(url)) { aviso('Pegá un link que empiece con http:// o https://'); return; }
    fetch(url, { mode: 'cors' }).then(function (r) { if (!r.ok) throw 0; return r.blob(); }).then(function (b) {
      if (!/^image\//.test(b.type)) throw 0;
      usarArchivo(id, new File([b], 'imagen', { type: b.type }));
    }).catch(function () { aviso('Ese sitio no deja usar la imagen directo: descargala y subila con «Reemplazar archivo».'); });
  }

  function abrirGrupo(el) { var g = el && el.closest('details'); while (g) { g.open = true; g = g.parentElement && g.parentElement.closest('details'); } }

  // barra arriba de la placa: deshacer, rehacer y restablecer
  var barra = D.createElement('div');
  barra.className = 'lz-barra';
  barra.innerHTML = '<button type="button" class="lz-b" data-b="des" title="Deshacer (Ctrl+Z)" aria-label="Deshacer">' + ICO('deshacer', 16) + '</button>' +
    '<button type="button" class="lz-b" data-b="reh" title="Rehacer (Ctrl+Y)" aria-label="Rehacer">' + ICO('rehacer', 16) + '</button>' +
    '<button type="button" class="lz-b lz-rest" data-b="rest" title="Vuelve la placa en pantalla a la plantilla: posiciones, tamaños y capas">Restablecer diseño</button>';
  function botones() {
    var d = barra.querySelector('[data-b=des]'), r = barra.querySelector('[data-b=reh]');
    d.disabled = IDX <= 0 && !tReg; r.disabled = IDX >= HIST.length - 1;
  }
  barra.addEventListener('click', function (ev) {
    var b = ev.target.closest('[data-b]'); if (!b) return;
    if (b.dataset.b === 'des') deshacer();
    else if (b.dataset.b === 'reh') rehacer();
    else { if (tReg) registrar(); AD.restablecer(); SEL = null; AD.sincronizar(false); registrar(); pintar(); capas(true); aviso('Diseño restablecido. Ctrl+Z para volver atrás.'); }
  });
  function ubicarBarra() {
    var mid = cv.closest('.mid'); if (!mid) return;
    var g = mid.querySelector('.guia-chk');
    if (g) { g.before(barra); barra.appendChild(g); } else box.before(barra);
  }

  // cualquier cambio en el panel también entra al historial (agrupado: una entrada cada ~350 ms de pausa)
  ['input', 'change'].forEach(function (t) { D.addEventListener(t, function (ev) { if (ev.target === fIn || (ev.target.closest && ev.target.closest('.lz-capas'))) return; programar(); setTimeout(function () { capas(false); }, 0); }, true); });
  D.addEventListener('click', function (ev) { if (ev.target.closest && ev.target.closest('.pan button, #tabs button, .pg button') && !ev.target.closest('.lz-capas')) { programar(); setTimeout(function () { capas(true); }, 30); } }, true);

  // nada de arrastres nativos (imagen fantasma) ni selección de texto sobre la placa
  D.querySelectorAll('.mid img, .mid svg').forEach(function (i) { i.setAttribute('draggable', 'false'); });
  cv.addEventListener('dragstart', function (ev) { ev.preventDefault(); });

  // para que una herramienta empiece un historial nuevo (p. ej. al entrar o salir de la plantilla base) o anote un cambio propio
  W.lienzoHistorial = { reiniciar: function () { clearTimeout(tReg); tReg = 0; HIST = []; IDX = -1; ULT = ''; SEL = null; registrar(); botones(); pintar(); capas(true); }, anotar: programar };

  function iniciar() {
    ubicarPanel(); ubicarBarra();
    try { AD.dibujarRapido(); } catch (e) {}
    capas(true); pintar();
    registrar(); botones();
  }
  // ordenar.js arma los grupos al cargar; las capas van después, con la primera pieza ya dibujada
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', function () { setTimeout(iniciar, 0); }); else setTimeout(iniciar, 0);
  // el estado inicial definitivo (plantilla oficial y pedido del Analista ya aplicados) es la base del historial
  setTimeout(function () { HIST = []; IDX = -1; ULT = ''; registrar(); botones(); capas(true); }, 2500);
})();
