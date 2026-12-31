/* Login and setup */

// Desktop mode (LIBRAM_DESKTOP=1) shuts the server down when no page has
// checked in for a while. These pages have no session to poll, so check in
// explicitly while one is open.
setInterval(function() {
    fetch('/api/session-status').catch(function() {});
}, 10000);

document.querySelectorAll('.password').forEach(function(box) {
    const input = box.querySelector('input');
    const button = box.querySelector('button');
    button.addEventListener('click', function() {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        button.setAttribute('aria-pressed', String(show));
        button.querySelector('i').className = show ? 'ph ph-eye-slash' : 'ph ph-eye';
        document.querySelector('.watcher').classList.toggle('look',
            Boolean(document.querySelector('.password input[type="text"]')));
    });
});
