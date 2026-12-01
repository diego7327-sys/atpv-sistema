/* Service worker do app Diego Despachante.
   Não guarda dados do sistema (sempre busca do servidor = informação sempre atual).
   Só guarda o ícone/logo e mostra uma tela "sem internet" quando o celular estiver offline. */
var CACHE = 'diego-app-v1';
var OFFLINE = '/offline';
self.addEventListener('install', function (e) {
  e.waitUntil(caches.open(CACHE).then(function (c) {
    return c.addAll([OFFLINE, '/static/icons/icon-192.png', '/static/logo_diego.png']);
  }).then(function () { return self.skipWaiting(); }));
});
self.addEventListener('activate', function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    return Promise.all(ks.filter(function (k) { return k !== CACHE; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});
self.addEventListener('fetch', function (e) {
  if (e.request.mode !== 'navigate') return;          // API, PDFs, uploads: direto no servidor, sem cache
  e.respondWith(fetch(e.request).catch(function () { return caches.match(OFFLINE); }));
});
