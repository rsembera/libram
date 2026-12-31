/* Adding or editing a book type: the book in the creature's grip wears the
   label as it is made. */
(function() {
    const el = id => document.getElementById(id);
    const label = el('label');
    el('name').addEventListener('input', function() { label.firstElementChild.textContent = this.value; });
    document.querySelector('.palette').addEventListener('change', e => label.style.setProperty('--kind', e.target.value));

    const dialog = el('delete-dialog');
    if (!dialog) return;
    el('delete-open').addEventListener('click', () => dialog.showModal());
    el('delete-cancel').addEventListener('click', () => dialog.close());
    dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
    el('delete').addEventListener('click', async function() {
        try {
            const result = await (await fetch(this.dataset.url, { method: 'POST' })).json();
            if (result.success) window.location.href = this.dataset.after;
            else el('delete-news').textContent = result.error || 'That didn\u2019t work.';
        } catch (err) {
            el('delete-news').textContent = 'That didn\u2019t work. Is Libram still running?';
        }
    });
})();
