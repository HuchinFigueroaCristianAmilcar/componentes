// Service worker de Glitch: guarda lo esencial y muestra una página sin conexión.
// Nunca guarda la API ni las pantallas de administración.
const VERSION = 'v1';
const ESTATICOS = 'glitch-estaticos-' + VERSION;
const PASES = 'glitch-pases-v1';   // se conserva entre versiones: son los pases del cliente
const ESENCIALES = [
  '/offline',
  '/static/estilos.css',
  '/static/bootstrap/css/bootstrap.min.css',
  '/static/bootstrap/js/bootstrap.bundle.min.js',
  '/static/icons/icon-192.png'
];

self.addEventListener('install', function (e) {
  e.waitUntil(
    caches.open(ESTATICOS).then(function (c) {
      return Promise.all(ESENCIALES.map(function (u) { return c.add(u).catch(function () {}); }));
    }).then(function () { return self.skipWaiting(); })
  );
});

self.addEventListener('activate', function (e) {
  e.waitUntil(
    caches.keys().then(function (nombres) {
      return Promise.all(nombres.filter(function (n) {
        return n !== ESTATICOS && n !== PASES;
      }).map(function (n) { return caches.delete(n); }));
    }).then(function () { return self.clients.claim(); })
  );
});

self.addEventListener('fetch', function (e) {
  var req = e.request;
  if (req.method !== 'GET') return;
  var url = new URL(req.url);
  if (url.origin !== location.origin) return;
  var ruta = url.pathname;
  if (ruta.indexOf('/api/') === 0 || ruta === '/sw.js' || ruta === '/validar' ||
      ruta === '/tablero' || ruta.indexOf('/admin') === 0) return;   // siempre en vivo

  // Pases: red primero y se guarda copia para mostrarlos sin conexión.
  if (ruta.indexOf('/pase/') === 0) {
    e.respondWith(
      fetch(req).then(function (r) {
        if (r.ok) { var copia = r.clone(); caches.open(PASES).then(function (c) { c.put(ruta, copia); }); }
        return r;
      }).catch(function () {
        return caches.open(PASES).then(function (c) { return c.match(ruta); }).then(function (r) {
          return r || caches.match('/offline');
        });
      })
    );
    return;
  }

  // Archivos estáticos: caché primero.
  if (ruta.indexOf('/static/') === 0) {
    e.respondWith(
      caches.match(req).then(function (r) {
        return r || fetch(req).then(function (resp) {
          if (resp.ok) { var copia = resp.clone(); caches.open(ESTATICOS).then(function (c) { c.put(req, copia); }); }
          return resp;
        });
      })
    );
    return;
  }

  // Páginas: red primero; sin internet, la pantalla "Sin conexión".
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).catch(function () { return caches.match('/offline'); }));
  }
});
