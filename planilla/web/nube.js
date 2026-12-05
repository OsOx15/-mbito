/* Planilla compartida: guarda en la base del equipo y trae los cambios de los demás.
   Lo inyecta planilla/pagina.py (con la clave) después de la planilla. Usa lo que expone en window.ambPlanilla:
   D, eds, KEY, render, team y msg. Si no hay conexión, la planilla sigue andando y guarda en este navegador. */
(function () {
  const C = window.AMB_NUBE, P = window.ambPlanilla;
  if (!C || !C.clave || !P) return;
  const { D, eds, KEY, render, team, msg } = P;
  const J = JSON.stringify, copia = o => JSON.parse(J(o));
  let ver = 0, base = null, pend = false, enviando = false, timer = null, listo = false;

  // aviso discreto: dónde quedan guardados los cambios
  const aviso = document.createElement('div');
  aviso.className = 'nube'; aviso.setAttribute('role', 'status');
  const ancla = document.getElementById('msg');
  if (ancla) ancla.parentNode.insertBefore(aviso, ancla); else document.body.appendChild(aviso);
  const estado = (t, e) => { aviso.textContent = t; aviso.dataset.e = e || 'ok'; };
  estado('Conectando con la planilla del equipo…', 'g');

  // el botón de datos de ejemplo borraría el trabajo de todos: con la planilla compartida no va
  const rs = document.getElementById('reset');
  if (rs && rs.parentElement) rs.parentElement.textContent = 'Los cambios se guardan para todo el equipo: cada persona ve lo mismo. Se actualiza sola cada pocos segundos.';

  const api = (m, body) => fetch('/api/planilla', {
    method: m, cache: 'no-store',
    headers: { 'X-Clave': C.clave, 'Content-Type': 'application/json' },
    body: body ? J(body) : undefined,
  });
  const actual = () => ({ D: copia(D), eds: copia(eds) });
  function aplicar(d) {
    D.splice(0, D.length, ...d.D); eds.splice(0, eds.length, ...d.eds);
    try { localStorage.setItem(KEY, J(d)); } catch (_) {}
    team(); render();
  }
  // mientras alguien escribe en un campo no se le cambia la planilla de golpe
  const escribiendo = () => { const a = document.activeElement; return !!a && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName); };

  // suma los cambios propios (desde la última versión común) a lo que guardó otra persona
  function fusionar(b, m, s) {
    const ix = a => new Map(a.map(r => [r.id, r]));
    const B = ix(b.D), Mi = ix(m.D), S = ix(s.D), out = [];
    for (const r of s.D) {
      const bb = B.get(r.id), mm = Mi.get(r.id);
      if (bb && !mm) { if (J(r) === J(bb)) continue; out.push(r); continue; } // la borré yo (si nadie la cambió)
      if (bb && mm && J(mm) !== J(bb)) { out.push(mm); continue; }            // la cambié yo: va lo mío
      out.push(r);
    }
    for (const r of m.D) { const bb = B.get(r.id); if (bb && !S.has(r.id) && J(r) !== J(bb)) out.push(r); } // la borró otro pero yo la cambié
    let n = Math.max(0, ...out.map(r => +r.id.slice(2) || 0), ...m.D.map(r => +r.id.slice(2) || 0));
    for (const r of m.D) {
      if (B.has(r.id)) continue;                                   // piezas nuevas mías
      const otra = S.get(r.id);
      if (otra) { if (J(otra) === J(r)) continue; n++; r.id = 'P-' + String(n).padStart(3, '0'); } // mismo número que una nueva de otro
      out.push(r);
    }
    const quitadas = b.eds.filter(e => !m.eds.includes(e)), nuevas = m.eds.filter(e => !b.eds.includes(e));
    return { D: out, eds: [...new Set([...s.eds.filter(e => !quitadas.includes(e)), ...nuevas])] };
  }

  async function subir() {
    clearTimeout(timer);
    if (enviando) { timer = setTimeout(subir, 500); return; }
    enviando = true;
    try {
      for (let i = 0; i < 4; i++) {
        const mio = actual();
        const r = await api('PUT', { version: ver, datos: mio });
        if (r.ok) {
          ver = (await r.json()).version; base = mio;
          pend = J(actual()) !== J(mio);
          if (pend) { timer = setTimeout(subir, 300); estado('Guardando…', 'g'); }
          else estado('Guardado para todo el equipo');
          return;
        }
        if (r.status === 409) {                          // guardó otra persona en el medio
          const d = await r.json();
          const f = d.datos ? fusionar(base || { D: [], eds: [] }, mio, d.datos) : mio;
          ver = d.version; base = d.datos ? copia(d.datos) : base;
          aplicar(f); msg('Se sumaron los cambios de otra persona del equipo.');
          continue;
        }
        throw new Error(r.status);
      }
      throw new Error('conflicto');
    } catch (_) {
      estado('Sin conexión: los cambios quedan en este navegador. Se reintenta solo.', 'x');
      timer = setTimeout(subir, 10000);
    } finally { enviando = false; }
  }

  async function traer() {
    if (enviando || pend) return;
    try {
      const r = await api('GET');
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      if (!listo && d.version === 0) {                    // primera vez: lo de este navegador arranca la planilla del equipo
        listo = true; base = { D: [], eds: [] }; ver = 0; pend = true; return subir();
      }
      listo = true;
      if (d.version !== ver) {
        if (escribiendo()) return;                        // se trae en la próxima vuelta
        ver = d.version; base = copia(d.datos); aplicar(d.datos);
      }
      estado('Guardado para todo el equipo');
    } catch (_) {
      estado('Sin conexión: los cambios quedan en este navegador. Se reintenta solo.', 'x');
    }
  }

  // la planilla avisa cada cambio con save(): se guarda al toque (agrupando lo que pase en 0,7 s)
  window.ambNube = { cambio() { if (!listo) return; pend = true; estado('Guardando…', 'g'); clearTimeout(timer); timer = setTimeout(subir, 700); } };
  traer();
  setInterval(() => { if (!document.hidden) traer(); }, 8000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) traer(); });
})();
