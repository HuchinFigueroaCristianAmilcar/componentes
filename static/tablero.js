// Tablero: pide las estadísticas a la API y las dibuja. Se actualiza solo cada 10 segundos.
(function () {
  if (!document.getElementById('tablero')) return;
  var $ = function (id) { return document.getElementById(id); };
  var msg = $('tablero-msg');

  function barras(d) {
    var items = [
      ['Activas', d.activas, 'b-activo'], ['Utilizadas', d.utilizadas, 'b-usado'],
      ['Vencidas', d.vencidas, 'b-venc'], ['Canceladas', d.canceladas, 'b-canc']
    ];
    var max = Math.max.apply(null, items.map(function (i) { return i[1]; }).concat([1]));
    var cont = $('grafica');
    cont.textContent = '';
    items.forEach(function (i) {
      var fila = document.createElement('div'); fila.className = 'barra-fila';
      var et = document.createElement('span'); et.className = 'barra-et'; et.textContent = i[0];
      var pista = document.createElement('span'); pista.className = 'barra-pista';
      var b = document.createElement('span'); b.className = 'barra ' + i[2];
      b.style.width = (i[1] / max * 100) + '%';
      pista.appendChild(b);
      var n = document.createElement('span'); n.className = 'barra-n'; n.textContent = i[1];
      fila.appendChild(et); fila.appendChild(pista); fila.appendChild(n);
      cont.appendChild(fila);
    });
  }

  function tabla(lista) {
    var cuerpo = $('ultimas');
    cuerpo.textContent = '';
    if (!lista.length) {
      var tr = document.createElement('tr'), td = document.createElement('td');
      td.colSpan = 4; td.className = 'text-secondary'; td.textContent = 'Todavía no hay validaciones.';
      tr.appendChild(td); cuerpo.appendChild(tr); return;
    }
    lista.forEach(function (v) {
      var tr = document.createElement('tr');
      [v.hora, v.folio, null, v.por].forEach(function (t, i) {
        var td = document.createElement('td');
        if (i === 2) {
          var s = document.createElement('span');
          s.className = 'status ' + (v.resultado === 'ACEPTADO' ? 'status-on' : 'status-off');
          s.textContent = v.resultado === 'ACEPTADO' ? 'ACEPTADO' : v.motivo;
          td.appendChild(s);
        } else { td.textContent = t; }
        tr.appendChild(td);
      });
      cuerpo.appendChild(tr);
    });
  }

  function cargar() {
    fetch('/api/estadisticas', { cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error(r.status);
      return r.json();
    }).then(function (d) {
      $('k-total').textContent = d.total;
      $('k-activas').textContent = d.activas;
      $('k-utilizadas').textContent = d.utilizadas;
      $('k-vencidas-canc').textContent = d.vencidas + d.canceladas;
      $('k-detalle').textContent = d.vencidas + ' vencidas · ' + d.canceladas + ' canceladas';
      $('mas-solicitado').textContent = d.mas_solicitado
        ? d.mas_solicitado.nombre + ' (' + d.mas_solicitado.cantidad + ')' : 'Sin pedidos todavía';
      $('actualizado').textContent = d.actualizado;
      barras(d); tabla(d.ultimas_validaciones);
      msg.textContent = 'Se actualiza solo cada 10 segundos.';
    }).catch(function () {
      msg.textContent = 'No se pudieron cargar los datos. Se reintentará en unos segundos.';
    });
  }

  $('btn-actualizar').addEventListener('click', cargar);
  cargar();
  setInterval(function () { if (!document.hidden) cargar(); }, 10000);
})();
