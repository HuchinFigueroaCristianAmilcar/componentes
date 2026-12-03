// Pantalla de validación: lee el QR con la cámara (si el navegador puede) o recibe el folio escrito.
// El servidor decide; esta página solo envía el código y muestra la respuesta.
(function () {
  var raiz = document.getElementById('validador');
  if (!raiz) return;
  var csrf = raiz.dataset.csrf;
  var video = document.getElementById('video');
  var visor = document.getElementById('visor');
  var msgCamara = document.getElementById('camara-msg');
  var btnCamara = document.getElementById('btn-camara');
  var btnParar = document.getElementById('btn-parar');
  var btnOtro = document.getElementById('btn-otro');
  var form = document.getElementById('form-manual');
  var campo = document.getElementById('codigo');
  var panel = document.getElementById('resultado');
  var titulo = document.getElementById('res-titulo');
  var motivo = document.getElementById('res-motivo');
  var datos = document.getElementById('res-datos');

  var flujo = null, detector = null, escaneando = false, ocupado = false, temporizador = null;

  function mostrar(clase, t, m, filas) {
    panel.className = 'panel resultado ' + clase;
    titulo.textContent = t;
    motivo.textContent = m || '';
    datos.textContent = '';
    if (filas && filas.length) {
      filas.forEach(function (f) {
        var dt = document.createElement('dt'); dt.textContent = f[0];
        var dd = document.createElement('dd'); dd.textContent = f[1];
        datos.appendChild(dt); datos.appendChild(dd);
      });
      datos.hidden = false;
    } else {
      datos.hidden = true;
    }
    btnOtro.hidden = clase === 'res-espera';
  }

  function hora(iso) {
    if (!iso) return '—';
    return new Date(iso).toLocaleString('es-MX', { dateStyle: 'short', timeStyle: 'medium' });
  }

  function validar(codigo) {
    if (ocupado) return;
    ocupado = true;
    if (!navigator.onLine) {
      mostrar('res-amarillo', 'SIN CONEXIÓN', 'Conéctate a internet para validar el pase.');
      ocupado = false; return;
    }
    fetch('/api/validar', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
      body: JSON.stringify({ codigo: codigo })
    }).then(function (r) {
      return r.json().then(function (j) { return { estado: r.status, cuerpo: j }; });
    }).then(function (x) {
      var j = x.cuerpo;
      if (x.estado === 200 && j.resultado === 'ACEPTADO') {
        var filas = [['Folio', j.folio], ['Cliente', j.cliente], ['Pedido', j.productos.join(', ')],
                     ['Validado', hora(j.validado_en)]];
        if (j.pago && j.pago !== 'Pagado') filas.push(['Pago', j.pago + ' · cobrar ' + j.total + ' MXN']);
        mostrar('res-verde', 'ACEPTADO', 'Pase válido. Ya quedó marcado como utilizado.', filas);
        if (navigator.vibrate) navigator.vibrate(200);
      } else if (j.resultado === 'RECHAZADO') {
        var f = [];
        if (j.folio) f.push(['Folio', j.folio]);
        if (j.utilizado_en) f.push(['Primer uso', hora(j.utilizado_en)]);
        if (j.vence_en && j.estado === 'VENCIDO') f.push(['Venció', hora(j.vence_en)]);
        mostrar('res-rojo', 'RECHAZADO', j.motivo, f);
        if (navigator.vibrate) navigator.vibrate([120, 80, 120]);
      } else {
        mostrar('res-amarillo', 'REVISAR', j.error || 'No se pudo validar. Intenta de nuevo.');
      }
    }).catch(function () {
      mostrar('res-amarillo', 'PROBLEMA DE CONEXIÓN', 'No se pudo contactar al servidor. Intenta de nuevo.');
    }).then(function () { ocupado = false; });
  }

  function ciclo() {
    if (!escaneando || !detector) return;
    if (!ocupado && video.readyState >= 2) {
      detector.detect(video).then(function (codigos) {
        if (codigos.length && escaneando && !ocupado) {
          escaneando = false;           // se pausa hasta pulsar "Escanear otro pase"
          validar(codigos[0].rawValue);
        }
      }).catch(function () {});
    }
    temporizador = setTimeout(ciclo, 300);
  }

  function detener() {
    escaneando = false;
    clearTimeout(temporizador);
    if (flujo) flujo.getTracks().forEach(function (t) { t.stop(); });
    flujo = null; visor.hidden = true; btnParar.hidden = true; btnCamara.hidden = false;
  }

  btnCamara.addEventListener('click', function () {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      mostrar('res-amarillo', 'CÁMARA NO DISPONIBLE', 'Este navegador o esta conexión no permite usar la cámara. Escribe el folio.');
      return;
    }
    if (!('BarcodeDetector' in window)) {
      mostrar('res-amarillo', 'LECTOR NO COMPATIBLE', 'Este navegador no lee códigos QR automáticamente. Usa Chrome en Android o escribe el folio.');
      return;
    }
    detector = new BarcodeDetector({ formats: ['qr_code'] });
    navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } }).then(function (s) {
      flujo = s; video.srcObject = s; return video.play();
    }).then(function () {
      visor.hidden = false; btnCamara.hidden = true; btnParar.hidden = false;
      msgCamara.textContent = 'Apunta la cámara al QR del cliente.';
      escaneando = true; ciclo();
    }).catch(function () {
      mostrar('res-amarillo', 'PERMISO DE CÁMARA DENEGADO',
        'Activa el permiso de cámara en el navegador o escribe el folio manualmente.');
      detener();
    });
  });
  btnParar.addEventListener('click', detener);

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    var v = campo.value.trim();
    if (v) validar(v);
  });

  btnOtro.addEventListener('click', function () {
    campo.value = '';
    mostrar('res-espera', 'Esperando un pase', 'Escanea un QR o escribe un folio para validarlo.');
    if (flujo) { escaneando = true; ciclo(); } else { campo.focus(); }
  });
})();
