document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('[data-cita-selector]').forEach(function (selector) {
    const fechaHora = selector.querySelector('[data-cita-fecha-hora]');
    const fecha = selector.querySelector('[data-cita-fecha]');
    const hora = selector.querySelector('[data-cita-hora]');
    const avisoCerrado = selector.querySelector('[data-cita-cerrado]');
    const form = selector.closest('form');
    let horaInicial = '';

    if (fechaHora.value) {
      const partes = fechaHora.value.split('T');
      fecha.value = partes[0];
      horaInicial = partes[1].slice(0, 5);
    }

    function actualizarOpcionesHora(horaPreferida) {
      const partesFecha = fecha.value.split('-').map(Number);
      const diaSemana = fecha.value
        ? new Date(partesFecha[0], partesFecha[1] - 1, partesFecha[2]).getDay()
        : null;
      const esDomingo = diaSemana === 0;
      const esSabado = diaSemana === 6;
      const horaInicio = esSabado ? 9 * 60 : 8 * 60;
      const ultimaHoraInicio = esSabado ? 14 * 60 : 18 * 60;
      const textoInicial = esDomingo
        ? 'Cerrado los domingos'
        : fecha.value
          ? 'Selecciona la hora'
          : 'Selecciona una fecha primero';
      const opcionInicial = document.createElement('option');

      opcionInicial.value = '';
      opcionInicial.textContent = textoInicial;
      hora.replaceChildren(opcionInicial);
      fecha.setCustomValidity(esDomingo ? 'No se pueden agendar citas los domingos.' : '');
      avisoCerrado.hidden = !esDomingo;
      hora.disabled = !fecha.value || esDomingo;

      if (fecha.value && !esDomingo) {
        for (let minutos = horaInicio; minutos <= ultimaHoraInicio; minutos += 60) {
          const horas = Math.floor(minutos / 60);
          const minutosHora = minutos % 60;
          const hora12 = horas % 12 || 12;
          const periodo = horas < 12 ? 'a. m.' : 'p. m.';
          const opcion = document.createElement('option');

          opcion.value = `${String(horas).padStart(2, '0')}:${String(minutosHora).padStart(2, '0')}`;
          opcion.textContent = `${hora12}:${String(minutosHora).padStart(2, '0')} ${periodo}`;
          hora.appendChild(opcion);
        }
      }

      hora.value = horaPreferida || '';
      sincronizarFechaHora();
    }

    function sincronizarFechaHora() {
      fechaHora.value = fecha.value && hora.value ? `${fecha.value}T${hora.value}` : '';
    }

    actualizarOpcionesHora(horaInicial);
    fecha.addEventListener('change', function () {
      actualizarOpcionesHora(hora.value);
    });
    hora.addEventListener('change', sincronizarFechaHora);
    form.addEventListener('submit', sincronizarFechaHora);
  });
});
