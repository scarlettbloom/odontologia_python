// Rellena el modal de edición a partir de data-field-* del botón (nombre del campo = resto en camelCase).
document.addEventListener('click', function (e) {
  const btn = e.target.closest('[data-edit]');
  if (!btn) return;
  const modal = document.querySelector(btn.dataset.target);
  const form = modal.querySelector('form');
  form.action = btn.dataset.action;
  Object.entries(btn.dataset).forEach(function ([k, v]) {
    if (!k.startsWith('field') || k.length < 6) return;
    const nombre = k.charAt(5).toLowerCase() + k.slice(6);
    const campo = form.elements[nombre];
    if (campo) campo.value = v;
  });
  const img = form.querySelector('[data-imagen-actual]');
  if (img) img.textContent = btn.dataset.imagen ? 'Imagen actual cargada' : 'Sin imagen';
  bootstrap.Modal.getOrCreateInstance(modal).show();
});
document.addEventListener('DOMContentLoaded', function () {
  const auto = document.querySelector('[data-auto-open]');
  if (auto) bootstrap.Modal.getOrCreateInstance(auto).show();
});
// Restringe a letras y espacios los campos marcados con data-solo-letras (quita números y símbolos).
document.addEventListener('input', function (e) {
  const campo = e.target.closest('[data-solo-letras]');
  if (!campo) return;
  const limpio = campo.value.replace(/[^A-Za-zÁÉÍÓÚÜÑáéíóúüñ ]/g, '');
  if (limpio !== campo.value) campo.value = limpio;
});
