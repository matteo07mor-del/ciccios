// Service worker minimo: rete per prima (così gli aggiornamenti si vedono subito),
// cache come ripiego se sei offline. Le richieste verso altri siti (prezzi e news live) non sono toccate.
const CACHE = 'segnali-v9';   // nuova versione: archivio news e ricerca per nome
const SHELL = ['./', 'index.html', 'news.js', 'manifest.json', 'icon.svg', 'icon-192.png', 'icon-512.png',
               'icon-maskable-512.png', 'apple-touch-icon.png', 'favicon-64.png',
               'fluid-hero.webp', 'fluid-dark.webp'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => Promise.all(SHELL.map(u => c.add(u).catch(() => {})))));
  self.skipWaiting();
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET' || url.origin !== self.location.origin) return;
  e.respondWith(
    fetch(e.request).then(resp => {
      if (resp.ok) { const copy = resp.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); }
      return resp;
    }).catch(() => caches.match(e.request))
  );
});
