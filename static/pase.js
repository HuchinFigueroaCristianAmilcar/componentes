// Pase digital: compartir, refresco del estado y guardado para uso sin conexión.
(function () {
  var pase = document.getElementById('pase');
  if (!pase) return;
  var token = pase.dataset.token;

  // Compartir: menú nativo del celular; si no existe, copia el enlace.
  var btn = document.getElementById('compartir');
  var msg = document.getElementById('compartir-msg');
  if (btn) {
    btn.addEventListener('click', function () {
      var url = btn.dataset.url, titulo = btn.dataset.titulo;
      if (navigator.share) {
        navigator.share({ title: titulo, text: 'Mi pase de Glitch', url: url }).catch(function () {});
      } else if (navigator.clipboard) {
        navigator.clipboard.writeText(url).then(function () { msg.textContent = 'Enlace copiado.'; },
          function () { msg.textContent = url; });
      } else {
        msg.textContent = url;
      }
    });
  }

  // El estado no queda fijo: se vuelve a consultar al abrir y cada 15 s.
  var ESTADOS = ['ACTIVO', 'UTILIZADO', 'VENCIDO', 'CANCELADO'];
  function fecha(iso) { return new Date(iso).toLocaleString('es-MX', { dateStyle: 'short', timeStyle: 'short' }); }
  function refrescar() {
    fetch('/api/pase/' + encodeURIComponent(token), { cache: 'no-store' }).then(function (r) {
      return r.ok ? r.json() : null;
    }).then(function (d) {
      if (!d) return;
      ESTADOS.forEach(function (e) { pase.classList.remove('estado-' + e); });
      pase.classList.add('estado-' + d.estado);
      document.getElementById('pase-estado').textContent = d.estado;
      document.getElementById('pase-nota').textContent =
        d.estado === 'ACTIVO' ? 'Vigente hasta ' + fecha(d.vence_en) :
        d.estado === 'UTILIZADO' ? 'Utilizado el ' + fecha(d.utilizado_en) :
        d.estado === 'VENCIDO' ? 'Venció el ' + fecha(d.vence_en) : 'Pase cancelado';
    }).catch(function () {});
  }
  setInterval(function () { if (!document.hidden) refrescar(); }, 15000);

  // Guarda el pase en el dispositivo para poder mostrarlo sin internet.
  var enlace = document.getElementById('abrir-pase');
  if (enlace && 'caches' in window) { fetch(enlace.href).catch(function () {}); }
})();
