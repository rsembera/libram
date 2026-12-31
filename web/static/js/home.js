/* Home: the phone's two tabs, the rest of a long shelf, search, and coming
   back to the same place. */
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

    // --- Coming back to the same place ---
    // Pages here are never kept by the browser (no-store), so each return is
    // a new page. On leaving, note what was open and which book was clicked,
    // and where on the screen it was. That is used again by the Back button,
    // and by any link home from a book's page; not by a link from elsewhere.
    const KEY = 'libram-place';
    // A book can have two links, its cover and its title: measure the whole
    const topOf = link => (link.closest('.row, article') || link).getBoundingClientRect().top;
    const path = href => new URL(href, location.href).pathname;
    const part = '.open-books, .set-aside, .shelf, .timeline';
    let clicked = null;

    const visit = (history.state && history.state.visit) || Math.random().toString(36).slice(2);
    history.replaceState({ visit: visit }, '');

    document.addEventListener('click', function(e) {
        const link = e.target.closest('a[href]');
        const within = link && link.closest(part);
        clicked = within && /^\/book\/\d+$/.test(path(link.href))
            ? { path: path(link.href), part: within.className, top: topOf(link) }
            : null;
    });

    window.addEventListener('pagehide', function() {
        const place = {
            visit: visit,
            clicked: clicked,
            scroll: window.scrollY,
            search: field.value,
            years: (wasOpen || years.map(y => y.open)).map((open, i) => open ? years[i].dataset.year : null).filter(Boolean),
            all: !document.getElementById('show-all')
        };
        try { sessionStorage.setItem(KEY, JSON.stringify(place)); } catch (e) { /* private mode */ }
    });

    function placeLeft() {
        let place = null;
        try { place = JSON.parse(sessionStorage.getItem(KEY)); } catch (e) { /* private mode */ }
        if (!place) return null;
        const arrival = performance.getEntriesByType('navigation')[0];
        if (arrival && arrival.type === 'back_forward') return place.visit === visit ? place : null;
        if (arrival && arrival.type === 'reload') return null;
        return document.referrer.startsWith(location.origin) && /^\/book\/\d+/.test(path(document.referrer)) ? place : null;
    }

    const place = placeLeft();
    if (place) {
        years.forEach(y => { y.open = place.years.includes(y.dataset.year); });
        if (place.all && showAll) showAll.click();
        field.value = place.search;
        if (place.search.trim()) field.form.classList.add('open');
    }
    if (field.value.trim()) search();
    if (place) goBackTo(place);

    function goBackTo(place) {
        history.scrollRestoration = 'manual';
        const settle = function() {
            // The same book in the same part of the page (one being read is
            // in two), or, if it has gone, the same distance down
            const link = place.clicked && Array.from(document.querySelectorAll(`a[href="${place.clicked.path}"]`))
                .find(a => a.offsetParent && a.closest(part) && a.closest(part).className === place.clicked.part);
            if (link) window.scrollBy(0, topOf(link) - place.clicked.top);
            else window.scrollTo(0, place.scroll);
        };
        settle();
        // Covers arrive late and push things about: hold on until they have,
        // or until you move
        const watch = new ResizeObserver(settle);
        const moves = ['wheel', 'touchstart', 'pointerdown', 'keydown'];
        const letGo = function() {
            watch.disconnect();
            moves.forEach(name => window.removeEventListener(name, letGo));
            history.scrollRestoration = 'auto';
        };
        watch.observe(home);
        moves.forEach(name => window.addEventListener(name, letGo, { passive: true }));
        setTimeout(letGo, 3000);
    }
})();
