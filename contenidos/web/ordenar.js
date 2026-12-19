/* Orden visual de las herramientas de Contenidos (General redes y Jueves de CEOs). Lo inyecta contenidos/pagina.py.
   Solo reacomoda la interfaz: no cambia cómo se dibujan las piezas ni la lógica de cada control.
   1. El editor ocupa el alto de la ventana y la placa queda fija arriba (sticky) mientras se edita.
   2. Las páginas del carrusel pasan a una tira de miniaturas debajo de la placa.
   3. El panel se agrupa en 3 desplegables: Textos (abierto), Diseño y marca, Bloqueos / Plantilla. */
(function () {
  var D = document, W = window, f = W.frameElement, P = W.parent;

  /* ---------- 1. alto del editor y scroll ---------- */
  // elegir una placa o página no mueve la app: solo se desplaza el panel dentro del editor
  Element.prototype.scrollIntoView = function (o) {
    var r = this.getBoundingClientRect(), blk = (o && typeof o === 'object' && o.block) || 'start', y;
    if (blk === 'nearest') {
      if (r.top >= 0 && r.bottom <= innerHeight) return;
      y = r.top < 0 ? scrollY + r.top - 12 : scrollY + r.bottom - innerHeight + 12;
    } else if (blk === 'center') y = scrollY + r.top - (innerHeight - r.height) / 2;
    else y = scrollY + r.top - 12;
    W.scrollTo({ top: Math.max(0, y), behavior: (o && o.behavior) || 'auto' });
  };
  if (f) {
    var sc = (function () {
      var e = f.parentElement;
      while (e && e !== P.document.body) {
        var s = P.getComputedStyle(e).overflowY;
        if (s === 'auto' || s === 'scroll') return e;
        e = e.parentElement;
      }
      return P.document.scrollingElement;
    })();
    var alto = function () { f.style.setProperty('height', Math.max(560, P.innerHeight - 24) + 'px', 'important'); };
    alto();
    P.addEventListener('resize', alto);
    // la rueda primero trae el editor entero a la pantalla y después mueve el panel; al volver arriba, sigue la app
    W.addEventListener('wheel', function (e) {
      if (!f.isConnected) return;
      var t = f.getBoundingClientRect().top;
      if (e.deltaY > 0 && t > 8) { e.preventDefault(); sc.scrollBy(0, Math.min(e.deltaY, t - 8)); }
      else if (e.deltaY < 0 && W.scrollY <= 0 && t < 8) { e.preventDefault(); sc.scrollBy(0, e.deltaY); }
    }, { passive: false });
  }

  /* ---------- 3. panel en 3 grupos ---------- */
  var GRUPOS = {
    redes: { fijo: ['Formato', 'Sección'], diseno: ['Recurso de la efeméride', 'Foto', 'Ajustes de la pieza'] },
    jueves: { fijo: ['Pieza'], diseno: ['Logos', 'reglas'] }
  };
  function grupo(nombre, sub, abierto, clave) {
    var d = D.createElement('details');
    d.className = 'grp grp-' + clave;
    if (abierto) d.open = true;
    d.innerHTML = '<summary><b>' + nombre + '</b><small>' + sub + '</small></summary><div class="grp-b"></div>';
    return d;
  }
  function ordenar() {
    var pan = D.querySelector('.pan');
    if (!pan || pan.dataset.ord) return;
    pan.dataset.ord = '1';
    var tipo = D.getElementById('pre') ? 'jueves' : 'redes', G = GRUPOS[tipo];
    if (tipo === 'jueves') { // los logos salen de «Entrevistado» y pasan a Diseño y marca
      var lab = Array.prototype.find.call(pan.querySelectorAll('.step .lab'), function (l) { return /Logo de la empresa/.test(l.textContent); });
      if (lab) {
        var origen = lab.parentElement, paso = D.createElement('div');
        paso.className = 'step';
        paso.dataset.grupo = 'Logos';
        var n = lab;
        while (n) { var sig = n.nextSibling; paso.appendChild(n); n = sig; }
        origen.after(paso);
      }
    }
    var est = D.getElementById('estudio');
    var fijo = D.createElement('div'); fijo.className = 'grp-fijo';
    var gT = grupo('Textos', tipo === 'jueves' ? 'entrevistado, citas, placas y armado con IA' : 'titular, bajada, cita, páginas y armado con IA', true, 'textos');
    var gD = grupo('Diseño y marca', tipo === 'jueves' ? 'logos e imágenes con IA' : 'foto, recurso visual y ajustes de la pieza', false, 'diseno');
    var gB = grupo('Bloqueos / Plantilla', 'candados: qué queda fijo y qué pueden editar los CMs', false, 'bloqueos');
    Array.prototype.slice.call(pan.children).forEach(function (c) {
      if (c === est) { gB.lastChild.appendChild(c); return; }
      if (!c.classList.contains('step')) { gT.lastChild.appendChild(c); return; }
      var l = c.querySelector(':scope > label[data-t]');
      var k = c.dataset.grupo || (l && l.dataset.t) || (c.querySelector('.ai-reglas') ? 'reglas' : '');
      if (G.fijo.indexOf(k) >= 0) fijo.appendChild(c);
      else if (G.diseno.indexOf(k) >= 0) gD.lastChild.appendChild(c);
      else gT.lastChild.appendChild(c); // lo que no está en la lista queda en Textos: nunca se pierde un control
    });
    pan.prepend(fijo, gT, gD, gB);
    var ver = function () {
      gB.hidden = !est || est.hidden; // solo la Diseñadora y los admins ven los candados
      gD.hidden = !Array.prototype.some.call(gD.lastChild.children, function (x) { return !x.hidden; });
    };
    ver();
    if (est) { est.open = true; new MutationObserver(ver).observe(est, { attributes: true, attributeFilter: ['hidden'] }); }
    new MutationObserver(ver).observe(gD.lastChild, { attributes: true, subtree: false, childList: true, attributeFilter: ['hidden'] });
  }

  /* ---------- 2. miniaturas de las páginas debajo de la placa ---------- */
  var cache = {}, T = 0, pintando = false;
  function actual() { try { return st.page || 0; } catch (e) { return 0; } }
  function cv() { return D.getElementById('cv'); }
  function copiar(i) {
    var c = cv(), k = cache[i] || (cache[i] = D.createElement('canvas'));
    k.width = 120; k.height = Math.round(120 * c.height / c.width);
    k.getContext('2d').drawImage(c, 0, 0, k.width, k.height);
  }
  function pintarBoton(b, i) {
    var m = b.querySelector('canvas.mini');
    if (!m) {
      var s = D.createElement('span'); s.textContent = b.textContent;
      m = D.createElement('canvas'); m.className = 'mini';
      b.textContent = ''; b.append(m, s);
    }
    var src = cache[i];
    m.width = 120; m.height = src ? src.height : Math.round(120 * cv().height / cv().width);
    var x = m.getContext('2d'); x.clearRect(0, 0, m.width, m.height);
    if (src) x.drawImage(src, 0, 0);
  }
  function dibujarPagina(i) {
    if (typeof paginas === 'function') { // Jueves de CEOs
      var L = paginas();
      try { GUIA = null; } catch (e) {}
      dibujar(L[i]);
    } else draw(undefined, i); // General redes: con índice no toca la interfaz
  }
  function hayVideo() {
    try { return typeof paginas === 'function' && paginas().some(function (g) { return g.p && g.p.tipo === 'video'; }); }
    catch (e) { return true; }
  }
  function pasada() {
    var tabs = D.getElementById('tabs'), n = tabs ? tabs.querySelectorAll('button').length : 0;
    if (n < 2 || hayVideo()) return;
    var i = 0;
    var paso = function () {
      var cur = actual();
      if (i >= n) return;
      if (i !== cur) {
        pintando = true;
        try { dibujarPagina(i); copiar(i); } catch (e) {} finally {
          try { dibujarPagina(cur); } catch (e) {}
          pintando = false;
        }
        var b = tabs.querySelectorAll('button')[i];
        if (b) pintarBoton(b, i);
      }
      i++;
      (W.requestIdleCallback || setTimeout)(paso);
    };
    paso();
  }
  function tira() {
    var tabs = D.getElementById('tabs'), mid = D.querySelector('.mid');
    if (!tabs || !mid || tabs.dataset.tira) return;
    tabs.dataset.tira = '1';
    tabs.classList.add('tira');
    var ancla = mid.querySelector('.fondo-msg') || mid.querySelector('.cvbox');
    if (ancla) ancla.after(tabs);
    var alCambiar = function () {
      if (pintando) return;
      var bs = tabs.querySelectorAll('button');
      if (!bs.length) return;
      copiar(actual());
      bs.forEach(function (b, i) { pintarBoton(b, i); });
      clearTimeout(T); T = setTimeout(pasada, 900);
    };
    new MutationObserver(alCambiar).observe(tabs, { childList: true });
    alCambiar(); // las pestañas que ya estaban dibujadas al cargar
  }

  function iniciar() { ordenar(); tira(); }
  if (D.readyState === 'loading') D.addEventListener('DOMContentLoaded', iniciar); else iniciar();
})();
