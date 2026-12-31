/* The add and edit form. The creature at the top holds the book being
   described: its title appears on the cover as it is typed, and cover art
   takes the place of the cloth when there is some. */
document.addEventListener('DOMContentLoaded', function() {
    const el = id => document.getElementById(id);
    const form = el('book-form');
    const creature = document.querySelector('.creature');
    const title = el('title');
    const isbn = el('isbn');
    const news = el('cover-news');

    // The ISBN and cover controls sit outside the form's own element, and
    // code that fills a field fires no event: tell form-guard.js to look again
    const changed = () => document.dispatchEvent(new Event('form-guard:refresh'));

    // --- What the creature holds -------------------------------------------
    // Keep in step with longest_word() in web/app.py
    function writeTitle() {
        const words = creature.querySelector('.cover.titled span');
        if (!words) return;
        words.textContent = title.value.trim();
        words.style.setProperty('--long', Math.max(1, ...title.value.split(/\s+/).map(w => w.length)));
    }

    function hold(cover) {
        creature.querySelector('.cover').replaceWith(cover);
        writeTitle();
    }

    function setCover(filename) {
        const cover = document.createElement('span');
        cover.className = 'cover art';
        const img = document.createElement('img');
        img.src = '/covers/' + encodeURIComponent(filename);
        img.alt = '';
        cover.append(img);
        hold(cover);
        el('cover_filename').value = filename;
        el('remove-cover').hidden = false;
        changed();
    }

    title.addEventListener('input', writeTitle);

    el('remove-cover').addEventListener('click', function() {
        // The file itself is deleted on saving, by the server
        el('cover_filename').value = '';
        hold(el('cloth-cover').content.firstElementChild.cloneNode(true));
        this.hidden = true;
        news.textContent = 'Back to plain cloth.';
        el('cover-file').focus();
        changed();
    });

    // --- Look it up ---------------------------------------------------------
    const search = el('isbn-search-btn');

    async function lookUp() {
        if (search.disabled) return;
        if (!isbn.value.trim()) {
            news.textContent = 'It needs the ISBN first.';
            isbn.focus();
            return;
        }
        search.disabled = true;
        creature.classList.add('searching');
        news.textContent = 'Rummaging in Open Library…';
        try {
            const body = new FormData();
            body.append('isbn', isbn.value.trim());
            const data = await (await fetch('/covers/search', { method: 'POST', body })).json();
            if (data.status === 'ok') {
                // Only fields still empty are filled
                const found = data.metadata || {};
                for (const [id, value] of [['title', found.title], ['subtitle', found.subtitle],
                                           ['author', found.authors], ['pages', found.pages]]) {
                    if (value && !el(id).value.trim()) el(id).value = value;
                }
                writeTitle();
                if (data.filename) setCover(data.filename);
                news.textContent = data.filename ? 'Found it.' : 'Found the book, but no cover for it.';
            } else if (data.status === 'not_found') {
                news.textContent = 'Open Library doesn\u2019t know that one. You\u2019ll have to introduce it yourself.';
            } else {
                news.textContent = data.message || 'Something went wrong with the search.';
            }
        } catch (err) {
            news.textContent = 'Couldn\u2019t reach Open Library.';
        } finally {
            search.disabled = false;
            creature.classList.remove('searching');
            changed();
        }
    }

    search.addEventListener('click', lookUp);
    isbn.addEventListener('input', changed);
    isbn.addEventListener('keydown', function(e) {
        // A barcode scanner ends with Enter too
        if (e.key === 'Enter') { e.preventDefault(); lookUp(); }
    });

    // --- Upload -------------------------------------------------------------
    el('cover-file').addEventListener('change', async function() {
        if (!this.files.length) return;
        const body = new FormData();
        body.append('cover', this.files[0]);
        this.value = ''; // so the same file can be picked again
        news.textContent = 'Uploading…';
        try {
            const data = await (await fetch('/covers/upload', { method: 'POST', body })).json();
            if (data.status === 'ok') setCover(data.filename);
            news.textContent = data.status === 'ok' ? 'A fine cover.' : data.message || 'That cover didn\u2019t upload.';
        } catch (err) {
            news.textContent = 'That cover didn\u2019t upload.';
        }
    });

    // --- Dates (a book on the shelf has none to edit) -----------------------
    const place = el('place');
    if (el('progress')) {
        const begun = el('date-begun-value');
        const finished = el('date-finished-value');
        if (!begun.value) begun.value = formatDateForServer(new Date());
        initDatePicker('date-begun-picker', {
            initialDate: parseDateString(begun.value),
            placeholder: 'Pick a day',
            label: 'Begun',
            onSelect: date => { begun.value = formatDateForServer(date); }
        });
        initDatePicker('date-finished-picker', {
            initialDate: finished.value ? parseDateString(finished.value) : null,
            placeholder: place ? 'Pick a day' : 'Still reading',
            allowClear: true,
            label: 'Finished',
            startAt: () => parseDateString(begun.value),
            onSelect: date => { finished.value = date ? formatDateForServer(date) : ''; }
        });

        // Gave up: no rating, but how far did you get?
        const gaveUp = el('did_not_finish');
        const showGaveUp = function() {
            el('pages-completed-group').hidden = !gaveUp.checked;
            form.querySelector('.ratings').disabled = gaveUp.checked;
            // Giving up happens on a day: today, unless one is already set
            const picker = getPicker('date-finished-picker');
            if (gaveUp.checked && picker && !picker.getDate()) picker.setDate(new Date());
        };
        gaveUp.addEventListener('change', showGaveUp);
        if (gaveUp.checked) showGaveUp();

        // A pause opens on the month the book was begun, or the pause was
        const pauses = el('pauses');
        const dress = function(row) {
            const [from, to] = row.querySelectorAll('input');
            const dates = { placeholder: 'Pick a day', short: true, allowClear: true };
            const begunDay = () => parseDateString(begun.value);
            const fromDay = () => parseDateString(from.value) || begunDay();
            datePickerFor(from, { ...dates, label: 'Paused from', min: begunDay, startAt: begunDay });
            datePickerFor(to, { ...dates, label: 'Back on', min: fromDay, startAt: fromDay });
        };
        pauses.querySelectorAll('.pause').forEach(dress);
        el('add-pause').addEventListener('click', function() {
            pauses.append(el('pause-row').content.cloneNode(true));
            dress(pauses.lastElementChild);
            pauses.lastElementChild.querySelector('.picker-display').focus();
        });
        pauses.addEventListener('click', function(e) {
            const remove = e.target.closest('[data-remove-pause]');
            if (remove) remove.closest('.pause').remove();
        });
    }

    // --- Shelf, Reading now or Already read (adding only) -------------------
    if (place) {
        const show = function() {
            const chosen = place.querySelector('input:checked');
            document.querySelectorAll('[data-when]').forEach(function(part) {
                part.hidden = !part.dataset.when.split(' ').includes(chosen.value);
            });
            el('pages').required = chosen.value === 'finished';
            el('submit').textContent = chosen.dataset.submit;
        };
        place.addEventListener('change', show);
        show();
    }

    // --- Notes grow to fit --------------------------------------------------
    const notes = el('notes');
    const fit = function() {
        notes.style.height = 'auto';
        // scrollHeight leaves out the borders
        notes.style.height = (notes.scrollHeight + notes.offsetHeight - notes.clientHeight) + 'px';
    };
    notes.addEventListener('input', fit);
    window.addEventListener('resize', fit);
    fit();

    // --- Delete (editing only) ----------------------------------------------
    const dialog = el('delete-dialog');
    if (dialog) {
        el('delete-open').addEventListener('click', () => dialog.showModal());
        el('delete-cancel').addEventListener('click', () => dialog.close());
        dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
    }
});
