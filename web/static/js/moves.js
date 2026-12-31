/* Finish and Back to shelf: the two moves that ask something first.
   A button names its dialog (data-dialog) and carries what the dialog needs
   to know about the book; the dialogs themselves are in _moves.html. */
document.addEventListener('click', function(e) {
    const opener = e.target.closest('[data-dialog]');
    if (opener) {
        openMove(document.getElementById(opener.dataset.dialog), opener.dataset);
        return;
    }
    const dialog = e.target.closest('dialog');
    // The dialog itself is only hit directly on its backdrop or padding
    if (dialog && (e.target.closest('[data-close]') || outside(dialog, e))) dialog.close();
});

function outside(dialog, e) {
    if (e.target !== dialog) return false;
    const box = dialog.getBoundingClientRect();
    return e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom;
}

const finishedOn = document.querySelector('#finish-dialog [name="on"]');
const finishedPicker = datePickerFor(finishedOn, {
    label: 'Finished on',
    min: () => parseDateString(finishedOn.dataset.earliest)
});

function openMove(dialog, book) {
    const form = dialog.querySelector('form');
    form.reset();
    form.action = book.action;
    form.elements.from.value = book.from;
    dialog.querySelector('[data-title]').textContent = book.title;

    if (form.elements.on) {
        // Today, or the earliest it can be (days compare as text)
        finishedOn.dataset.earliest = book.earliest;
        finishedPicker.close();
        finishedPicker.setDate(parseDateString(book.earliest > finishedOn.dataset.today ? book.earliest : finishedOn.dataset.today));
        const needsPages = dialog.querySelector('[data-needs-pages]');
        needsPages.hidden = Boolean(book.pages);
        form.elements.pages.required = !book.pages;
        form.elements.pages.disabled = Boolean(book.pages);
        gaveUp(form);
    }
    dialog.showModal();
}

/* Giving up: no rating, but how far did you get? */
function gaveUp(form) {
    const on = form.elements.did_not_finish.checked;
    form.querySelector('[data-gave-up]').hidden = !on;
    form.querySelector('.ratings').disabled = on;
    form.querySelector('[type="submit"]').textContent = on ? 'Give up' : 'Finish';
}

document.addEventListener('change', function(e) {
    if (e.target.name === 'did_not_finish' && e.target.closest('dialog')) gaveUp(e.target.form);
});

/* The book page: tap the cover to see it large */
const coverOpen = document.getElementById('cover-open');
if (coverOpen) {
    const large = document.getElementById('cover-large');
    coverOpen.addEventListener('click', function() { large.showModal(); });
    large.addEventListener('click', function() { large.close(); });
}
