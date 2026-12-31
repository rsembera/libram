/* Settings: every change is saved, and shown, as it is made. */
const page = document.documentElement;
const saved = document.getElementById('saved');

async function save(what, body) {
    try {
        const response = await fetch(`/settings/api/${what}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        const result = await response.json();
        if (result.status !== 'ok') throw new Error(result.message);
        saved.textContent = 'Saved.';
    } catch (error) {
        console.error('Setting not saved:', error);
        saved.textContent = 'That change was not saved. Try again, or reload the page.';
    }
}

function choice(setting, apply) {
    document.querySelector(`[data-setting="${setting}"]`).addEventListener('change', function(e) {
        apply(e.target.value);
    });
}

choice('theme', function(theme) {
    page.dataset.theme = theme;
    save('theme', { theme: theme });
});

choice('colour', function(colour) {
    page.dataset.colour = colour;
    document.querySelector('meta[name="theme-color"]').content = document.querySelector(`[name="colour"][value="${colour}"]`).dataset.band;
    save('colour', { colour: colour });
});

choice('font', function(style) {
    document.body.className = `font-${style}`;
    save('font', { style: style });
});

choice('font-size', function(size) {
    page.className = `font-size-${size}`;
    save('font-size', { size: size });
});

choice('timeout', function(timeout) {
    save('timeout', { timeout: timeout });
});

document.getElementById('show-astrology').addEventListener('change', function(e) {
    save('show-astrology', { show: e.target.checked });
});

document.querySelectorAll('.colours').forEach(function(colours) {
    colours.addEventListener('change', function(e) {
        save('rating-color', {
            rating: Number(colours.dataset.rating),
            color: e.target.value,
            name: e.target.dataset.name
        });
    });
});

/* About */
const about = document.getElementById('about');
document.getElementById('about-open').addEventListener('click', () => about.showModal());
document.getElementById('about-close').addEventListener('click', () => about.close());
about.addEventListener('click', e => { if (e.target === about) about.close(); });
