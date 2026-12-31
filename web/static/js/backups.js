/* Backup: make one, set the habits, go back to one. */
(function() {
    const el = id => document.getElementById(id);
    const news = el('news');
    const creature = document.querySelector('.creature');

    async function post(url, body) {
        const result = await (await fetch(url, { method: 'POST', body })).json();
        if (result.status !== 'ok') throw new Error(result.message || 'Unknown error');
        return result;
    }

    // --- Back up now --------------------------------------------------------
    el('back-up').addEventListener('click', async function() {
        this.disabled = true;
        creature.classList.add('searching');
        news.textContent = 'Putting it all in the safe…';
        try {
            const made = await post('/backups/create');
            if (made.no_changes) {
                news.textContent = 'Nothing has changed since the last one.';
            } else {
                news.textContent = `Safe and sound (${made.size}).`;
                setTimeout(() => location.reload(), 1500);
                return; // the button stays off until the page is back
            }
        } catch (err) {
            news.textContent = 'The backup was not made: ' + err.message;
        } finally {
            creature.classList.remove('searching');
        }
        this.disabled = false;
    });

    // --- Habits, saved as they change ---------------------------------------
    el('habits').addEventListener('change', async function(e) {
        try {
            await post('/backups/settings', new FormData(this));
            news.textContent = 'Saved.';
            // Another folder: show its path
            if (e.target.id === 'location') location.reload();
        } catch (err) {
            news.textContent = 'That was not saved: ' + err.message;
        }
    });
    el('habits').addEventListener('submit', e => e.preventDefault());

    // --- Restore ------------------------------------------------------------
    const ask = el('restore-dialog');
    const busy = el('busy');
    let chosen = null;

    document.querySelectorAll('[data-restore]').forEach(function(button) {
        button.addEventListener('click', function() {
            chosen = button.dataset.restore;
            el('restore-day').textContent = button.dataset.day;
            ask.showModal();
        });
    });
    el('restore-cancel').addEventListener('click', () => ask.close());
    ask.addEventListener('click', e => { if (e.target === ask) ask.close(); });
    busy.addEventListener('cancel', e => e.preventDefault()); // Escape does not stop it

    el('restore').addEventListener('click', async function() {
        ask.close();
        busy.showModal();
        try {
            const result = await post('/backups/restore/' + encodeURIComponent(chosen));
            el('busy-news').textContent = `Done. This is ${result.restored_from}.`;
            setTimeout(() => location.reload(), 1500);
        } catch (err) {
            busy.close();
            news.textContent = 'The restore did not work: ' + err.message;
            window.scrollTo(0, 0);
        }
    });
})();
