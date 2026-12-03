// Registro del service worker y botón "Instalar app".
(function () {
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {});
    });
  }
  var pendiente = null;
  var boton = document.getElementById('btn-instalar');
  window.addEventListener('beforeinstallprompt', function (e) {
    e.preventDefault(); pendiente = e;
    if (boton) boton.hidden = false;
  });
  if (boton) {
    boton.addEventListener('click', function () {
      if (!pendiente) return;
      pendiente.prompt();
      pendiente.userChoice.then(function () { pendiente = null; boton.hidden = true; });
    });
  }
  window.addEventListener('appinstalled', function () { if (boton) boton.hidden = true; });
})();
