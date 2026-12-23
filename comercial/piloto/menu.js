/* Enfoques · desplegable «Enfoques 2027»: abre al pasar el mouse, al tocar o con el teclado. Lo usan la portada, las
   notas y los listados de eventos. */
(function () {
  'use strict';
  var caja = document.querySelector('[data-ciclo]');
  if (!caja) return;
  var boton = caja.querySelector('.ciclo-btn'), menu = caja.querySelector('.ciclo-menu');
  var fijo = false, espera = 0; // fijo: lo abrió un clic, no se cierra al sacar el mouse
  function abierto() { return caja.classList.contains('abierto'); }
  function poner(si) {
    clearTimeout(espera);
    caja.classList.toggle('abierto', si);
    boton.setAttribute('aria-expanded', String(si));
    if (!si) fijo = false;
  }
  caja.addEventListener('pointerenter', function (e) { if (e.pointerType === 'mouse') poner(true); });
  caja.addEventListener('pointerleave', function (e) {
    if (e.pointerType !== 'mouse' || fijo) return;
    espera = setTimeout(function () { poner(false); }, 180);
  });
  boton.addEventListener('click', function () {
    if (abierto() && !fijo) { fijo = true; return; } // ya estaba abierto por el mouse: el clic lo deja abierto
    poner(!abierto()); fijo = abierto();
  });
  boton.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowDown') return;
    e.preventDefault(); poner(true); fijo = true;
    var a = menu.querySelector('a'); if (a) a.focus();
  });
  menu.addEventListener('keydown', function (e) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return;
    e.preventDefault();
    var l = Array.prototype.slice.call(menu.querySelectorAll('a')), i = l.indexOf(document.activeElement);
    l[(i + (e.key === 'ArrowDown' ? 1 : -1) + l.length) % l.length].focus();
  });
  menu.addEventListener('click', function (e) { if (e.target.closest('a')) poner(false); });
  document.addEventListener('click', function (e) { if (!caja.contains(e.target)) poner(false); });
  document.addEventListener('focusin', function (e) { if (abierto() && !caja.contains(e.target)) poner(false); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && abierto()) { poner(false); boton.focus(); } });
})();
