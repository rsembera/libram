#!/usr/bin/env python3
"""
The rules every backup system must obey (../edgecase/docs/Backup_Rules.md),
the ones Libram did not meet until December 31, 2026. The rule's number is in
each test's name.

    ./venv/bin/python test_backup_rules.py
"""

import json
import os
import sqlite3
import sys
import threading
import time
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402,F401 - before any project import

from core import backup  # noqa: E402
from test_backup_restore import newest_point, point_for, read_db, sandbox, write_db  # noqa: E402


class Crash(BaseException):
    """The power going: nothing in Libram catches it."""


def refused(call, *args):
    try:
        call(*args)
    except ValueError as e:
        return str(e)
    raise AssertionError('it was not refused')


def everything():
    """All that a restore replaces, as it stands."""
    key = backup.DATA_DIR / '.secret_key'
    return (read_db(), key.read_text() if key.exists() else None,
            {str(p.relative_to(folder)): p.read_text()
             for folder in (backup.COVERS_DIR, backup.USER_BG_DIR)
             for p in sorted(folder.rglob('*')) if p.is_file()})


def set_the_scene():
    """A backup, and then a present that differs in every way. Returns the
    point, what it holds, and what is here now."""
    (backup.COVERS_DIR / 'same.jpg').write_text('then')
    (backup.COVERS_DIR / 'thumbs' / 'same.webp').write_text('small then')
    (backup.COVERS_DIR / 'gone.jpg').write_text('only then')
    backup.USER_BG_DIR.mkdir(parents=True)
    (backup.USER_BG_DIR / 'paper.png').write_text('paper then')
    (backup.DATA_DIR / '.secret_key').write_text('key then')
    write_db('then')
    then = everything()
    point = point_for(backup.create_backup())
    (backup.COVERS_DIR / 'same.jpg').write_text('now')
    (backup.COVERS_DIR / 'thumbs' / 'same.webp').write_text('small now')
    (backup.COVERS_DIR / 'gone.jpg').unlink()
    (backup.COVERS_DIR / 'new.jpg').write_text('only now')
    (backup.USER_BG_DIR / 'paper.png').write_text('paper now')
    (backup.DATA_DIR / '.secret_key').write_text('key now')
    write_db('now')
    return point, then, everything()


# --- 1: a list of deletions that reaches outside is refused whole ------------

def test_01_an_altered_list_of_deletions_is_refused():
    for bad in ('../../victim.txt', '/etc/hosts', '', 7, 'covers/../../../victim.txt'):
        with sandbox() as root:
            victim = root / 'victim.txt'
            victim.write_text('precious')
            write_db('v1')
            backup.create_backup()
            write_db('v2')
            incr = backup.create_backup()
            with zipfile.ZipFile(backup.BACKUPS_DIR / incr['filename'], 'a') as zf:
                zf.writestr(backup.METADATA_NAME, json.dumps({'deleted_files': [bad]}))
            assert 'altered' in refused(backup.restore_immediate, newest_point()['id'])
            assert victim.read_text() == 'precious' and read_db() == 'v2'
            assert not [p for p in backup.get_restore_points() if p['is_safety']]


# --- 7: what comes after a backup cannot fail it -----------------------------

def test_07_a_cleanup_that_fails_leaves_the_backup_standing():
    from core.database import Database
    with sandbox():
        db = Database(str(backup.DATA_DIR / 'libram.db')).connect()
        db.set_setting('backup_frequency', 'startup')
        real = backup.cleanup_old_backups

        def broken(*args):
            raise OSError('disk on fire')
        backup.cleanup_old_backups = broken
        try:
            assert backup.check_and_run_auto_backup(db)
        finally:
            backup.cleanup_old_backups = real
        error = backup.get_backup_error()
        assert 'was made' in error['message'] and 'disk on fire' in error['message'] and error['when']
        assert backup.check_and_run_auto_backup(db) is None, 'and it is not made again'
        db.close()


# --- 8: old backups go only when a newer set works ---------------------------

def _age(days, chain_id):
    manifest = backup.load_manifest()
    for entry in manifest['backups']:
        if entry['chain_id'] == chain_id:
            entry['created_at'] = (datetime.now() - timedelta(days=days)).isoformat()
    backup.save_manifest(manifest)


def test_08_old_backups_stay_until_a_newer_set_reads_through():
    for damage in ('missing', 'torn', 'bad database', None):
        with sandbox():
            write_db('old')
            old = backup.create_backup()
            _age(400, old['chain_id'])
            write_db('new')
            time.sleep(1.1)  # chains are named by the second
            new = backup.create_backup()
            assert new['type'] == 'full', 'a week has gone by'
            path = backup.BACKUPS_DIR / new['filename']
            if damage == 'missing':
                path.unlink()
            elif damage == 'torn':
                path.write_bytes(path.read_bytes()[:-60])
            elif damage == 'bad database':
                with zipfile.ZipFile(path, 'w') as zf:
                    zf.writestr(backup.DB_ARCNAME, 'not a database, though the zip is fine')
            backup.cleanup_old_backups('1_month')
            assert (backup.BACKUPS_DIR / old['filename']).exists() == bool(damage), damage


# --- 11: a backup is opened after it is written ------------------------------

def test_11_a_damaged_database_is_not_a_backup():
    with sandbox():
        write_db('v1')
        good = backup.create_backup()
        (backup.DATA_DIR / 'libram.db').write_text('this is not a database at all, not even nearly')
        assert 'cannot be read' in refused(backup.create_backup)
        assert [b['filename'] for b in backup.load_manifest()['backups']] == [good['filename']]
        assert len(list(backup.BACKUPS_DIR.glob('*.zip'))) == 1
        # ... but it is a good reason to restore one
        backup.restore_immediate(point_for(good)['id'])
        assert read_db() == 'v1'
        assert [p for p in backup.get_restore_points() if p['is_safety']], 'and even it was kept'


# --- 12: a failed automatic backup is not silent -----------------------------

def test_12_a_failure_is_shown_at_the_next_login_until_a_backup_succeeds():
    from core.database import Database
    with sandbox() as root:
        os.environ['LIBRAM_DB_PATH'] = str(backup.DATA_DIR / 'libram.db')
        from web.app import create_app
        app = create_app()
        db = Database(os.environ['LIBRAM_DB_PATH']).connect()
        db.set_password('secret1')
        db.set_setting('backup_frequency', 'startup')
        c = app.test_client()

        def log_in():
            c.post('/login', data={'password': 'secret1'})
            return c.get('/').data
        log_in()
        blocked = root / 'a file, not a folder'
        blocked.write_text('')
        db.set_setting('backup_location', str(blocked))
        c.get('/logout')
        page = log_in()
        assert b'About your backups' in page and b'was not made' in page
        assert b'was not made' in c.get('/backups/').data
        c.get('/logout')
        assert b'About your backups' in log_in(), 'still'
        db.set_setting('backup_location', '')
        c.get('/logout')
        assert b'About your backups' not in log_in()
        db.close()


# --- 13: nothing is added to a set that is not complete ----------------------

def test_13_a_missing_or_torn_file_starts_a_new_set():
    for spoil in (lambda p: p.unlink(), lambda p: p.write_bytes(b'')):
        for which in (0, 1):
            with sandbox():
                write_db('v1')
                made = [backup.create_backup()]
                write_db('v2')
                made.append(backup.create_backup())
                assert made[1]['type'] == 'incremental'
                spoil(backup.BACKUPS_DIR / made[which]['filename'])
                time.sleep(1.1)
                write_db('v3')
                assert backup.create_backup()['type'] == 'full'
                write_db('scribble')
                backup.restore_immediate(newest_point()['id'])
                assert read_db() == 'v3'


def test_13_even_when_nothing_has_changed_since():
    from core.database import Database
    with sandbox() as root:
        db = Database(str(backup.DATA_DIR / 'libram.db')).connect()
        db.set_setting('backup_frequency', 'startup')
        first = backup.check_and_run_auto_backup(db)
        assert backup.check_and_run_auto_backup(db) is None
        (backup.BACKUPS_DIR / first['filename']).unlink()
        time.sleep(1.1)
        assert backup.check_and_run_auto_backup(db)['type'] == 'full'
        assert backup.check_and_run_auto_backup(db) is None
        # The same when the backups are to go somewhere else
        time.sleep(1.1)
        assert backup.check_and_run_auto_backup(db, root / 'cloud')['type'] == 'full'
        db.close()


# --- 14: nothing is saved in the middle --------------------------------------

def test_14_saving_waits_for_a_restore():
    with sandbox():
        point, then, _ = set_the_scene()
        log = []
        real = backup._put_database

        def slow(*args):
            saver = threading.Thread(target=lambda: (backup.wait_for_restore(), log.append('saved')))
            saver.start()
            time.sleep(0.2)
            real(*args)
            log.append('restored')
            log.append(saver)
        backup._put_database = slow
        try:
            backup.restore_immediate(point['id'])
        finally:
            backup._put_database = real
        log[1].join(5)
        assert log[0] == 'restored' and log[2] == 'saved'
        assert everything() == then


def test_14_something_saved_just_then_stops_it():
    with sandbox():
        point, _, _ = set_the_scene()
        real = backup.create_pre_restore_backup

        def meanwhile():
            real()
            conn = sqlite3.connect(str(backup.DATA_DIR / 'libram.db'))
            conn.execute("UPDATE said SET what = 'saved meanwhile'")
            conn.commit()
            conn.close()
        backup.create_pre_restore_backup = meanwhile
        try:
            assert 'try again' in refused(backup.restore_immediate, point['id'])
        finally:
            backup.create_pre_restore_backup = real
        assert read_db() == 'saved meanwhile' and not backup._restore_dir().exists()


# --- 15: a restore is all or nothing -----------------------------------------

STEPS = ('_move', '_replace_file', '_put_database', '_write_json_atomic', '_tidy_after_restore')


def _stop_at(point, n, how):
    """Run a restore that stops before its nth step. True if it got that far."""
    saved = {name: getattr(backup, name) for name in STEPS}
    count = [0]

    def counted(real):
        def step(*args, **kwargs):
            count[0] += 1
            if count[0] == n:
                raise how('stopped')
            return real(*args, **kwargs)
        return step
    for name, real in saved.items():
        setattr(backup, name, counted(real))
    try:
        backup.restore_immediate(point['id'])
        return count[0] >= n
    except (how, ValueError):
        return True
    finally:
        for name, real in saved.items():
            setattr(backup, name, real)


def test_15_a_crash_at_any_step_leaves_all_of_one_or_all_of_the_other():
    outcomes, n = [], 0
    while True:
        n += 1
        with sandbox():
            point, then, now = set_the_scene()
            if not _stop_at(point, n, Crash):
                break
            backup.recover_interrupted_restore()
            here = everything()
            assert here in (then, now), f'a mixture after a stop at step {n}: {here}'
            outcomes.append('then' if here == then else 'now')
            assert not backup._restore_dir().exists()
            assert backup.recover_interrupted_restore() is False
            # and it can still be done
            backup.restore_immediate(point['id'])
            assert everything() == then
    assert n > 12, f'only {n} steps were tried'
    assert outcomes == sorted(outcomes), 'never back again once it was done'
    assert set(outcomes) == {'now', 'then'}


def test_15_a_crash_while_undoing_is_no_worse():
    for n in range(1, 9):
        with sandbox():
            point, _, now = set_the_scene()
            _stop_at(point, 11, Crash)
            real, count = backup._move, [0]

            def step(*args):
                count[0] += 1
                if count[0] == n:
                    raise Crash
                return real(*args)
            backup._move = step
            try:
                backup.recover_interrupted_restore()
            except Crash:
                pass
            finally:
                backup._move = real
            backup.recover_interrupted_restore()
            assert everything() == now, n


def test_15_an_error_is_undone_on_the_spot():
    n = 0
    while True:
        n += 1
        with sandbox():
            point, then, now = set_the_scene()
            if not _stop_at(point, n, OSError):
                break
            if not backup._restore_dir().exists():
                assert everything() == now, n
            else:  # only the tidying was left
                assert everything() == then
                backup.recover_interrupted_restore()
                assert everything() == then


def test_15_a_restore_for_one_database_is_not_undone_in_another():
    with sandbox() as root:
        point, _, now = set_the_scene()
        _stop_at(point, 11, Crash)
        other = root / 'other.db'
        write_db('another library', other)
        os.environ['LIBRAM_DB_PATH'] = str(other)
        backup.recover_interrupted_restore()
        assert read_db(other) == 'another library'
        del os.environ['LIBRAM_DB_PATH']
        assert everything() == now


def test_15_other_connections_see_the_restored_books():
    with sandbox():
        write_db('then')
        conn = sqlite3.connect(str(backup.DATA_DIR / 'libram.db'))
        conn.execute('PRAGMA journal_mode = WAL')
        point = point_for(backup.create_backup())
        conn.execute("UPDATE said SET what = 'now'")
        conn.commit()
        backup.restore_immediate(point['id'])
        assert conn.execute('SELECT what FROM said').fetchone()[0] == 'then'
        conn.execute("UPDATE said SET what = 'later'")
        conn.commit()
        conn.close()
        assert read_db() == 'later'


# --- 16: a file that cannot be read is not a deleted file --------------------

def test_16_a_folder_that_cannot_be_read_stops_the_backup():
    with sandbox():
        (backup.COVERS_DIR / 'thumbs' / 'a.webp').write_text('x')
        write_db('v1')
        backup.create_backup()
        write_db('v2')
        (backup.COVERS_DIR / 'thumbs').chmod(0)
        try:
            try:
                backup.create_backup()
                raise AssertionError('it made one all the same')
            except OSError:
                pass
        finally:
            (backup.COVERS_DIR / 'thumbs').chmod(0o755)
        assert len(backup.load_manifest()['backups']) == 1


# --- 17: the recorded hash is of the bytes in the zip ------------------------

def test_17_the_hash_is_of_what_went_in():
    with sandbox():
        cover = backup.COVERS_DIR / 'a.jpg'
        cover.write_text('first')
        write_db('v1')
        real = backup._zip_and_hash

        def changed_after(zf, path, arcname):
            result = real(zf, path, arcname)
            if arcname == 'covers/a.jpg':
                cover.write_text('second')
            return result
        backup._zip_and_hash = changed_after
        try:
            backup.create_backup()
        finally:
            backup._zip_and_hash = real
        assert backup.create_backup(), 'the second is still to be backed up'
        cover.write_text('scribble')
        backup.restore_immediate(newest_point()['id'])
        assert cover.read_text() == 'second'


if __name__ == '__main__':
    for name, test in list(globals().items()):
        if name.startswith('test_'):
            test()
            print('PASS:', name)
