/* The creature's eye follows the pointer, and looks at whichever field you
   move to with the keyboard or a tap. It keeps still for anyone whose
   device asks for less motion. */
(function() {
    const pupil = document.querySelector('.creature .pupil');
    if (!pupil) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)');

    function look(x, y) {
        if (still.matches) {
            pupil.removeAttribute('transform');
            return;
        }
        // Measured on the whole drawing, which does not move with the pupil.
        // The eye is centred at 50%, 17% of it.
        const box = pupil.ownerSVGElement.getBoundingClientRect();
        const dx = x - (box.left + box.width * 0.5);
        const dy = y - (box.top + box.height * 0.17);
        const far = Math.hypot(dx, dy) || 1;
        const reach = Math.min(9, far / 12) / far;
        pupil.setAttribute('transform', `translate(${dx * reach} ${dy * reach})`);
    }

    window.addEventListener('pointermove', e => look(e.clientX, e.clientY), { passive: true });
    document.addEventListener('focusin', function(e) {
        if (!e.target.matches('input:not([type=radio], [type=checkbox]), textarea')) return;
        const field = e.target.getBoundingClientRect();
        look(field.left + field.width / 2, field.top + field.height / 2);
    });
})();
