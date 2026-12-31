/* Export: show what applies to the choices made */
document.addEventListener('DOMContentLoaded', function() {
    const el = id => document.getElementById(id);
    const form = el('export-form');

    function show() {
        const format = form.querySelector('[name="format"]:checked');
        el('md-style').hidden = format.value !== 'markdown';
        el('submit').textContent = format.dataset.submit;
        const ranged = Boolean(el('date-from-value').value || el('date-to-value').value);
        el('include-shelf').disabled = ranged;
        el('shelf-note').hidden = !ranged;
    }

    for (const [name, placeholder] of [['date-from', 'The beginning'], ['date-to', 'Now']]) {
        initDatePicker(name + '-picker', {
            placeholder: placeholder,
            allowClear: true,
            onSelect: function(date) {
                el(name + '-value').value = date ? formatDateForServer(date) : '';
                show();
            }
        });
    }

    form.addEventListener('change', show);
    form.addEventListener('submit', () => { el('export-news').textContent = 'Handed over. Look in your downloads.'; });
    // A reload can bring back the choices made before it, but not the dates
    show();
});
