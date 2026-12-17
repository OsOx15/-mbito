/* Piloto editorial Enfoques · arma la portada desde el feed del CMS (mock JSON).
   Todo el texto del feed se inserta con textContent: el front nunca interpreta HTML del CMS. */
(function () {
  'use strict';

  var FEED = 'enfoques_cms_mock.json';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };

  // h('div', {class: 'x', 'data-campo': 'titulo'}, [hijos o texto])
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

  var fmtFecha = new Intl.DateTimeFormat('es-AR', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'America/Argentina/Buenos_Aires' });
  var fmtHora = new Intl.DateTimeFormat('es-AR', { hour: '2-digit', minute: '2-digit', timeZone: 'America/Argentina/Buenos_Aires' });
  function fecha(iso) { var d = new Date(iso); return isNaN(d) ? '' : fmtFecha.format(d) + ' · ' + fmtHora.format(d); }

  var porId = {};

  // ---------- piezas ----------
  function meta(n) {
    return h('p', { class: 'meta' }, [
      h('b', { 'data-campo': 'autor', text: n.autor }), ' · ',
      h('time', { datetime: n.fecha, 'data-campo': 'fecha', text: fecha(n.fecha) })
    ]);
  }

  function imagen(n, alt, cls) {
    return h('figure', { class: 'media ' + (cls || ''), 'data-campo': 'imagen_url' }, [
      h('img', { src: n.imagen_url, alt: alt || '', loading: 'lazy', decoding: 'async', width: 1200, height: 675 })
    ]);
  }

  // facade: la miniatura pesa una imagen; el reproductor se crea recién al tocar Play
  function facade(n, etiqueta) {
    var b = h('button', { type: 'button', class: 'facade', 'data-campo': 'video_url', 'data-formato': n.formato || '16:9', 'aria-label': 'Reproducir: ' + n.titulo }, [
      h('img', { src: n.imagen_url, alt: '', loading: 'lazy', decoding: 'async', width: 1200, height: 675 }),
      n.duracion ? h('span', { class: 'dur', text: n.duracion }) : null,
      h('span', { class: 'play', text: etiqueta || 'Ver video' })
    ]);
    b.addEventListener('click', function (ev) {
      if (document.body.classList.contains('sistemas')) return;   // en modo Sistemas el clic muestra el JSON
      ev.stopPropagation();
      var reproductor;
      if (/youtube\.com|youtu\.be/.test(n.video_url)) {
        var id = (n.video_url.match(/(?:v=|youtu\.be\/|embed\/)([\w-]{11})/) || [])[1];
        reproductor = h('iframe', { src: 'https://www.youtube-nocookie.com/embed/' + id + '?autoplay=1&rel=0', title: n.titulo,
          allow: 'autoplay; encrypted-media; picture-in-picture', allowfullscreen: true, style: 'width:100%;height:100%;border:0' });
      } else {
        reproductor = h('video', { src: n.video_url, poster: n.imagen_url, controls: true, autoplay: true, playsinline: true, preload: 'auto' });
      }
      var marco = h('div', { class: 'facade', 'data-formato': n.formato || '16:9' }, [reproductor]);
      b.replaceWith(marco);
    });
    return b;
  }

  function enlace(n, hijos, cls) {
    return h('a', { href: n.url, class: 'pieza ' + (cls || ''), 'data-id': n.id }, hijos);
  }

  // ---------- secciones ----------
  function lead(notas) {
    var n = notas.filter(function (x) { return x.es_destacada; })[0] || notas[0];
    var media = n.video_url ? facade(n, 'Ver el video') : imagen(n, n.titulo);
    $('#lead-prin').appendChild(h('article', { 'data-id': n.id, class: 'pieza' }, [
      h('div', { class: 'grid' }, [
        h('div', {}, [
          h('span', { class: 'volanta', 'data-campo': 'volanta', text: n.volanta }),
          enlace(n, [h('h1', { class: 'tit', 'data-campo': 'titulo', text: n.titulo })]),
          h('p', { class: 'bajada', 'data-campo': 'bajada', text: n.bajada }),
          meta(n)
        ]),
        media
      ])
    ]));
    return n.id;
  }

  function breves(notas, excluir) {
    var caja = $('#lead-lat');
    var elegidas = notas.filter(function (x) { return x.tipo !== 'video' && x.id !== excluir; }).slice(0, 3);
    elegidas.forEach(function (n) {
      caja.appendChild(h('article', { class: 'breve pieza', 'data-id': n.id }, [
        h('div', { class: 'fila' }, [
          h('div', {}, [
            h('span', { class: 'volanta', 'data-campo': 'volanta', text: n.volanta }),
            enlace(n, [h('h2', { class: 'tit', 'data-campo': 'titulo', text: n.titulo })])
          ]),
          imagen(n, '')
        ]),
        meta(n)
      ]));
    });
    return elegidas.map(function (n) { return n.id; }).concat(excluir);
  }

  // fila de dos notas secundarias debajo de la principal
  function secundarias(notas, usadas) {
    var caja = h('div', { class: 'secundarias', 'data-cms': 'notas[tipo=nota] · 2 siguientes' });
    notas.filter(function (x) { return x.tipo !== 'video' && usadas.indexOf(x.id) < 0; }).slice(0, 2).forEach(function (n) {
      caja.appendChild(h('article', { class: 'pieza', 'data-id': n.id }, [
        imagen(n, ''),
        h('span', { class: 'volanta', 'data-campo': 'volanta', text: n.volanta }),
        enlace(n, [h('h2', { class: 'tit', 'data-campo': 'titulo', text: n.titulo })]),
        h('p', { class: 'bajada', 'data-campo': 'bajada', text: n.bajada })
      ]));
    });
    $('#lead-prin').appendChild(caja);
  }

  var filtroVideo = 'todos';
  var FILTROS = [['todos', 'Todos'], ['Entrevistas', 'Entrevistas'], ['9:16', 'Cápsulas verticales']];
  function videos(notas) {
    var lista = notas.filter(function (x) { return x.tipo === 'video'; });
    var cajaF = $('#filtros-video');
    cajaF.textContent = '';
    FILTROS.forEach(function (f) {
      var b = h('button', { type: 'button', 'aria-pressed': String(filtroVideo === f[0]), text: f[1] });
      b.addEventListener('click', function () { filtroVideo = f[0]; videos(notas); });
      cajaF.appendChild(b);
    });
    var caja = $('#lista-videos');
    caja.textContent = '';
    lista.filter(function (n) {
      return filtroVideo === 'todos' || n.categoria === filtroVideo || n.formato === filtroVideo;
    }).slice(0, 4).forEach(function (n) {
      caja.appendChild(h('article', { class: 'pieza', 'data-id': n.id }, [
        facade(n),
        h('span', { class: 'volanta', 'data-campo': 'categoria', text: n.categoria }),
        enlace(n, [h('h3', { class: 'tit', 'data-campo': 'titulo', text: n.titulo })]),
        meta(n)
      ]));
    });
  }

  var EJES = ['Energía', 'IA & Innovación', 'Finanzas'];
  function ejes(notas) {
    var caja = $('#lista-ejes');
    EJES.forEach(function (eje) {
      var del = notas.filter(function (x) { return x.categoria === eje && x.tipo !== 'video'; });
      if (!del.length) return;
      var prin = del[0];
      caja.appendChild(h('section', { class: 'eje', 'aria-label': eje }, [
        h('h3', { 'data-campo': 'categoria', text: eje }),
        h('article', { class: 'prin pieza', 'data-id': prin.id }, [
          imagen(prin, ''),
          h('span', { class: 'volanta', 'data-campo': 'volanta', text: prin.volanta }),
          enlace(prin, [h('h4', { class: 'tit', 'data-campo': 'titulo', text: prin.titulo })]),
          h('p', { class: 'bajada', 'data-campo': 'bajada', text: prin.bajada })
        ]),
        h('ul', {}, del.slice(1, 4).map(function (n) {
          return h('li', { class: 'pieza', 'data-id': n.id }, [enlace(n, [h('span', { class: 'tit', 'data-campo': 'titulo', text: n.titulo })])]);
        }))
      ]));
    });
  }

  var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre', 'noviembre', 'diciembre'];
  function agenda(encuentros) {
    var caja = $('#lista-agenda');
    encuentros.forEach(function (e) {
      var p = e.fecha.split('-');
      caja.appendChild(h('li', {}, [
        h('time', { datetime: e.fecha }, [String(Number(p[2])), h('small', { text: MESES[Number(p[1]) - 1] })]),
        h('strong', { text: e.nombre }),
        h('span', { text: e.eje })
      ]));
    });
  }

  // ---------- publicidad: simula la entrega del aviso sin cambiar el tamaño reservado ----------
  function simularAvisos() {
    $$('.ad-caja').forEach(function (caja, i) {
      setTimeout(function () {
        var w = caja.offsetWidth, hgt = caja.offsetHeight;
        caja.textContent = '';
        caja.classList.add('cargado');
        caja.appendChild(h('span', { class: 'creativo' }, [
          h('b', { text: 'Aviso de ejemplo' }), h('small', { text: w + '×' + hgt + ' · entregado por el ad server' })
        ]));
      }, 900 + i * 450);
    });
  }

  // CLS real del navegador: debe quedar en 0 aunque los avisos lleguen tarde
  function medirCLS() {
    var total = 0, salida = $('#cls');
    if (!('PerformanceObserver' in window) || !PerformanceObserver.supportedEntryTypes || PerformanceObserver.supportedEntryTypes.indexOf('layout-shift') < 0) {
      salida.textContent = 'Layout shift: medir en Chrome/Edge'; return;
    }
    function pintar() { salida.textContent = 'Layout shift (CLS): ' + total.toFixed(3).replace('.', ',') + (total < 0.01 ? ' · sin saltos' : ''); }
    new PerformanceObserver(function (lista) {
      lista.getEntries().forEach(function (e) { if (!e.hadRecentInput) total += e.value; });
      pintar();
    }).observe({ type: 'layout-shift', buffered: true });
    pintar();
  }

  // ---------- modo Sistemas ----------
  function modoSistemas(datos) {
    var boton = $('#modo-sistemas');
    var campos = $('#campos');
    datos._campos_obligatorios.forEach(function (c) { campos.appendChild(h('li', { text: c })); });
    boton.addEventListener('click', function () {
      var on = !document.body.classList.contains('sistemas');
      document.body.classList.toggle('sistemas', on);
      boton.setAttribute('aria-pressed', String(on));
    });
    // en modo Sistemas, tocar una pieza muestra su JSON en vez de navegar
    document.addEventListener('click', function (ev) {
      var pieza = ev.target.closest('.pieza');
      if (!pieza) return;
      var n = porId[pieza.getAttribute('data-id')];
      if (document.body.classList.contains('sistemas')) {
        ev.preventDefault();
        $('#json-pieza').textContent = JSON.stringify(n, null, 2);
        return;
      }
      // fuera del modo Sistemas solo se interceptan los links (el Play del video sigue andando)
      if (!ev.target.closest('a')) return;
      ev.preventDefault();
      aviso('En producción abre la nota: ambito.com' + (n ? n.url : ''));
    }, true);
    $('#ver-feed').addEventListener('click', function () { window.open(FEED, '_blank', 'noopener'); });
  }

  var temporizador;
  function aviso(texto) {
    var t = $('#toast') || document.body.appendChild(h('div', { id: 'toast', role: 'status' }));
    t.textContent = texto; t.classList.add('visible');
    clearTimeout(temporizador); temporizador = setTimeout(function () { t.classList.remove('visible'); }, 2600);
  }

  // ---------- navegación ----------
  function navegacion(notas) {
    $$('.secciones a').forEach(function (a) {
      a.addEventListener('click', function () {
        $$('.secciones a').forEach(function (x) { x.removeAttribute('aria-current'); });
        a.setAttribute('aria-current', 'page');
        var f = a.getAttribute('data-filtro');
        if (f) { filtroVideo = f; videos(notas); }
      });
    });
    $('#zocalo-cerrar').addEventListener('click', function () {
      $('#zocalo').hidden = true; document.body.classList.add('sin-zocalo');
    });
  }

  // ---------- arranque ----------
  $('#fecha-hoy').textContent = new Intl.DateTimeFormat('es-AR', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'America/Argentina/Buenos_Aires' })
    .format(new Date()).replace(/^./, function (c) { return c.toUpperCase(); });
  medirCLS();

  fetch(FEED, { cache: 'no-store' })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function (datos) {
      var notas = datos.notas.slice().sort(function (a, b) { return new Date(b.fecha) - new Date(a.fecha); });
      notas.forEach(function (n) { porId[n.id] = n; });
      var destacada = lead(notas);
      secundarias(notas, breves(notas, destacada));
      videos(notas);
      ejes(notas);
      agenda(datos.encuentros || []);
      modoSistemas(datos);
      navegacion(notas);
      document.body.classList.remove('cargando');
      simularAvisos();
    })
    .catch(function () {
      document.body.classList.remove('cargando');
      $('#lead-prin').appendChild(h('p', { class: 'bajada', text: 'No se pudo leer el feed del CMS (enfoques_cms_mock.json). Abrí el piloto desde su link o desde un servidor: el navegador no lee archivos JSON con doble clic.' }));
    });
})();
