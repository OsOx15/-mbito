/* Enfoques · micrositio editorial de ámbito. Arma la página desde enfoques_cms_mock.json.
   Todo el texto del JSON se inserta con textContent: la página nunca interpreta HTML de los datos. */
(function () {
  'use strict';

  // en el sitio publicado lo lee del CMS (window.ENFOQUES_FEED); el piloto sigue usando los datos de ejemplo
  var FEED = window.ENFOQUES_FEED || 'enfoques_cms_mock.json';
  var FIJAS = null; // orden armado en «Armado de portada» del CMS (si viene)
  function fijas(clave) { return FIJAS && FIJAS[clave] && FIJAS[clave].length ? FIJAS[clave].map(function (i) { return porId[i]; }).filter(Boolean) : null; }
  var ZONA = 'America/Argentina/Buenos_Aires';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var MOV_REDUCIDO = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // h('div', {class: 'x'}, [hijos o texto])
  function h(tag, attrs, hijos) {
    var el = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      var v = attrs[k];
      if (v === null || v === undefined || v === false) return;
      if (k === 'text') el.textContent = v;
      else el.setAttribute(k, v === true ? '' : v);
    });
    [].concat(hijos || []).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      el.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    });
    return el;
  }
  function svg(path) {
    var s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '2'); s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round');
    s.setAttribute('aria-hidden', 'true');
    path.split('|').forEach(function (d) { var p = document.createElementNS('http://www.w3.org/2000/svg', 'path'); p.setAttribute('d', d); s.appendChild(p); });
    return s;
  }
  var ICO = {
    izq: 'M15 18l-6-6 6-6', der: 'M9 6l6 6-6 6',
    expandir: 'M4 9V4h5|M20 9V4h-5|M4 15v5h5|M20 15v5h-5',
    mudo: 'M11 5 6 9H3v6h3l5 4z|M22 9l-6 6|M16 9l6 6',
    sonido: 'M11 5 6 9H3v6h3l5 4z|M15.5 8.5a5 5 0 0 1 0 7|M18.5 5.5a9 9 0 0 1 0 13',
    enlace: 'M10 13a5 5 0 0 0 7.07 0l3-3a5 5 0 0 0-7.07-7.07l-1.5 1.5|M14 11a5 5 0 0 0-7.07 0l-3 3a5 5 0 0 0 7.07 7.07l1.5-1.5'
  };

  var fmtLarga = new Intl.DateTimeFormat('es-AR', { day: 'numeric', month: 'long', timeZone: ZONA });
  function fechaNota(iso) { var d = new Date(iso); return isNaN(d) ? '' : fmtLarga.format(d); }
  var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  var MES3 = ['ENE', 'FEB', 'MAR', 'ABR', 'MAY', 'JUN', 'JUL', 'AGO', 'SEP', 'OCT', 'NOV', 'DIC'];
  function partes(ymd) { var p = ymd.split('-'); return { a: +p[0], m: +p[1], d: +p[2] }; }
  function fechaLinea(ymd, larga) {
    var p = partes(ymd);
    return h('time', { class: 'fecha-linea', datetime: ymd }, [
      h('span', { class: 'd', text: String(p.d) }),
      h('span', { class: 'm', text: larga ? 'DE ' + MESES[p.m - 1].toUpperCase() : MES3[p.m - 1] })
    ]);
  }
  function hoyART() {
    var f = new Intl.DateTimeFormat('en-CA', { timeZone: ZONA, year: 'numeric', month: '2-digit', day: '2-digit' });
    return f.format(new Date());
  }

  var porId = {};
  var temporizador;
  function aviso(texto) {
    var t = $('#toast') || document.body.appendChild(h('div', { id: 'toast', role: 'status' }));
    t.textContent = texto; t.classList.add('visible');
    clearTimeout(temporizador); temporizador = setTimeout(function () { t.classList.remove('visible'); }, 2600);
  }
  function copiar(texto, ok) {
    var listo = function () { aviso(ok || 'Enlace copiado'); };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(texto).then(listo, function () { respaldo(); });
    } else respaldo();
    function respaldo() {
      var ta = h('textarea', { style: 'position:fixed;opacity:0', readonly: true }); ta.value = texto;
      document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); listo(); } catch (e) { aviso('No se pudo copiar: ' + texto); }
      ta.remove();
    }
  }
  function urlCon(hash) { return location.href.split('#')[0] + hash; }

  // ---------- piezas ----------
  // sin firma ni hora: la categoría y la fecha limpia
  function meta(n) {
    return h('p', { class: 'meta' }, [n.categoria || '', n.categoria ? ' · ' : '', h('time', { datetime: n.fecha, text: fechaNota(n.fecha) })]);
  }
  function imagen(src, alt, cls) {
    return h('figure', { class: 'media ' + (cls || '') }, [
      h('img', { src: src, alt: alt || '', loading: 'lazy', decoding: 'async', width: 1200, height: 675 })
    ]);
  }
  function enlace(n, hijos, cls) { return h('a', { href: n.url, class: 'pieza ' + (cls || ''), 'data-id': n.id }, hijos); }

  // ---------- reproductor único: YouTube (iframe) o archivo directo (<video>) ----------
  function ytId(url) {
    var m = /(?:youtube(?:-nocookie)?\.com\/(?:watch\?(?:.*&)?v=|embed\/|shorts\/|live\/|v\/)|youtu\.be\/)([A-Za-z0-9_-]{11})/.exec(url || '');
    return m ? m[1] : '';
  }
  function reproductor(src, poster, titulo, auto, mudo) {
    var id = ytId(src);
    if (id) {
      return h('iframe', { src: 'https://www.youtube.com/embed/' + id + '?rel=0&playsinline=1' + (auto ? '&autoplay=1' : '') + (mudo ? '&mute=1' : ''),
        title: titulo || 'Video', allow: 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share',
        allowfullscreen: true, referrerpolicy: 'strict-origin-when-cross-origin', class: 'yt' });
    }
    return h('video', { src: src, poster: poster, controls: true, autoplay: !!auto, playsinline: true, preload: auto ? 'auto' : 'metadata' });
  }

  // facade: la miniatura pesa una imagen; el reproductor se crea recién al tocar Play
  function facade(n, etiqueta) {
    var b = h('button', { type: 'button', class: 'facade', 'data-formato': n.formato || '16:9', 'aria-label': 'Reproducir: ' + n.titulo }, [
      h('img', { src: n.imagen_url, alt: '', loading: 'lazy', decoding: 'async', width: 1200, height: 675 }),
      n.duracion ? h('span', { class: 'dur', text: n.duracion }) : null,
      h('span', { class: 'play', text: etiqueta || 'Ver video' })
    ]);
    b.addEventListener('click', function () {
      var v = reproductor(n.video_url, n.imagen_url, n.titulo, true);
      b.replaceWith(h('div', { class: 'facade', 'data-formato': n.formato || '16:9' }, [v]));
    });
    return b;
  }

  // ---------- galería de la nota principal ----------
  function galeria(fotos, titulo) {
    var i = 0, total = fotos.length;
    var pista = h('div', { class: 'gal-pista' }, fotos.map(function (f, k) {
      return h('figure', { 'aria-roledescription': 'foto', 'aria-label': (k + 1) + ' de ' + total, 'aria-hidden': k ? 'true' : 'false' }, [
        h('img', { src: f.src, alt: f.epigrafe || '', loading: k ? 'lazy' : 'eager', decoding: 'async', draggable: 'false', width: 1200, height: 800 }),
        f.epigrafe ? h('figcaption', { class: 'gal-epi', text: f.epigrafe }) : null
      ]);
    }));
    var marco = h('div', { class: 'gal-marco', tabindex: '0', 'aria-label': 'Fotos de la nota. Usá las flechas del teclado para pasarlas.' }, [pista]);
    var puntos = h('div', { class: 'gal-puntos', role: 'group', 'aria-label': 'Elegir foto' }, fotos.map(function (f, k) {
      return h('button', { type: 'button', 'aria-label': 'Foto ' + (k + 1), 'aria-current': String(k === 0) });
    }));
    var cont = h('span', { class: 'gal-cont', 'aria-live': 'polite' });
    var ant = h('button', { type: 'button', 'aria-label': 'Foto anterior' }, [svg(ICO.izq)]);
    var sig = h('button', { type: 'button', 'aria-label': 'Foto siguiente' }, [svg(ICO.der)]);
    function ir(k) {
      i = Math.max(0, Math.min(total - 1, k));
      pista.style.transform = 'translateX(' + (-100 * i) + '%)';
      $$('figure', pista).forEach(function (f, n) { f.setAttribute('aria-hidden', String(n !== i)); });
      $$('button', puntos).forEach(function (b, n) { b.setAttribute('aria-current', String(n === i)); });
      cont.textContent = (i + 1) + ' / ' + total;
      ant.disabled = i === 0; sig.disabled = i === total - 1;
    }
    ant.addEventListener('click', function () { ir(i - 1); });
    sig.addEventListener('click', function () { ir(i + 1); });
    $$('button', puntos).forEach(function (b, k) { b.addEventListener('click', function () { ir(k); }); });
    marco.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowLeft') { e.preventDefault(); ir(i - 1); }
      if (e.key === 'ArrowRight') { e.preventDefault(); ir(i + 1); }
    });
    // swipe con el dedo (o arrastrando con el mouse)
    var x0 = null, dx = 0;
    marco.addEventListener('pointerdown', function (e) { x0 = e.clientX; dx = 0; pista.style.transition = 'none'; });
    marco.addEventListener('pointermove', function (e) {
      if (x0 === null) return;
      dx = e.clientX - x0;
      pista.style.transform = 'translateX(calc(' + (-100 * i) + '% + ' + dx + 'px))';
    });
    function soltar() {
      if (x0 === null) return;
      pista.style.transition = '';
      var umbral = marco.offsetWidth * 0.18;
      ir(dx < -umbral ? i + 1 : dx > umbral ? i - 1 : i);
      x0 = null;
    }
    marco.addEventListener('pointerup', soltar);
    marco.addEventListener('pointercancel', soltar);
    marco.addEventListener('pointerleave', soltar);
    ir(0);
    return h('div', { class: 'galeria', role: 'region', 'aria-roledescription': 'carrusel', 'aria-label': 'Fotos: ' + titulo }, [
      marco, h('div', { class: 'gal-pie' }, [puntos, cont, h('div', { class: 'gal-flechas' }, [ant, sig])])
    ]);
  }

  // ---------- bloque principal ----------
  function lead(notas) {
    var n = (FIJAS && FIJAS.destacada && porId[FIJAS.destacada]) || notas.filter(function (x) { return x.es_destacada; })[0] || notas[0];
    var media = (n.galeria && n.galeria.length) ? galeria(n.galeria, n.titulo)
      : n.video_url ? facade(n, 'Ver el video') : imagen(n.imagen_url, n.titulo);
    $('#lead-prin').appendChild(h('article', { class: 'pieza', 'data-id': n.id }, [
      h('div', { class: 'grid' }, [
        h('div', {}, [
          h('span', { class: 'volanta', text: n.volanta }),
          enlace(n, [h('h1', { class: 'tit', text: n.titulo })]),
          h('p', { class: 'bajada', text: n.bajada }),
          meta(n)
        ]),
        media
      ])
    ]));
    return n.id;
  }
  function breves(notas, excluir) {
    var caja = $('#lead-lat');
    var elegidas = (fijas('laterales') || notas.filter(function (x) { return x.tipo !== 'video' && x.id !== excluir; })).slice(0, 4);
    elegidas.forEach(function (n) {
      caja.appendChild(h('article', { class: 'breve pieza', 'data-id': n.id }, [
        h('div', { class: 'fila' }, [
          h('div', {}, [h('span', { class: 'volanta', text: n.volanta }), enlace(n, [h('h2', { class: 'tit', text: n.titulo })])]),
          imagen(n.imagen_url, '')
        ]),
        meta(n)
      ]));
    });
    return elegidas.map(function (n) { return n.id; }).concat(excluir);
  }
  function secundarias(notas, usadas) {
    var caja = h('div', { class: 'secundarias' });
    (fijas('secundarias') || notas.filter(function (x) { return x.tipo !== 'video' && usadas.indexOf(x.id) < 0; })).slice(0, 2).forEach(function (n) {
      caja.appendChild(h('article', { class: 'pieza', 'data-id': n.id }, [
        imagen(n.imagen_url, ''),
        h('span', { class: 'volanta', text: n.volanta }),
        enlace(n, [h('h2', { class: 'tit', text: n.titulo })]),
        h('p', { class: 'bajada', text: n.bajada })
      ]));
    });
    $('#lead-prin').appendChild(caja);
  }

  // ---------- bloque asimétrico con video vertical ----------
  function vertical(dv) {
    var sec = $('#capsulas');
    if (!dv) { sec.remove(); return; }
    var v = dv.video;
    if (ytId(v.src)) { // YouTube: el reproductor de YouTube con sus propios controles
      var reelYt = h('figure', { class: 'reel reel-yt' + (v.formato === '16:9' ? ' reel-169' : '') }, [reproductor(v.src, v.poster, v.titulo)]);
      sec.appendChild(h('div', { class: 'bloque-cab' }, [h('h2', { id: 't-capsulas', text: 'Cápsulas' })]));
      sec.appendChild(h('div', { class: 'vertical aparece' }, [
        h('div', { class: 'vertical-txt' }, [
          h('span', { class: 'volanta', text: dv.volanta }),
          h('h2', { class: 'tit', text: dv.titulo }),
          h('p', { class: 'bajada', text: dv.bajada }),
          dv.texto ? h('p', { class: 'texto', text: dv.texto }) : null,
          h('div', { class: 'vertical-fotos' }, (dv.fotos || []).slice(0, 2).map(function (f) {
            return h('figure', {}, [imagen(f.src, f.epigrafe), h('figcaption', { text: f.epigrafe })]);
          }))
        ]),
        reelYt
      ]));
      return;
    }
    var video = h('video', { src: v.src, poster: v.poster, muted: true, loop: true, playsinline: true, preload: 'metadata',
      'aria-label': v.titulo });
    video.muted = true;
    var bSon = h('button', { type: 'button', 'aria-label': 'Activar el audio', 'aria-pressed': 'false' }, [svg(ICO.mudo)]);
    var bExp = h('button', { type: 'button', 'aria-label': 'Ver en pantalla completa' }, [svg(ICO.expandir)]);
    var bLink = h('button', { type: 'button', 'aria-label': 'Copiar el enlace' }, [svg(ICO.enlace)]);
    var bPausa = h('button', { type: 'button', class: 'reel-pausa', 'aria-label': 'Pausar o reproducir el video' });
    bSon.addEventListener('click', function () {
      video.muted = !video.muted;
      bSon.replaceChildren(svg(video.muted ? ICO.mudo : ICO.sonido));
      bSon.setAttribute('aria-pressed', String(!video.muted));
      bSon.setAttribute('aria-label', video.muted ? 'Activar el audio' : 'Silenciar');
      if (!video.muted && video.paused) video.play();
    });
    bExp.addEventListener('click', function () {
      if (video.requestFullscreen) video.requestFullscreen();
      else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
    });
    bLink.addEventListener('click', function () { copiar(urlCon('#capsulas')); });
    bPausa.addEventListener('click', function () { if (video.paused) video.play(); else video.pause(); });
    var reel = h('figure', { class: 'reel' }, [
      video, bPausa,
      h('span', { class: 'reel-etq', text: v.etiqueta }),
      h('p', { class: 'reel-tit', text: v.titulo }),
      h('div', { class: 'reel-ctrl' }, [bExp, bSon, bLink])
    ]);
    sec.appendChild(h('div', { class: 'bloque-cab' }, [h('h2', { id: 't-capsulas', text: 'Cápsulas' })]));
    sec.appendChild(h('div', { class: 'vertical aparece' }, [
      h('div', { class: 'vertical-txt' }, [
        h('span', { class: 'volanta', text: dv.volanta }),
        h('h2', { class: 'tit', text: dv.titulo }),
        h('p', { class: 'bajada', text: dv.bajada }),
        dv.texto ? h('p', { class: 'texto', text: dv.texto }) : null,
        h('div', { class: 'vertical-fotos' }, (dv.fotos || []).slice(0, 2).map(function (f) {
          return h('figure', {}, [imagen(f.src, f.epigrafe), h('figcaption', { text: f.epigrafe })]);
        }))
      ]),
      reel
    ]));
    // se reproduce solo (sin audio) cuando está a la vista, como en los diarios grandes
    if ('IntersectionObserver' in window && !MOV_REDUCIDO) {
      new IntersectionObserver(function (es) {
        es.forEach(function (e) { if (e.isIntersecting) { var p = video.play(); if (p && p.catch) p.catch(function () {}); } else video.pause(); });
      }, { threshold: 0.5 }).observe(reel);
    }
  }

  // ---------- videos ----------
  var filtroVideo = 'todos';
  var FILTROS_V = [['todos', 'Todos'], ['Entrevistas', 'Entrevistas'], ['9:16', 'Cápsulas verticales']];
  function videos(notas) {
    var lista = fijas('videos') || notas.filter(function (x) { return x.tipo === 'video'; });
    var cajaF = $('#filtros-video'); cajaF.textContent = '';
    FILTROS_V.forEach(function (f) {
      var b = h('button', { type: 'button', 'aria-pressed': String(filtroVideo === f[0]), text: f[1] });
      b.addEventListener('click', function () { filtroVideo = f[0]; videos(notas); });
      cajaF.appendChild(b);
    });
    var caja = $('#lista-videos'); caja.textContent = '';
    lista.filter(function (n) { return filtroVideo === 'todos' || n.categoria === filtroVideo || n.formato === filtroVideo; })
      .slice(0, 4).forEach(function (n) {
        caja.appendChild(h('article', { class: 'pieza', 'data-id': n.id }, [
          facade(n), h('span', { class: 'volanta', text: n.volanta || n.categoria }),
          enlace(n, [h('h3', { class: 'tit', text: n.titulo })]), meta(n)
        ]));
      });
  }

  // ---------- ejes ----------
  var EJES = ['Energía', 'IA & Innovación', 'Finanzas'];
  function ejes(notas) {
    var caja = $('#lista-ejes');
    var porEje = FIJAS && FIJAS.ejes ? FIJAS.ejes : null;
    var grupos = EJES.map(function (eje) {
      var f = porEje && porEje[eje] && porEje[eje].length ? porEje[eje].map(function (i) { return porId[i]; }).filter(Boolean) : null;
      return f || notas.filter(function (x) { return x.categoria === eje && x.tipo !== 'video'; });
    })
      .filter(function (g) { return g.length; });
    // todas las columnas muestran la misma cantidad de títulos en la lista: quedan parejas
    var enLista = Math.min(3, Math.min.apply(null, grupos.map(function (g) { return g.length - 1; })));
    grupos.forEach(function (del) {
      var eje = del[0].categoria;
      var prin = del[0];
      caja.appendChild(h('section', { class: 'eje aparece', 'aria-label': eje }, [
        h('h3', { text: eje }),
        h('article', { class: 'prin pieza', 'data-id': prin.id }, [
          imagen(prin.imagen_url, ''), h('span', { class: 'volanta', text: prin.volanta }),
          enlace(prin, [h('h4', { class: 'tit', text: prin.titulo })]), h('p', { class: 'bajada', text: prin.bajada })
        ]),
        h('ul', {}, del.slice(1, 1 + enLista).map(function (n) {
          return h('li', { class: 'pieza', 'data-id': n.id }, [enlace(n, [h('span', { class: 'tit', text: n.titulo })])]);
        }))
      ]));
    });
  }

  // ---------- agenda ----------
  var encuentros = [], filtroEje = 'todos';
  var FILTROS_A = [['todos', 'Todos'], ['Estrategia y negocios', 'Estrategia y negocios'], ['Sostenibilidad y futuro', 'Sostenibilidad y futuro']];
  function agenda() {
    var cajaF = $('#filtros-agenda'); cajaF.textContent = '';
    FILTROS_A.forEach(function (f) {
      var b = h('button', { type: 'button', 'aria-pressed': String(filtroEje === f[0]), text: f[1] });
      b.addEventListener('click', function () { filtroEje = f[0]; agenda(); });
      cajaF.appendChild(b);
    });
    var hoy = hoyART();
    var visibles = encuentros.filter(function (e) { return filtroEje === 'todos' || e.eje === filtroEje; });
    var prox = visibles.filter(function (e) { return e.fecha >= hoy; })[0] || null;
    var cajaP = $('#proximo'); cajaP.textContent = '';
    if (prox) {
      var bp = h('button', { type: 'button', 'aria-label': 'Próximo encuentro: ' + prox.nombre + '. Ver el detalle.' }, [
        fechaLinea(prox.fecha, true),
        h('div', {}, [h('span', { class: 'etq', text: 'Próximo encuentro · ' + prox.eje }), h('strong', { text: prox.nombre }), h('p', { text: prox.descripcion })]),
        h('span', { class: 'cta', text: 'Ver detalle →' })
      ]);
      bp.addEventListener('click', function () { abrir(prox, bp); });
      cajaP.appendChild(bp);
    }
    var caja = $('#lista-agenda'); caja.textContent = '';
    if (!visibles.length) { caja.appendChild(h('li', { class: 'agenda-vacia', text: 'No hay encuentros para este eje.' })); return; }
    visibles.forEach(function (e) {
      var b = h('button', { type: 'button', 'aria-label': e.nombre + ', ' + partes(e.fecha).d + ' de ' + MESES[partes(e.fecha).m - 1] + '. Ver el detalle.' }, [
        fechaLinea(e.fecha), h('span', { style: 'min-width:0' }, [h('span', { class: 'nombre' }, [h('strong', { text: e.nombre }),
          prox && e === prox ? h('span', { class: 'badge', text: 'Próximo' }) : null]), h('span', { class: 'eje-txt', text: e.eje })]),
        h('span', { class: 'flecha', 'aria-hidden': 'true', text: '→' })
      ]);
      b.addEventListener('click', function () { abrir(e, b); });
      caja.appendChild(h('li', { class: prox && e === prox ? 'es-proximo' : null }, [b]));
    });
  }

  // ---------- panel de detalle ----------
  var origen = null;
  function abrir(e, desde) {
    origen = desde || document.activeElement;
    var p = partes(e.fecha);
    $('#d-eje').textContent = e.eje;
    $('#d-fecha').replaceChildren(fechaLinea(e.fecha, true), h('span', { class: 'anio', text: String(p.a) }));
    $('#d-titulo').textContent = e.nombre;
    $('#d-des').textContent = e.descripcion || '';
    $('#d-temas').replaceChildren.apply($('#d-temas'), (e.temas || []).map(function (t) { return h('li', { text: t }); }));
    $('#d-pub').textContent = e.publico || '';
    var d1 = e.fecha.replace(/-/g, ''), sig = new Date(Date.UTC(p.a, p.m - 1, p.d + 1)).toISOString().slice(0, 10).replace(/-/g, '');
    var titulo = 'Enfoques · ' + e.nombre;
    $('#d-agendar').href = 'https://calendar.google.com/calendar/render?action=TEMPLATE&text=' + encodeURIComponent(titulo) +
      '&dates=' + d1 + '/' + sig + '&details=' + encodeURIComponent((e.descripcion || '') + '\n\n' + urlCon('#agenda/' + e.fecha));
    $('#d-ics').onclick = function () {
      var ics = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//ambito//Enfoques//ES', 'BEGIN:VEVENT',
        'UID:enfoques-' + e.fecha + '@ambito.com', 'DTSTAMP:' + new Date().toISOString().replace(/[-:]/g, '').slice(0, 15) + 'Z',
        'DTSTART;VALUE=DATE:' + d1, 'DTEND;VALUE=DATE:' + sig, 'SUMMARY:' + titulo.replace(/[,;]/g, '\\$&'),
        'DESCRIPTION:' + (e.descripcion || '').replace(/[,;]/g, '\\$&'), 'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
      var a = h('a', { href: URL.createObjectURL(new Blob([ics], { type: 'text/calendar' })), download: 'enfoques-' + e.fecha + '.ics' });
      document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
    };
    $('#d-compartir').onclick = function () {
      var url = urlCon('#agenda/' + e.fecha);
      if (navigator.share) navigator.share({ title: titulo, text: e.descripcion, url: url }).catch(function () {});
      else copiar(url, 'Enlace del encuentro copiado');
    };
    var rel = (e.relacionadas || []).map(function (id) { return porId[id]; }).filter(Boolean);
    $('#d-rel-t').hidden = !rel.length;
    $('#d-rel').replaceChildren.apply($('#d-rel'), rel.map(function (n) {
      return h('li', {}, [h('a', { href: n.url, class: 'pieza', 'data-id': n.id }, [
        h('img', { src: n.imagen_url, alt: '', loading: 'lazy', width: 84, height: 53 }),
        h('span', {}, [h('small', { text: n.tipo === 'video' ? 'Video' : 'Nota' }), h('span', { class: 'tit', text: n.titulo })])
      ])]);
    }));
    var velo = $('#velo'), panel = $('#detalle');
    velo.hidden = false; panel.hidden = false;
    document.body.classList.add('panel-abierto');
    requestAnimationFrame(function () { velo.classList.add('visible'); panel.classList.add('visible'); });
    $('.detalle-cuerpo', panel).scrollTop = 0;
    panel.focus();
    history.replaceState(null, '', '#agenda/' + e.fecha);
  }
  function cerrar() {
    var velo = $('#velo'), panel = $('#detalle');
    if (panel.hidden) return;
    velo.classList.remove('visible'); panel.classList.remove('visible');
    document.body.classList.remove('panel-abierto');
    setTimeout(function () { velo.hidden = true; panel.hidden = true; }, MOV_REDUCIDO ? 0 : 320);
    history.replaceState(null, '', '#agenda');
    if (origen && origen.focus) origen.focus();
  }
  function panel() {
    $('#d-cerrar').addEventListener('click', cerrar);
    $('#velo').addEventListener('click', cerrar);
    document.addEventListener('keydown', function (ev) {
      var p = $('#detalle');
      if (p.hidden) return;
      if (ev.key === 'Escape') { ev.preventDefault(); cerrar(); return; }
      if (ev.key !== 'Tab') return;   // el foco queda dentro del panel
      var f = $$('a[href],button:not([disabled])', p).filter(function (x) { return x.offsetParent !== null; });
      if (!f.length) return;
      if (ev.shiftKey && (document.activeElement === f[0] || document.activeElement === p)) { ev.preventDefault(); f[f.length - 1].focus(); }
      else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { ev.preventDefault(); f[0].focus(); }
    });
    var m = location.hash.match(/^#agenda\/(\d{4}-\d{2}-\d{2})$/);
    if (m) {
      var e = encuentros.filter(function (x) { return x.fecha === m[1]; })[0];
      if (e) { $('#agenda').scrollIntoView(); abrir(e, null); }
    }
  }

  // ---------- menú lateral ----------
  function menu(notas) {
    var boton = $('#abrir-menu'), m = $('#menu'), velo = $('#velo-menu');
    function abrirMenu() {
      velo.hidden = false; m.hidden = false;
      document.body.classList.add('panel-abierto');
      boton.setAttribute('aria-expanded', 'true');
      requestAnimationFrame(function () { velo.classList.add('visible'); m.classList.add('visible'); });
      m.focus();
    }
    function cerrarMenu(volverFoco) {
      if (m.hidden) return;
      velo.classList.remove('visible'); m.classList.remove('visible');
      document.body.classList.remove('panel-abierto');
      boton.setAttribute('aria-expanded', 'false');
      setTimeout(function () { velo.hidden = true; m.hidden = true; }, MOV_REDUCIDO ? 0 : 320);
      if (volverFoco !== false) boton.focus();
    }
    boton.addEventListener('click', abrirMenu);
    $('#cerrar-menu').addEventListener('click', function () { cerrarMenu(); });
    velo.addEventListener('click', function () { cerrarMenu(); });
    $$('nav a', m).forEach(function (a) {
      a.addEventListener('click', function () {
        var f = a.getAttribute('data-filtro');
        if (f) { filtroVideo = f; videos(notas); }
        cerrarMenu(false);
      });
    });
    document.addEventListener('keydown', function (ev) {
      if (m.hidden) return;
      if (ev.key === 'Escape') { ev.preventDefault(); cerrarMenu(); return; }
      if (ev.key !== 'Tab') return;
      var f = $$('a[href],button', m);
      if (ev.shiftKey && (document.activeElement === f[0] || document.activeElement === m)) { ev.preventDefault(); f[f.length - 1].focus(); }
      else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { ev.preventDefault(); f[0].focus(); }
    });
  }

  // ---------- links de notas (datos de ejemplo) y navegación ----------
  var MODO_CMS = false;
  function enlaces(notas) {
    document.addEventListener('click', function (ev) {
      var a = ev.target.closest('a.pieza');
      if (!a || MODO_CMS) return; // publicado: el link abre la nota
      ev.preventDefault();
      aviso('En producción abre la nota: ambito.com' + (a.getAttribute('href') || ''));
    });
    $$('.secciones a').forEach(function (a) {
      a.addEventListener('click', function () {
        $$('.secciones a').forEach(function (x) { x.removeAttribute('aria-current'); });
        a.setAttribute('aria-current', 'page');
        var f = a.getAttribute('data-filtro');
        if (f) { filtroVideo = f; videos(notas); }
      });
    });
  }
  function apariciones() {
    var els = $$('.aparece');
    if (!('IntersectionObserver' in window) || MOV_REDUCIDO) { els.forEach(function (e) { e.classList.add('visto'); }); return; }
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) { if (e.isIntersecting) { e.target.classList.add('visto'); io.unobserve(e.target); } });
    }, { rootMargin: '0px 0px -8% 0px' });
    els.forEach(function (e) { io.observe(e); });
  }

  // ---------- arranque ----------
  $('#fecha-hoy').textContent = new Intl.DateTimeFormat('es-AR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: ZONA })
    .format(new Date()).replace(/^./, function (c) { return c.toUpperCase(); });

  fetch(FEED, { cache: 'no-store' })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function (datos) {
      var notas = datos.notas.slice().sort(function (a, b) { return new Date(b.fecha) - new Date(a.fecha); });
      notas.forEach(function (n) { porId[n.id] = n; });
      MODO_CMS = !!(datos.fuente && datos.fuente.modo === 'cms');
      FIJAS = datos.portada || null;
      if (!notas.length) {
        document.body.classList.remove('cargando');
        $('#lead-prin').appendChild(h('p', { class: 'bajada', text: 'Muy pronto, las primeras notas de Enfoques.' }));
        ['#capsulas', '#videos', '#ejes'].forEach(function (s) { var e = $(s); if (e) e.remove(); });
        encuentros = (datos.encuentros || []).slice().sort(function (a, b) { return a.fecha < b.fecha ? -1 : 1; });
        agenda(); menu(notas); panel();
        return;
      }
      encuentros = (datos.encuentros || []).slice().sort(function (a, b) { return a.fecha < b.fecha ? -1 : 1; });
      var destacada = lead(notas);
      secundarias(notas, breves(notas, destacada));
      vertical(datos.destacado_vertical);
      videos(notas);
      ejes(notas);
      agenda();
      enlaces(notas);
      menu(notas);
      panel();
      apariciones();
      document.body.classList.remove('cargando');
    })
    .catch(function () {
      document.body.classList.remove('cargando');
      $('#lead-prin').appendChild(h('p', { class: 'bajada', text: 'No se pudieron leer los datos de la sección (enfoques_cms_mock.json). Abrí la página desde su link: el navegador no lee archivos JSON con doble clic.' }));
    });
})();
