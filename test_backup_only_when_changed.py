#!/usr/bin/env python3
"""
Logging out makes a backup when something has changed, and only then.

On December 31, 2026 it made one after a colour was tried and put back: the
check was of the database file's bytes, and the setting's modified_at had moved.

    ./venv/bin/python test_backup_only_when_changed.py
"""

import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402,F401 - before any project import

from core import backup  # noqa: E402
from core.database import Database  # noqa: E402

FOLDERS = ('DATA_DIR', 'BACKUPS_DIR', 'COVERS_DIR', 'USER_BG_DIR')


def test_a_backup_follows_a_change_and_nothing_else():
    folder = Path(tempfile.mkdtemp(prefix='libram-changed-'))
    saved = {name: getattr(backup, name) for name in FOLDERS}
    saved['MANIFEST_FILE'] = backup.MANIFEST_FILE
    before = os.environ.get('LIBRAM_DB_PATH')
    try:
        for name in FOLDERS:
            setattr(backup, name, folder / name.lower())
            (folder / name.lower()).mkdir()
        backup.MANIFEST_FILE = backup.BACKUPS_DIR / 'manifest.json'
        os.environ['LIBRAM_DB_PATH'] = str(backup.DATA_DIR / 'libram.db')

        from web.app import create_app
        app = create_app()
        db = Database(os.environ['LIBRAM_DB_PATH']).connect()
        db.set_password('secret1')
        db.set_setting('backup_frequency', 'startup')
        book = db.add_book('Seven Quiet Machines', 'Someone', pages=100, date_begun=date(2026, 3, 1))
        c = app.test_client()

        def made_by(*steps):
            """How many backups a visit makes, logging out included."""
            had = len(backup.load_manifest()['backups'])
            c.post('/login', data={'password': 'secret1'})
            for step in steps:
                step()
            c.get('/logout')
            return len(backup.load_manifest()['backups']) - had

        def setting(what, **value):
            return lambda: c.post(f'/settings/api/{what}', json=value)

        def age_the_timestamps():
            """As if every setting and book had been saved again, a while ago."""
            db.conn.execute('UPDATE settings SET modified_at = modified_at - 1000')
            db.conn.execute('UPDATE books SET modified_at = modified_at - 1000')
            db.conn.commit()

        assert made_by() == 1, 'the first'
        assert made_by() == 0, 'a visit that changed nothing'
        assert made_by(lambda: [c.get(p) for p in ('/', '/stats', f'/book/{book}', f'/book/{book}/edit', '/settings/', '/backups/')]) == 0, 'looking round'
        assert made_by(setting('colour', colour='rose')) == 1, 'a new colour'
        assert made_by(setting('colour', colour='rose')) == 0, 'the colour already in use'
        assert made_by(setting('colour', colour='sky'), age_the_timestamps, setting('colour', colour='rose')) == 0, 'tried, and put back'
        assert made_by(lambda: db.update_book(book, notes='A note')) == 1, 'a note'
        assert made_by(lambda: db.start_book(db.add_book('On the shelf', ''))) == 1, 'a new book'
        assert made_by(lambda: db.pause_book(book)) == 1, 'a pause'

        # Backup Now, then logging out: one backup, not two
        assert made_by(setting('font', style='lora'), lambda: c.post('/backups/create')) == 1

        # The first logout after an update, with the old kind of hash on file
        state = backup.DATA_DIR / '.backup_state.json'
        assert made_by() == 0
        db.checkpoint()
        state.write_text(json.dumps({'last_backup_hash': backup.get_file_hash(os.environ['LIBRAM_DB_PATH']),
                                     'last_backup_check': '2026-12-30T10:00:00'}))
        assert made_by() == 0, 'after the update'

        # Something saved while a backup is being made still counts next time
        real = backup.create_backup

        def slow(*args):
            result = real(*args)
            other = sqlite3.connect(os.environ['LIBRAM_DB_PATH'])
            other.execute("UPDATE books SET notes = 'Later' WHERE id = ?", (book,))
            other.commit()
            other.close()
            return result
        backup.create_backup = slow
        try:
            assert made_by(setting('font', style='lexend')) == 1
        finally:
            backup.create_backup = real
        assert made_by() == 1, 'what was saved meanwhile'
        assert made_by() == 0
        db.close()
    finally:
        for name, value in saved.items():
            setattr(backup, name, value)
        if before is None:
            os.environ.pop('LIBRAM_DB_PATH', None)
        else:
            os.environ['LIBRAM_DB_PATH'] = before
        shutil.rmtree(folder)


if __name__ == '__main__':
    test_a_backup_follows_a_change_and_nothing_else()
    print('PASS')
