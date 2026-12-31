#!/usr/bin/env python3
"""
The six colours: every one complete, readable by day and night, and savable.

    ./venv/bin/python test_colours.py
"""

import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402,F401 - before any project import

from core.database import Database  # noqa: E402
from web.blueprints.settings import COLOURS  # noqa: E402

CSS = (Path(__file__).parent / 'web/static/css/themes.css').read_text()

# Ink, what it is written on, and the least contrast (WCAG: 4.5 for text)
PAIRS = [('ink', 'page', 7), ('ink', 'surface', 7), ('ink', 'raised', 7), ('ink', 'chosen', 4.5),
         ('muted', 'page', 4.5), ('muted', 'surface', 4.5), ('muted', 'raised', 4.5),
         ('link', 'page', 4.5), ('link', 'surface', 4.5), ('link', 'raised', 4.5),
         ('band-ink', 'band', 7), ('band-ink', 'band-raised', 4.5), ('band-ink', 'band-hover', 4.5),
         ('band-muted', 'band', 4.5), ('band-muted', 'band-raised', 4.5),
         ('band-ink', 'solid', 4.5), ('band-ink', 'solid-hover', 4.5),
         ('chart', 'surface', 3), ('chart-alt', 'surface', 3)]


def values(colour):
    """The custom properties a colour sets, over the default ones."""
    found = {}
    for name in ('sage', colour):
        block = re.search(r'\[data-colour="%s"\] \{(.*?)\}' % name, CSS, re.S).group(1)
        found.update(re.findall(r'--([\w-]+): (#[0-9A-F]{6});', block))
    return found


def contrast(one, other):
    def light(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b
    low, high = sorted((light(one), light(other)))
    return (high + 0.05) / (low + 0.05)


def test_every_pair_can_be_read():
    for colour in COLOURS:
        found = values(colour)
        for time in 'dn':
            def value(name):
                return found.get(f'{time}-{name}') or found[name]
            for ink, ground, least in PAIRS:
                got = contrast(value(ink), value(ground))
                assert got >= least, f'{colour} ({time}): {ink} on {ground} is {got:.2f}, under {least}'
        assert contrast(found['d-danger'], found['d-surface']) >= 4.5, colour
        assert contrast('#FFFFFF', found['danger-solid']) >= 4.5, colour


def test_each_colour_sets_the_same_things():
    def named(colour):
        block = re.search(r'\[data-colour="%s"\] \{(.*?)\}' % colour, CSS, re.S).group(1)
        return set(re.findall(r'--([\w-]+):', block)) - {'violet', 'd-danger', 'danger-solid', 'd-chart-alt', 'n-chart-alt'}
    assert set(re.findall(r'\[data-colour="(\w+)"\]', CSS)) == set(COLOURS)
    for colour in COLOURS:
        assert named(colour) == named('sage'), colour
        assert values(colour)['d-band'] == COLOURS[colour][1], f'{colour}: the band differs in settings.py'


def test_the_two_night_lists_are_the_same():
    lists = re.findall(r'\{\s*(color-scheme: dark;.*?)\}', CSS, re.S)
    assert len(lists) == 2
    assert lists[0].split() == lists[1].split()


def test_a_colour_is_saved_and_worn():
    with tempfile.TemporaryDirectory() as folder:
        before = os.environ.get('LIBRAM_DB_PATH')
        os.environ['LIBRAM_DB_PATH'] = os.path.join(folder, 'colours.db')
        try:
            from web.app import create_app
            app = create_app()
            db = Database(os.environ['LIBRAM_DB_PATH']).connect()
            db.set_password('secret1')
            c = app.test_client()
            assert b'data-colour="sage"' in c.get('/login').data
            c.post('/login', data={'password': 'secret1'})
            assert c.post('/settings/api/colour', json={'colour': 'rose'}).status_code == 200
            assert b'data-colour="rose"' in c.get('/').data
            assert b'value="rose" data-band="%s" checked' % COLOURS['rose'][1].encode() in c.get('/settings/').data
            assert c.post('/settings/api/colour', json={'colour': 'beige'}).status_code == 400
            assert b'data-colour="rose"' in c.get('/').data
            db.set_setting('colour', 'beige')
            assert b'data-colour="sage"' in c.get('/').data
            db.close()
        finally:
            if before is None:
                del os.environ['LIBRAM_DB_PATH']
            else:
                os.environ['LIBRAM_DB_PATH'] = before


if __name__ == '__main__':
    for name, test in list(globals().items()):
        if name.startswith('test_'):
            test()
            print('PASS:', name)
