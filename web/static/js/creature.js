/* The creature's eye follows the pointer. It keeps still for anyone whose
   device asks for less motion. */
(function() {
    const pupil = document.querySelector('.creature .pupil');
    if (!pupil) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)');

    window.addEventListener('pointermove', function(e) {
        if (still.matches) {
            pupil.removeAttribute('transform');
            return;
        }
        // Measured on the whole drawing, which does not move with the pupil.
        // The eye is centred at 50%, 17% of it.
        const box = pupil.ownerSVGElement.getBoundingClientRect();
        const dx = e.clientX - (box.left + box.width * 0.5);
        const dy = e.clientY - (box.top + box.height * 0.17);
        const far = Math.hypot(dx, dy) || 1;
        const reach = Math.min(9, far / 12) / far;
        pupil.setAttribute('transform', `translate(${dx * reach} ${dy * reach})`);
    }, { passive: true });
})();
