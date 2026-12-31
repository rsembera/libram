/* Home: the phone's two tabs, the rest of a long shelf, and search. */
(function() {
    const home = document.getElementById('home');

    // --- Timeline / Shelf (phone only; both show on wider screens) ---
    // Which one was open is remembered while this tab is, so starting a book
    // from the shelf comes back to the shelf.
    function showTab(name) {
        home.dataset.tab = name;
        home.querySelectorAll('.tabs button').forEach(function(button) {
            button.setAttribute('aria-pressed', String(button.dataset.tab === name));
        });
        try { sessionStorage.setItem('libram-tab', name); } catch (e) { /* private mode */ }
    }
    let tab = 'timeline';
    try { tab = sessionStorage.getItem('libram-tab') || tab; } catch (e) { /* private mode */ }
    showTab(tab === 'shelf' ? 'shelf' : 'timeline');
    home.classList.add('tabbed');
    home.querySelector('.tabs').addEventListener('click', function(e) {
        const button = e.target.closest('button');
        if (button) showTab(button.dataset.tab);
    });

    // --- Show all ---
    const showAll = document.getElementById('show-all');
    if (showAll) showAll.addEventListener('click', function() {
        home.classList.add('showall');
        showAll.remove();
    });

    // --- Search ---
    const field = document.querySelector('.search input');
    const nothing = document.getElementById('nothing');
    const years = Array.from(home.querySelectorAll('.year'));
    let wasOpen = null;   // which years were open before the search began

    function search() {
        const words = field.value.toLowerCase().split(/\s+/).filter(Boolean);
        const on = words.length > 0;
        if (on && !wasOpen) wasOpen = years.map(function(y) { return y.open; });

        let found = 0;
        const sift = function(items) {
            let here = 0;
            items.forEach(function(item) {
                const match = words.every(function(w) { return item.dataset.find.includes(w); });
                item.classList.toggle('gone', !match);
                if (match) here++;
            });
            found += here;
            return here;
        };
        home.classList.toggle('searching', on);
        home.classList.toggle('showall', on || !document.getElementById('show-all'));
        const onShelf = sift(home.querySelectorAll('.shelved'));
        home.querySelector('.shelf').classList.toggle('gone', on && !onShelf);
        years.forEach(function(year, i) {
            const here = sift(year.querySelectorAll('.row'));
            year.classList.toggle('gone', on && !here);
            year.open = on ? here > 0 : (wasOpen ? wasOpen[i] : year.open);
        });
        if (!on) wasOpen = null;
        nothing.classList.toggle('on', on && !found);
    }

    field.form.addEventListener('submit', function(e) { e.preventDefault(); });
    field.addEventListener('input', search);
    field.addEventListener('keydown', function(e) {
        if (e.key === 'Escape') { field.value = ''; search(); }
    });
    if (field.value.trim()) search();
})();
