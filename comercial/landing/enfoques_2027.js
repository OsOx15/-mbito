/* Enfoques 2027 · interactividad de la landing comercial (sin dependencias). */
(function () {
  'use strict';

  /* Contacto comercial: la consulta se arma como un correo (mailto) a esta dirección.
     Para cambiar el destinatario, editar solo esta línea. */
  var CONTACTO = { email: 'comercial@ambito.com' };

  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var esc = function (t) { return String(t).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); };
  var quieto = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* Regla de marca: cada «enfoque» o «Enfoques» del texto visible lleva la clase .brand-enfoque.
     Se aplica a la página al cargar y a cada bloque que se vuelve a pintar (pestañas, agenda, consulta). */
  var RE_ENFOQUE = /(^|[^A-Za-zÁÉÍÓÚáéíóúÑñ])(enfoques?)(?![A-Za-zÁÉÍÓÚáéíóúÑñ])/gi;
  function marcarEnfoque(raiz) {
    var w = document.createTreeWalker(raiz || document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        var p = n.parentNode;
        if (!p || p.closest('script, style, textarea, title, svg, .brand-enfoque, .no-marca, .url, .zocalo, .seccion, .placa, .banda, .reel-top, .yt-info')) return NodeFilter.FILTER_REJECT;
        RE_ENFOQUE.lastIndex = 0;
        return RE_ENFOQUE.test(n.nodeValue) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    var nodos = [];
    while (w.nextNode()) nodos.push(w.currentNode);
    nodos.forEach(function (n) {
      var f = document.createDocumentFragment(), t = n.nodeValue, ult = 0, m;
      RE_ENFOQUE.lastIndex = 0;
      while ((m = RE_ENFOQUE.exec(t))) {
        var ini = m.index + m[1].length;
        f.appendChild(document.createTextNode(t.slice(ult, ini)));
        var sp = document.createElement('span');
        sp.className = 'brand-enfoque';
        sp.textContent = m[2];
        f.appendChild(sp);
        ult = ini + m[2].length;
      }
      f.appendChild(document.createTextNode(t.slice(ult)));
      n.parentNode.replaceChild(f, n);
    });
  }

  /* ---------- 1. Tres instancias ---------- */
  var ETAPAS = {
    antes: {
      tit: 'La conversación empieza <em>antes del encuentro.</em>',
      des: 'Instalamos el tema en la audiencia de negocios de Ámbito y presentamos a los participantes como voces de referencia del sector.',
      items: [
        ['Anuncio en ámbito.com', 'Nota de presentación del encuentro con textuales de los participantes.'],
        ['Redes sociales', 'Dos posteos en los canales de Ámbito para convocar y anticipar la agenda.'],
        ['Newsletter', 'Dos envíos a la base de suscriptores de negocios.']
      ]
    },
    durante: {
      tit: 'Presencia institucional <em>con rigor periodístico.</em>',
      des: 'El panel presencial se amplifica en tiempo real con la transmisión y la cobertura del equipo especializado de Ámbito.',
      items: [
        ['Streaming en vivo', 'El encuentro completo, con la identidad audiovisual del ciclo.'],
        ['Cobertura de cada panel', 'Seguimiento periodístico de cada intervención y de cada eje temático.'],
        ['Entrevista uno a uno', 'Realizada por periodistas del staff de Negocios, con presencia de marca en placa.']
      ]
    },
    despues: {
      tit: 'Contenidos que <em>siguen circulando.</em>',
      des: 'El encuentro se convierte en piezas que viven en el ecosistema de Ámbito y que la empresa puede sumar a sus propios canales.',
      items: [
        ['Edición especial', 'Publicación destacada en la home de Ámbito y nota de cada speaker.'],
        ['Cápsulas audiovisuales', 'Los momentos clave de cada intervención, para YouTube y reels.'],
        ['Sección ECOS de Enfoques', 'Contenidos con amplificación en redes sociales.']
      ]
    }
  };

  function mostrarEtapa(clave, foco) {
    var d = ETAPAS[clave];
    $$('.etapa').forEach(function (b) {
      var si = b.dataset.etapa === clave;
      b.setAttribute('aria-selected', si);
      b.tabIndex = si ? 0 : -1;
      if (si && foco) b.focus();
    });
    var p = $('#panel-etapa');
    p.setAttribute('aria-labelledby', 't-' + clave);
    p.classList.remove('entra');
    p.innerHTML = '<div><p class="tit">' + d.tit + '</p><p class="des">' + d.des + '</p></div>' +
      '<ul class="items">' + d.items.map(function (it) { return '<li><b>' + it[0] + '</b><span>' + it[1] + '</span></li>'; }).join('') + '</ul>';
    void p.offsetWidth;
    p.classList.add('entra');
    marcarEnfoque(p);
  }

  /* ---------- 2. Previsualizador multiplataforma ---------- */
  var IMG = 'enfoques-2027/';
  /* clip en loop, sin sonido y liviano; con «reducir movimiento» queda quieto con sus controles */
  function clip(nombre, etiqueta) {
    return '<video src="' + IMG + nombre + '.mp4" poster="' + IMG + nombre + '.jpg" muted loop playsinline preload="metadata"' +
      (quieto ? ' controls' : ' autoplay') + ' aria-label="' + etiqueta + '"></video>';
  }
  var MOCKS = {
    web: '<div class="mock"><div class="barra"><i></i><i></i><i></i><span class="url">ambito.com/ecos-de-enfoques</span></div>' +
      '<div class="pag"><div class="seccion"><span>ECOS · 2027</span><img class="logo" src="' + IMG + 'enfoques_logo_azul.png" alt="Enfoques"></div>' +
      '<p class="tit-nota">“Lo que se decide en esta mesa llega a toda la cadena de valor”</p>' +
      '<p class="baj">Entrevista uno a uno tras el panel central de Enfoques 2027: inversión, financiamiento y horizonte del sector.</p>' +
      '<div class="foto" role="img" aria-label="Foto del encuentro en duotono cobalto"></div>' +
      '<div class="firma"><span>Por <b>Staff de Negocios</b></span><span>·</span><span>Publicado en ámbito.com y newsletter</span></div></div></div>' +
      '<p class="mock-pie">Así se publica la nota de cada speaker.</p>',
    streaming: '<div class="mock"><div class="video"><span class="vivo"><i></i>EN VIVO</span>' +
      '<div class="zocalo"><div class="z1"><b>Nombre Apellido</b><span>CEO · Empresa participante</span></div><div class="z2"><img class="logo" src="' + IMG + 'enfoques_logo_blanco.png" alt="Enfoques"><span class="anio">2027</span></div></div>' +
      '<div class="linea-t"><i></i></div></div></div>' +
      '<p class="mock-pie">El panel en vivo, con los zócalos del ciclo.</p>',
    youtube: '<div class="mock yt"><div class="video con-clip">' + clip('enfoques_youtube', 'Intro y outro de Enfoques en el reproductor de YouTube') + '<div class="linea-t"><i style="width:12%"></i></div></div>' +
      '<div class="yt-info"><p class="yt-tit">ENFOQUES 2027 · FINANZAS &amp; INVERSIONES: EL PANEL COMPLETO</p>' +
      '<div class="yt-fila"><div class="yt-canal"><span class="yt-av"><img src="' + IMG + 'logo_ambito_blanco.png" alt=""></span>' +
      '<span class="yt-nom"><b>Ámbito</b><span>Canal oficial</span></span><span class="yt-sus">Suscribirse</span></div>' +
      '<div class="yt-acc" aria-hidden="true"><span class="yt-like"><svg viewBox="0 0 24 24"><path d="M7 10v11H3V10h4zm2 11h8.5a2 2 0 0 0 2-1.6l1.4-7A2 2 0 0 0 19 10h-5l.8-4a1.6 1.6 0 0 0-2.9-1.2L9 10v11z"/></svg>Me gusta<i></i><svg viewBox="0 0 24 24" class="no"><path d="M17 14V3h4v11h-4zm-2-11H6.5a2 2 0 0 0-2 1.6l-1.4 7A2 2 0 0 0 5 14h5l-.8 4a1.6 1.6 0 0 0 2.9 1.2L15 14V3z"/></svg></span>' +
      '<span><svg viewBox="0 0 24 24"><path d="M14 5l7 7-7 7v-4c-5 0-8 1.5-11 5 1-5 4-10 11-11V5z"/></svg>Compartir</span>' +
      '<span><svg viewBox="0 0 24 24"><path d="M3 6h12v2H3V6zm0 5h12v2H3v-2zm0 5h8v2H3v-2zm14-2V10h2v4h4v2h-4v4h-2v-4h-4v-2h4z"/></svg>Guardar</span><span class="yt-mas">···</span></div></div>' +
      '<div class="yt-desc"><p><b>Estreno: 5 de mayo de 2027</b> · #Enfoques2027 #Finanzas</p>' +
      '<p>El panel completo del encuentro de Finanzas &amp; Inversiones y las cápsulas con los momentos clave de cada speaker.</p>' +
      '<div class="yt-caps"><span>Panel completo</span><span>Cápsula 1</span><span>Cápsula 2</span><span>Entrevista</span></div></div></div></div>' +
      '<p class="mock-pie">El panel completo y las cápsulas con los momentos clave.</p>',
    redes: '<div class="mock cel"><div class="pantalla reel">' + clip('enfoques_redes', 'Reel con la intro y el outro de Enfoques') + '</div></div>' +
      '<p class="mock-pie">Reel con la intro y el outro del ciclo, para Instagram, TikTok y LinkedIn.</p>',
    newsletter: '<div class="mock mail"><div class="cab"><b>De:</b> Ámbito · Negocios<br><b>Para:</b> suscriptores<span class="asunto">Enfoques 2027: lo que dejó el panel de Real Estate</span></div>' +
      '<div class="banda"><img class="logo" src="' + IMG + 'enfoques_logo_blanco.png" alt="Enfoques"><p>Un mismo desafío. <em>Múltiples perspectivas.</em></p></div>' +
      '<div class="cuerpo-mail">Los protagonistas del sector analizaron crédito, costos y nuevas demandas. Leé las entrevistas y mirá las cápsulas del encuentro.<br><a href="#ecosistema" tabindex="-1">Leer en ámbito.com</a></div></div>' +
      '<p class="mock-pie">Envío a la base de suscriptores de negocios.</p>'
  };

  function mostrarPlataforma(clave, foco) {
    $$('.plat').forEach(function (b) {
      var si = b.dataset.plat === clave;
      b.setAttribute('aria-selected', si);
      b.tabIndex = si ? 0 : -1;
      if (si && foco) b.focus();
    });
    var e = $('#escenario');
    e.innerHTML = '<div class="entra" style="width:100%;display:grid;justify-items:center">' + MOCKS[clave] + '</div>';
    marcarEnfoque(e);
    var v = $('video', e);
    if (v && !quieto) { var pr = v.play(); if (pr && pr.catch) pr.catch(function () {}); }
  }

  /* navegación con flechas entre pestañas */
  function flechas(selector, atributo, fn) {
    $$(selector).forEach(function (b, i, todos) {
      b.addEventListener('click', function () { fn(b.dataset[atributo]); });
      b.addEventListener('keydown', function (ev) {
        var d = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[ev.key];
        if (!d) return;
        ev.preventDefault();
        var sig = todos[(i + d + todos.length) % todos.length];
        fn(sig.dataset[atributo], true);
      });
    });
  }

  /* ---------- 3. Agenda 2027 (fechas y nombres de la presentación aprobada) ---------- */
  var EJES = { negocios: 'Estrategia y negocios', futuro: 'Sostenibilidad y futuro' };
  var MESES = ['abril', 'mayo', 'junio', 'agosto', 'septiembre', 'noviembre'];
  var INCLUYE = [
    'Panel presencial moderado por periodistas del staff de Negocios.',
    'Streaming en vivo y presencia de marca en placa.',
    'Entrevista uno a uno para la sección ECOS de Enfoques.',
    'Nota del speaker, cápsulas audiovisuales y placas para redes.'
  ];
  var AGENDA = [
    { d: 15, mes: 'abril', nombre: 'Futuro Sostenible', eje: 'futuro', des: 'Estrategias ESG, descarbonización, economía circular y nuevos estándares para acceder a financiamiento verde.', aud: 'Directores de sustentabilidad, asuntos corporativos y finanzas; inversores de impacto y referentes institucionales.' },
    { d: 22, mes: 'abril', nombre: 'CannaB2B', eje: 'negocios', des: 'Marco regulatorio, desarrollo productivo, biotecnología y oportunidades de exportación de una industria en expansión.', aud: 'Empresas de la cadena productiva, laboratorios, inversores, especialistas regulatorios y funcionarios del sector.' },
    { d: 5, mes: 'mayo', nombre: 'Finanzas & Inversiones', eje: 'negocios', des: 'Mercado de capitales, crédito corporativo, coyuntura macroeconómica y asignación de capital para 2027.', aud: 'CFOs, bancos, sociedades de bolsa, fondos de inversión, aseguradoras y family offices.' },
    { d: 19, mes: 'mayo', nombre: 'Riesgos & Seguros', eje: 'negocios', des: 'Gestión de la incertidumbre, ciberseguridad, cobertura climática y transformación digital de la industria aseguradora.', aud: 'Aseguradoras, brokers, gerentes de riesgo, áreas legales y de tecnología de grandes empresas.' },
    { d: 9, mes: 'junio', nombre: 'Turismo 360°', eje: 'negocios', des: 'Conectividad, inversión hotelera, experiencias de alto valor y posicionamiento internacional de los destinos argentinos.', aud: 'Cadenas hoteleras, aerolíneas, operadores, desarrolladores y organismos de promoción turística.' },
    { d: 23, mes: 'junio', nombre: 'Innovación & IA', eje: 'futuro', des: 'Inteligencia artificial aplicada a la productividad, talento, automatización y nuevos modelos de negocio.', aud: 'CEOs, CTOs, líderes de transformación digital, startups, fondos de capital emprendedor y academia.' },
    { d: 12, mes: 'agosto', nombre: 'Movilidad Sostenible', eje: 'futuro', des: 'Electromovilidad, logística eficiente, infraestructura de carga y transición energética aplicada al transporte.', aud: 'Automotrices, empresas de logística, energía e infraestructura, flotas corporativas y gobiernos locales.' },
    { d: 9, mes: 'septiembre', nombre: 'Real Estate', eje: 'negocios', des: 'Desarrollos urbanos, crédito hipotecario, costos de construcción y nuevas demandas de espacios corporativos y residenciales.', aud: 'Desarrolladores, constructoras, bancos, brokers inmobiliarios, inversores y estudios de arquitectura.' },
    { d: 30, mes: 'septiembre', nombre: 'Energía & Minería', eje: 'futuro', des: 'Vaca Muerta, litio, cobre, infraestructura energética y el rol de la Argentina en la transición global.', aud: 'Operadoras, mineras, proveedores de servicios, inversores, cámaras sectoriales y funcionarios provinciales.' },
    { d: 17, mes: 'noviembre', nombre: 'Cita de CEOs', eje: 'negocios', des: 'El encuentro de cierre con los principales referentes empresariales para proyectar la agenda económica 2028.', aud: 'CEOs y presidentes de compañías líderes de distintas industrias.' }
  ];
  var filtro = { eje: 'todos', mes: 'todos' }, abierto = null;
  var cap = function (m) { return m.charAt(0).toUpperCase() + m.slice(1); };
  var tema = function (e) { return e.d + ' de ' + e.mes + ' · ' + e.nombre; };

  function chips() {
    var ejes = [['todos', 'Todos los ejes']].concat(Object.keys(EJES).map(function (k) { return [k, EJES[k]]; }));
    $('#f-eje').innerHTML = ejes.map(function (x) { return '<button class="chip" type="button" data-eje="' + x[0] + '" aria-pressed="' + (filtro.eje === x[0]) + '">' + x[1] + '</button>'; }).join('');
    var cuantos = function (m) {
      return AGENDA.filter(function (e) { return e.mes === m && (filtro.eje === 'todos' || e.eje === filtro.eje); }).length;
    };
    if (filtro.mes !== 'todos' && !cuantos(filtro.mes)) filtro.mes = 'todos';
    var meses = [['todos', 'Todo el año']].concat(MESES.map(function (m) { return [m, cap(m)]; }));
    $('#f-mes').innerHTML = meses.map(function (x) {
      var n = x[0] === 'todos' ? 0 : cuantos(x[0]), off = x[0] !== 'todos' && !n;
      return '<button class="chip" type="button" data-mes="' + x[0] + '" aria-pressed="' + (filtro.mes === x[0]) + '"' +
        (off ? ' disabled title="Sin encuentros de este eje en ' + x[1] + '"' : '') + '>' + x[1] +
        (n ? ' <span class="cant">' + n + '</span>' : '') + '</button>';
    }).join('');
  }

  var NUM_MES = { abril: 3, mayo: 4, junio: 5, agosto: 7, septiembre: 8, noviembre: 10 };
  var DIAS = ['Domingo', 'Lunes', 'Martes', 'Miércoles', 'Jueves', 'Viernes', 'Sábado'];

  /* lista editorial: Fecha | Título | Eje | + (el detalle se despliega dentro de la fila) */
  function agenda() {
    var g = $('#lista');
    var lista = AGENDA.filter(function (e) {
      return (filtro.eje === 'todos' || e.eje === filtro.eje) && (filtro.mes === 'todos' || e.mes === filtro.mes);
    });
    if (abierto !== null && lista.indexOf(AGENDA[abierto]) < 0) abierto = null;
    $('#cuenta').textContent = lista.length === 1 ? '1 encuentro' : lista.length + ' encuentros' + (lista.length === AGENDA.length ? ' en 2027' : '');
    if (!lista.length) { g.innerHTML = '<li class="vacio-agenda">No hay encuentros con ese eje en ese mes. Probá con «Todo el año».</li>'; return; }
    g.innerHTML = lista.map(function (e) {
      var i = AGENDA.indexOf(e), ab = abierto === i;
      var dia = DIAS[new Date(2027, NUM_MES[e.mes], e.d).getDay()];
      return '<li class="fila' + (ab ? ' abierta' : '') + '">' +
        '<button class="fila-cab" type="button" data-i="' + i + '" aria-expanded="' + ab + '" aria-controls="det-' + i + '">' +
        '<span class="fecha">' + e.d + ' de ' + e.mes + '<span>' + dia.toLowerCase() + '</span></span>' +
        '<span class="nombre">' + esc(e.nombre) + '</span>' +
        '<span class="pill ' + e.eje + '">' + EJES[e.eje] + '</span>' +
        '<span class="mas" aria-hidden="true"></span></button>' +
        '<div class="det" id="det-' + i + '"' + (ab ? '' : ' inert') + '><div><div class="det-in">' +
        '<div><h4>El encuentro</h4><p class="des">' + esc(e.des) + '</p>' +
        '<button class="btn btn-1" type="button" data-consulta="' + esc(tema(e)) + '">Consultar por este encuentro <span class="fl" aria-hidden="true">→</span></button></div>' +
        '<div><h4>Qué incluye</h4><ul>' + INCLUYE.map(function (x) { return '<li>' + x + '</li>'; }).join('') + '</ul></div>' +
        '<div><h4>Perfil de audiencia</h4><p class="aud">' + esc(e.aud) + '</p></div>' +
        '</div></div></div></li>';
    }).join('');
    marcarEnfoque(g);
  }

  function alternarFila(i) {
    abierto = abierto === i ? null : i;
    $$('#lista .fila').forEach(function (li) {
      var b = $('.fila-cab', li), d = $('.det', li), si = +b.dataset.i === abierto;
      li.classList.toggle('abierta', si);
      b.setAttribute('aria-expanded', si);
      if (si) d.removeAttribute('inert'); else d.setAttribute('inert', '');
    });
  }

  /* ---------- 4. Panel de consulta: encuentros, idea y envío por correo ---------- */
  var ultimoFoco = null, elegidos = [];
  function fechasConsulta() {
    var html = MESES.map(function (m) {
      var del = AGENDA.filter(function (e) { return e.mes === m; });
      return '<div class="c-mes"><span class="c-mes-nom">' + cap(m) + '</span><div class="c-dias">' + del.map(function (e) {
        var i = AGENDA.indexOf(e), si = elegidos.indexOf(i) >= 0;
        return '<label class="c-dia' + (si ? ' si' : '') + '"><input type="checkbox" value="' + i + '"' + (si ? ' checked' : '') + '>' +
          '<b>' + e.d + '</b><span>' + esc(e.nombre) + '</span></label>';
      }).join('') + '</div></div>';
    }).join('');
    $('#c-fechas').innerHTML = html;
    $('#c-cuantos').textContent = elegidos.length ? '· ' + elegidos.length + (elegidos.length === 1 ? ' elegido' : ' elegidos') : '· elegí uno o varios';
    actualizarMail();
  }
  function mensaje() {
    var enc = elegidos.slice().sort(function (a, b) { return a - b; }).map(function (i) { return '- ' + tema(AGENDA[i]); });
    var idea = $('#c-idea').value.trim();
    return {
      asunto: 'Consulta Enfoques 2027' + (elegidos.length === 1 ? ' · ' + AGENDA[elegidos[0]].nombre : elegidos.length ? ' · ' + elegidos.length + ' encuentros' : ''),
      cuerpo: 'Hola, equipo comercial de Ámbito:\n\nMe interesa participar en Enfoques 2027 con la propuesta Marca + speaker.\n\n' +
        'Encuentros de interés:\n' + (enc.length ? enc.join('\n') : '- A definir') + '\n\n' +
        'Idea, tema o enfoque para nuestra empresa:\n' + (idea || '(a conversar)') + '\n\n' +
        '¿Me comparten disponibilidad de cupos y el detalle de la propuesta?\n\nNombre y empresa:\nTeléfono:\n'
    };
  }
  function actualizarMail() {
    var m = mensaje();
    $('#c-mail').href = 'mailto:' + CONTACTO.email + '?subject=' + encodeURIComponent(m.asunto) + '&body=' + encodeURIComponent(m.cuerpo);
  }
  function abrirConsulta(topico) {
    ultimoFoco = document.activeElement;
    var t = topico || '';
    elegidos = [];
    AGENDA.forEach(function (e, i) { if (t && tema(e) === t) elegidos.push(i); });
    $('#c-titulo').innerHTML = t ? 'Enfoques 2027 · <em>' + esc(t.split(' · ').pop()) + '</em>' : 'Sumá tu empresa a <em>Enfoques 2027.</em>';
    marcarEnfoque($('#c-titulo'));
    $('#c-intro').textContent = t
      ? 'Ya marcamos este encuentro. Sumá otros si te interesan y contanos tu idea: te respondemos con disponibilidad y el detalle de la participación.'
      : 'Elegí los encuentros que te interesan y contanos tu idea: te respondemos con disponibilidad y el detalle de la participación.';
    $('#c-ok').textContent = '';
    fechasConsulta();
    var v = $('#velo'), c = $('#consulta');
    v.hidden = false; c.hidden = false;
    requestAnimationFrame(function () { v.classList.add('abierto'); c.classList.add('abierto'); });
    document.body.classList.add('trabado');
    setTimeout(function () { $('#c-cerrar').focus(); }, quieto ? 0 : 60);
  }

  function cerrarConsulta() {
    var v = $('#velo'), c = $('#consulta');
    if (c.hidden) return;
    v.classList.remove('abierto'); c.classList.remove('abierto');
    document.body.classList.remove('trabado');
    setTimeout(function () { v.hidden = true; c.hidden = true; }, quieto ? 0 : 450);
    if (ultimoFoco && ultimoFoco.focus) ultimoFoco.focus();
  }

  function copiar() {
    var m = mensaje(), ok = $('#c-ok');
    var txt = 'Para: ' + CONTACTO.email + '\nAsunto: ' + m.asunto + '\n\n' + m.cuerpo;
    var listo = function () { ok.textContent = 'Mensaje copiado. Pegalo en un correo a ' + CONTACTO.email + '.'; };
    var aMano = function () {
      var ta = document.createElement('textarea');
      ta.value = txt; ta.setAttribute('readonly', ''); ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select();
      try { document.execCommand('copy'); listo(); } catch (e) { ok.textContent = 'No se pudo copiar: escribinos a ' + CONTACTO.email + '.'; }
      document.body.removeChild(ta);
    };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(txt).then(listo, aMano);
    else aMano();
  }

  /* foco atrapado dentro del panel mientras está abierto */
  document.addEventListener('keydown', function (ev) {
    var c = $('#consulta');
    if (c.hidden) return;
    if (ev.key === 'Escape') { cerrarConsulta(); return; }
    if (ev.key !== 'Tab') return;
    var f = $$('button, a[href], textarea, input', c).filter(function (x) { return x.offsetParent !== null; });
    if (!f.length) return;
    if (ev.shiftKey && document.activeElement === f[0]) { ev.preventDefault(); f[f.length - 1].focus(); }
    else if (!ev.shiftKey && document.activeElement === f[f.length - 1]) { ev.preventDefault(); f[0].focus(); }
  });

  /* ---------- 5. Micro-interacciones: aparición, progreso de lectura y sección activa ---------- */
  function aparecer() {
    var els = $$('.aparece');
    if (quieto || !('IntersectionObserver' in window)) { els.forEach(function (e) { e.classList.add('visible'); }); return; }
    var io = new IntersectionObserver(function (ent) {
      ent.forEach(function (x) { if (x.isIntersecting) { x.target.classList.add('visible'); io.unobserve(x.target); } });
    }, { rootMargin: '0px 0px -8% 0px', threshold: .08 });
    els.forEach(function (e, i) { e.style.transitionDelay = (i % 4) * 70 + 'ms'; io.observe(e); });
  }

  function lectura() {
    var b = $('#progreso'), nav = $('#nav'), links = $$('.nav ul a'), pend = false;
    var secciones = links.map(function (a) { return $(a.getAttribute('href')); });
    function pintar() {
      pend = false;
      var h = document.documentElement, max = h.scrollHeight - h.clientHeight;
      b.style.transform = 'scaleX(' + (max > 0 ? Math.min(1, h.scrollTop / max) : 0) + ')';
      nav.classList.toggle('con-sombra', h.scrollTop > 8);
      var actual = -1;
      secciones.forEach(function (s, i) { if (s && s.getBoundingClientRect().top < 140) actual = i; });
      links.forEach(function (a, i) { a.classList.toggle('activo', i === actual); });
    }
    window.addEventListener('scroll', function () { if (!pend) { pend = true; requestAnimationFrame(pintar); } }, { passive: true });
    pintar();
  }

  /* ---------- 6. Isotipo vivo: los dos círculos convergen, aparece la lente y se revela el punto ---------- */
  function isotipos() {
    var hero = $('#iso-hero'), otros = $$('[data-iso="scroll"]');
    /* el hero es la escena 3D: la intro junta los aros y el scroll los vuelve a abrir apenas;
       el giro en 3D y la deriva corren solos en CSS */
    if (quieto) return; /* sin movimiento: el isotipo queda armado, como en el kit */
    var t0 = null, pend = false;
    var lim = function (x) { return Math.max(0, Math.min(1, x)); };
    var suave = function (x) { return 1 - Math.pow(1 - x, 3); };
    function fijar(el, u, l, r) {
      el.style.setProperty('--u', u.toFixed(3));
      el.style.setProperty('--l', l.toFixed(3));
      el.style.setProperty('--r', r.toFixed(2));
    }
    function pintar(ahora) {
      pend = false;
      var vh = window.innerHeight;
      if (hero) {
        if (t0 === null) t0 = ahora;
        var intro = suave(lim((ahora - t0) / 1600));
        var s = lim(window.scrollY / (vh * 0.9));
        fijar(hero, (1 - intro) + s * 0.45, intro * (1 - s * 0.7), s * 14);
        if (intro < 1) pedir();
      }
      otros.forEach(function (el) {
        var sec = el.closest('section').getBoundingClientRect();
        var p = suave(lim((vh * 0.8 - sec.top) / (Math.min(sec.height, vh) * 0.7)));
        fijar(el, 1 - p, p, (1 - p) * -12);
      });
    }
    function pedir() { if (!pend) { pend = true; requestAnimationFrame(pintar); } }
    window.addEventListener('scroll', pedir, { passive: true });
    window.addEventListener('resize', pedir);
    pedir();
  }

  /* ---------- 6b. KPIs: conteo suave al entrar en pantalla ---------- */
  function conteos() {
    var bs = $$('.kpi b[data-cuenta]');
    if (quieto || !bs.length || !('IntersectionObserver' in window)) return;
    bs.forEach(function (b) { var m = b.dataset.cuenta.match(/^(\D*)(\d+)$/); b.textContent = m[1] + '0'; });
    var io = new IntersectionObserver(function (ent) {
      if (!ent.some(function (x) { return x.isIntersecting; })) return;
      io.disconnect();
      bs.forEach(function (b, k) {
        var m = b.dataset.cuenta.match(/^(\D*)(\d+)$/), pre = m[1], fin = +m[2], t0 = null, dur = 1300 + k * 120;
        function paso(ahora) {
          if (t0 === null) t0 = ahora;
          var x = Math.min(1, (ahora - t0) / dur), e = 1 - Math.pow(1 - x, 3);
          b.textContent = pre + Math.round(fin * e);
          if (x < 1) requestAnimationFrame(paso);
        }
        setTimeout(function () { requestAnimationFrame(paso); }, 150 + k * 90);
      });
    }, { threshold: .7 });
    io.observe($('.kpis'));
  }

  /* ---------- 6c. Visor de la sala: arrastrar para recorrerla, de punta a punta ---------- */
  function visorSala() {
    var s = $('#sala'), marco = $('#sala-marco'), img = $('#sala-img'), pos = $('#sala-pos'), abrir = $('#abrir-sala');
    if (!s || !abrir) return;
    var x = 0, y = 0, minX = 0, minY = 0, arr = null, auto = null, previo = null;
    function medir() {
      var W = marco.clientWidth, H = marco.clientHeight;
      var h = H * 1.15, w = h * img.naturalWidth / img.naturalHeight;
      if (w < W * 1.25) { w = W * 1.25; h = w * img.naturalHeight / img.naturalWidth; }
      img.style.width = w + 'px'; img.style.height = h + 'px';
      minX = Math.min(0, W - w); minY = Math.min(0, H - h);
    }
    function pintar() {
      x = Math.max(minX, Math.min(0, x)); y = Math.max(minY, Math.min(0, y));
      img.style.transform = 'translate3d(' + x + 'px,' + y + 'px,0)';
      pos.style.left = (minX ? (x / minX) * 100 : 0) + '%';
    }
    function pararAuto() { if (auto) { cancelAnimationFrame(auto); auto = null; } }
    function paseo() { /* una pasada lenta del público al set para mostrar que se puede recorrer */
      var t0 = null, x0 = 0, y0 = minY / 2;
      function f(ahora) {
        if (t0 === null) t0 = ahora;
        var k = Math.min(1, (ahora - t0) / 5200), e = k < .5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
        x = x0 + (minX - x0) * e; y = y0; pintar();
        if (k < 1) auto = requestAnimationFrame(f); else auto = null;
      }
      auto = requestAnimationFrame(f);
    }
    function abrirSala() {
      previo = document.activeElement && document.activeElement !== document.body ? document.activeElement : abrir;
      s.hidden = false; document.body.classList.add('trabado');
      requestAnimationFrame(function () {
        s.classList.add('abierto');
        var listo = function () { medir(); x = 0; y = minY / 2; pintar(); if (!quieto) paseo(); };
        if (img.complete && img.naturalWidth) listo(); else img.addEventListener('load', listo, { once: true });
        marco.focus({ preventScroll: true });
      });
    }
    function cerrarSala() {
      if (s.hidden) return;
      pararAuto(); s.classList.remove('abierto'); document.body.classList.remove('trabado');
      setTimeout(function () { s.hidden = true; }, quieto ? 0 : 300);
      if (previo && previo.focus) previo.focus();
    }
    abrir.addEventListener('click', abrirSala);
    $('#sala-cerrar').addEventListener('click', cerrarSala);
    s.addEventListener('click', function (ev) { if (ev.target === s) cerrarSala(); });
    marco.addEventListener('pointerdown', function (ev) {
      pararAuto(); arr = { px: ev.clientX, py: ev.clientY, x: x, y: y };
      marco.setPointerCapture(ev.pointerId); marco.classList.add('arrastrando');
    });
    marco.addEventListener('pointermove', function (ev) {
      if (!arr) return;
      x = arr.x + (ev.clientX - arr.px); y = arr.y + (ev.clientY - arr.py); pintar();
    });
    var soltar = function () { arr = null; marco.classList.remove('arrastrando'); };
    marco.addEventListener('pointerup', soltar); marco.addEventListener('pointercancel', soltar);
    marco.addEventListener('wheel', function (ev) { ev.preventDefault(); pararAuto(); x -= (ev.deltaX || ev.deltaY); pintar(); }, { passive: false });
    window.addEventListener('resize', function () { if (!s.hidden) { medir(); pintar(); } });
    document.addEventListener('keydown', function (ev) {
      if (s.hidden) return;
      if (ev.key === 'Escape') { cerrarSala(); return; }
      var d = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[ev.key];
      if (d) { ev.preventDefault(); pararAuto(); x += d[0]; y += d[1]; pintar(); }
      if (ev.key === 'Tab') { ev.preventDefault(); (document.activeElement === marco ? $('#sala-cerrar') : marco).focus(); }
    });
  }

  /* ---------- 7. Precio: descubrimiento ---------- */
  function precio() {
    var bloque = $('#precio-bloque'), btn = $('#ver-precio'), val = $('#precio-valor');
    if (!bloque || !btn || quieto) return; /* sin JS o con «reducir movimiento», el precio se ve directo */
    var total = +val.dataset.valor, txt = val.textContent;
    bloque.classList.add('cerrado');
    btn.hidden = false;
    btn.addEventListener('click', function () {
      bloque.classList.remove('cerrado');
      bloque.classList.add('revelado');
      var t0 = null;
      var fmt = function (n) { return '$' + Math.round(n).toLocaleString('es-AR'); };
      function paso(ahora) {
        if (t0 === null) t0 = ahora;
        var k = Math.min(1, (ahora - t0) / 1100), e = 1 - Math.pow(1 - k, 3);
        val.textContent = k < 1 ? fmt(Math.round(total * e / 10000) * 10000) : txt;
        if (k < 1) requestAnimationFrame(paso);
      }
      requestAnimationFrame(paso);
      setTimeout(function () { var c = $('.btn', bloque); if (c) c.focus({ preventScroll: true }); }, 700);
    });
  }

  /* ---------- inicio ---------- */
  document.addEventListener('click', function (ev) {
    var c = ev.target.closest('[data-consulta]');
    if (c) { abrirConsulta(c.dataset.consulta); return; }
    var en = ev.target.closest('.fila-cab');
    if (en) { alternarFila(+en.dataset.i); return; }
    var ch = ev.target.closest('.chip');
    if (ch) {
      if (ch.dataset.eje) filtro.eje = ch.dataset.eje;
      if (ch.dataset.mes) filtro.mes = ch.dataset.mes;
      chips(); agenda();
      var mismo = $('.chip[data-' + (ch.dataset.eje ? 'eje' : 'mes') + '="' + (ch.dataset.eje || ch.dataset.mes) + '"]');
      if (mismo) mismo.focus({ preventScroll: true });
    }
  });
  $('#velo').addEventListener('click', cerrarConsulta);
  $('#c-cerrar').addEventListener('click', cerrarConsulta);
  $('#c-copiar').addEventListener('click', copiar);
  $('#c-idea').addEventListener('input', actualizarMail);
  $('#c-fechas').addEventListener('change', function (ev) {
    var i = +ev.target.value, k = elegidos.indexOf(i);
    if (ev.target.checked && k < 0) elegidos.push(i); else if (!ev.target.checked && k >= 0) elegidos.splice(k, 1);
    ev.target.closest('.c-dia').classList.toggle('si', ev.target.checked);
    $('#c-cuantos').textContent = elegidos.length ? '· ' + elegidos.length + (elegidos.length === 1 ? ' elegido' : ' elegidos') : '· elegí uno o varios';
    actualizarMail();
  });
  $('#c-mail').addEventListener('click', function () {
    actualizarMail();
    $('#c-ok').textContent = 'Se abre tu correo con la consulta lista. ¿No se abrió? Tocá «Copiar mensaje» y envialo a ' + CONTACTO.email + '.';
  });

  flechas('.etapa', 'etapa', mostrarEtapa);
  flechas('.plat', 'plat', mostrarPlataforma);
  mostrarEtapa('antes');
  mostrarPlataforma('web');
  chips(); agenda();
  marcarEnfoque(document.body);
  precio();
  aparecer(); lectura(); isotipos(); conteos(); visorSala();
})();
