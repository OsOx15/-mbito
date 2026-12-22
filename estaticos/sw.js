/* Service Worker de la app de Ámbito.
   Guarda la pantalla de carga institucional (App Shell). Al abrir la app, primero pregunta a /health
   (respuesta instantánea): si el servidor está despierto, sigue normal; si está despertando (o responde
   la pantalla de espera de Render, que no trae la marca X-Ambito), muestra la pantalla de carga de Ámbito,
   que reintenta cada 2 segundos y abre la app sola cuando el servidor contesta. */
const VERSION = 'ambito-shell-v2';
const SHELL = ['/ambito/cargando.html', '/ambito/logo.png', '/ambito/favicon.png', '/ambito/icono_192.png'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k.startsWith('ambito-shell-') && k !== VERSION).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

async function despierto() {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), 2500);
  try {
    const r = await fetch('/health', { cache: 'no-store', signal: ctl.signal });
    if (!r.ok) return false;
    const d = await r.json();  // la pantalla de espera de Render no es este JSON
    return d && d.status === 'ok';
  } catch (_) {
    return false;
  } finally {
    clearTimeout(t);
  }
}

async function abrir(req) {
  // la pantalla de carga vuelve con ?despierto=1 cuando el servidor ya contestó: pasa directo
  if (new URL(req.url).searchParams.has('despierto') || await despierto()) return fetch(req);
  const shell = await caches.match('/ambito/cargando.html');
  return shell || fetch(req);
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith('/enfoques')) return; // sitio público: nunca la pantalla de carga de la app
  if (req.mode === 'navigate') {
    e.respondWith(abrir(req));
  } else if (url.pathname.startsWith('/ambito/') && url.pathname !== '/ambito/cargando.html') {
    // logo e íconos: primero lo guardado, así la pantalla de carga aparece al instante
    e.respondWith(caches.match(req).then(r => r || fetch(req)));
  }
});
