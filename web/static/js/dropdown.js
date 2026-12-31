/* Dropdowns in Libram's own look, in place of the browser's. Each <select>
   in .parts stays in the page, hidden: it holds the value, goes with the
   form and fires `change`, so other code needs to know nothing of this.
   An option's data-class is put on it here too (each font shows itself). */
document.querySelectorAll('.parts select').forEach(function(select, n) {
    const options = Array.from(select.options);
    const box = document.createElement('div');
    const button = document.createElement('button');
    const list = document.createElement('ul');
    let at = 0; // the option the keyboard is on
    let typed = '', typedAt = 0;

    box.className = 'dropdown';
    button.type = 'button';
    button.id = `dropdown-${n}`;
    list.id = `dropdown-${n}-list`;
    list.hidden = true;
    list.setAttribute('role', 'listbox');
    button.setAttribute('role', 'combobox');
    button.setAttribute('aria-haspopup', 'listbox');
    button.setAttribute('aria-controls', list.id);
    button.setAttribute('aria-expanded', 'false');

    const label = select.labels[0];
    if (label) {
        label.id = label.id || `dropdown-${n}-label`;
        label.htmlFor = button.id;
        button.setAttribute('aria-labelledby', label.id);
        list.setAttribute('aria-labelledby', label.id);
    }

    const items = options.map(function(option, i) {
        const item = document.createElement('li');
        item.id = `${list.id}-${i}`;
        item.setAttribute('role', 'option');
        item.textContent = option.textContent.trim();
        if (option.dataset.class) item.className = option.dataset.class;
        item.addEventListener('click', () => choose(i));
        item.addEventListener('pointermove', () => { if (at !== i) goTo(i, false); });
        list.append(item);
        return item;
    });

    function show() {
        button.textContent = items[select.selectedIndex].textContent;
        button.className = options[select.selectedIndex].dataset.class || '';
        items.forEach((item, i) => item.setAttribute('aria-selected', String(i === select.selectedIndex)));
    }

    function goTo(i, scroll = true) {
        items[at].classList.remove('at');
        at = Math.max(0, Math.min(items.length - 1, i));
        items[at].classList.add('at');
        button.setAttribute('aria-activedescendant', items[at].id);
        if (scroll) items[at].scrollIntoView({ block: 'nearest' });
    }

    function open() {
        list.hidden = false;
        // Upwards when there is no room below and more above
        const place = button.getBoundingClientRect();
        const below = window.innerHeight - place.bottom;
        box.classList.toggle('up', below < list.offsetHeight + 12 && place.top > below);
        button.setAttribute('aria-expanded', 'true');
        goTo(select.selectedIndex);
    }

    function close() {
        list.hidden = true;
        typed = '';
        button.setAttribute('aria-expanded', 'false');
        button.removeAttribute('aria-activedescendant');
    }

    function choose(i) {
        close();
        button.focus();
        if (i === select.selectedIndex) return;
        select.selectedIndex = i;
        show();
        select.dispatchEvent(new Event('change', { bubbles: true }));
    }

    // Safari does not focus a button that is clicked, and takes the focus off
    // one that has it; so the focus is kept, and given, by hand
    box.addEventListener('mousedown', e => e.preventDefault());
    button.addEventListener('click', function() {
        button.focus();
        if (list.hidden) open(); else close();
    });
    button.addEventListener('blur', close);
    document.addEventListener('pointerdown', e => { if (!list.hidden && !box.contains(e.target)) close(); });
    button.addEventListener('keydown', function(e) {
        if (e.metaKey || e.ctrlKey) return;
        const shut = list.hidden;
        const steps = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1 };
        if (e.key in steps) {
            if (shut) open(); else goTo(steps[e.key]);
        } else if (e.key === 'Enter' || (e.key === ' ' && !(typed && Date.now() - typedAt < 700))) {
            if (shut) open(); else choose(at);
        } else if (e.key === 'Escape' && !shut) {
            close();
        } else if (e.key.length === 1) {
            // Typing a name goes to it
            typed = (Date.now() - typedAt < 700 ? typed : '') + e.key.toLowerCase();
            typedAt = Date.now();
            if (shut) open();
            const found = items.findIndex(item => item.textContent.toLowerCase().startsWith(typed));
            if (found >= 0) goTo(found);
        } else {
            return;
        }
        e.preventDefault();
    });

    select.hidden = true;
    select.after(box);
    box.append(button, list);
    show();
});
