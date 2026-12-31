#!/usr/bin/env python3
"""
Old backups are removed only when a new backup has just been made.

Before November 29, 2026, Libram ran the retention cleanup in three places:
after an automatic backup, at EVERY logout whether or not a backup was made,
and the moment the backup settings were saved. The last one made the
retention dropdown destructive: one slip onto "1 Month" deleted every older
chain on the spot. Backup Now, meanwhile, did not clean up at all.

Now there is one rule, the same as Hermanubis, MailRepo and Daybook: the
cleanup follows a new backup, automatic or manual, and nothing else.

Nothing here writes a backup or touches real data: the backup engine is
replaced with stand-ins for the length of each test. Plain script, like the
other Libram tests: no pytest needed.

    ./venv/bin/python test_retention_after_backup.py
"""

import sys
from contextlib import contextmanager
from pathlib import Path

from flask import Flask

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402,F401 - before any project import

from core import backup                      # noqa: E402
from web.blueprints import backups as bp     # noqa: E402


class FakeDB:
    """Just the two calls the backup routes make."""

    def __init__(self, **settings):
        self.settings = dict(settings)

    def get_setting(self, key, default=None):
        return self.settings.get(key, default)

    def set_setting(self, key, value):
        self.settings[key] = value


_PATCHED = ('cleanup_old_backups', 'create_backup', 'get_backup_dir',
            'record_backup_state', 'detect_cloud_folders', 'check_and_run_auto_backup')


@contextmanager
def patched():
    """
    Replace the backup engine with stand-ins, so no zip is written and no
    file is hashed; the real functions are put back afterwards.

    Yields (cleanups, made):
      cleanups       - every call to the retention cleanup, as (retention, location)
      made['result'] - what create_backup returns: a dict for a new backup,
                       None for "nothing changed", or an exception to raise
    """
    saved = {name: getattr(backup, name) for name in _PATCHED}
    cleanups = []
    made = {'result': {'filename': 'libram_full_x.zip', 'type': 'full',
                       'backup_size': 1024}}

    def create(backup_dir, db):
        if isinstance(made['result'], Exception):
            raise made['result']
        return made['result']

    backup.cleanup_old_backups = lambda retention, loc=None: cleanups.append((retention, loc))
    backup.create_backup = create
    backup.get_backup_dir = lambda db=None: Path('/tmp')
    backup.record_backup_state = lambda db: None
    backup.detect_cloud_folders = lambda: []
    try:
        yield cleanups, made
    finally:
        for name, value in saved.items():
            setattr(backup, name, value)


def client_for(db):
    app = Flask(__name__)
    app.get_db = lambda: db
    app.register_blueprint(bp.backups_bp, url_prefix='/backups')
    return app, app.test_client()


# ---- Backup Now ------------------------------------------------------------

def test_backup_now_cleans_up_after_a_new_backup():
    with patched() as (cleanups, made):
        db = FakeDB(backup_retention='1_month', backup_location='')
        _, client = client_for(db)
        r = client.post('/backups/create')
        assert r.get_json()['status'] == 'ok'
        assert cleanups == [('1_month', None)]


def test_backup_now_passes_the_custom_location():
    with patched() as (cleanups, made):
        db = FakeDB(backup_retention='6_months', backup_location='/home/x/Dropbox/L')
        _, client = client_for(db)
        client.post('/backups/create')
        assert cleanups == [('6_months', '/home/x/Dropbox/L')]


def test_backup_now_with_no_changes_removes_nothing():
    """No new backup was made, so nothing has replaced the old ones."""
    with patched() as (cleanups, made):
        made['result'] = None
        db = FakeDB(backup_retention='1_month')
        _, client = client_for(db)
        body = client.post('/backups/create').get_json()
        assert body['no_changes'] is True
        assert cleanups == []


def test_backup_now_keeps_everything_under_forever():
    with patched() as (cleanups, made):
        db = FakeDB(backup_retention='forever')
        _, client = client_for(db)
        client.post('/backups/create')
        assert cleanups == []


def test_a_backup_that_fails_never_reaches_the_cleanup():
    with patched() as (cleanups, made):
        made['result'] = OSError('disk full')
        db = FakeDB(backup_retention='1_month')
        _, client = client_for(db)
        r = client.post('/backups/create')
        assert r.status_code == 500
        assert cleanups == []


def test_a_cleanup_that_fails_does_not_fail_the_backup():
    with patched() as (cleanups, made):
        def broken(retention, loc=None):
            raise PermissionError('Permission denied')

        backup.cleanup_old_backups = broken
        db = FakeDB(backup_retention='1_month')
        _, client = client_for(db)
        r = client.post('/backups/create')
        assert r.status_code == 200
        assert r.get_json()['filename'] == 'libram_full_x.zip'


# ---- saving the settings ---------------------------------------------------

def test_saving_a_shorter_retention_deletes_nothing():
    """The slip this was changed for: 6 Months -> 1 Month by accident."""
    with patched() as (cleanups, made):
        db = FakeDB(backup_retention='6_months', backup_location='')
        _, client = client_for(db)
        r = client.post('/backups/settings',
                        data={'frequency': 'daily', 'retention': '1_month',
                              'location': 'default'})
        assert r.get_json()['status'] == 'ok'
        assert db.settings['backup_retention'] == '1_month'   # saved...
        assert cleanups == []                                 # ...and nothing removed


def test_the_new_setting_takes_effect_at_the_next_backup():
    with patched() as (cleanups, made):
        db = FakeDB(backup_retention='6_months', backup_location='')
        _, client = client_for(db)
        client.post('/backups/settings',
                    data={'frequency': 'manual', 'retention': '1_month',
                          'location': 'default'})
        assert cleanups == []
        client.post('/backups/create')
        assert cleanups == [('1_month', None)]


# ---- logout and shutdown ---------------------------------------------------

def test_logout_with_no_backup_due_removes_nothing():
    """check_auto_backup used to clean up first, "regardless of whether a
    backup is created"."""
    with patched() as (cleanups, made):
        ran = []
        backup.check_and_run_auto_backup = lambda db: ran.append(1) or None
        db = FakeDB(backup_retention='1_month')
        app, _ = client_for(db)
        bp.check_auto_backup(app)
        assert ran == [1]          # the check still runs
        assert cleanups == []      # and deletes nothing by itself


def test_the_automatic_backup_still_cleans_up_after_itself():
    """Read from the source, because running it for real means a database,
    a hash and a zip: the cleanup call sits inside the `if result:` that
    follows create_backup in check_and_run_auto_backup."""
    src = Path(backup.__file__).read_text()
    fn = src[src.index('def check_and_run_auto_backup('):]
    fn = fn[:fn.index('\ndef ', 1)]
    made_at = fn.index('result = create_backup(')
    guarded = fn.index('if result:', made_at)
    cleaned = fn.index('cleanup_old_backups(', guarded)
    assert made_at < guarded < cleaned


def test_manual_only_never_backs_up_or_cleans_up_on_its_own():
    """So Backup Now is the one place a manual-only library is cleaned up,
    which is why it has to do it."""
    src = Path(backup.__file__).read_text()
    fn = src[src.index('def check_and_run_auto_backup('):]
    fn = fn[:fn.index('\ndef ', 1)]
    manual = fn.index("if frequency == 'manual':")
    assert 'return None' in fn[manual:manual + 60]
    assert manual < fn.index('result = create_backup(')


def test_there_is_exactly_one_cleanup_call_in_the_routes():
    """One helper, called once: after Backup Now. A second call appearing
    here is how the three paths drifted apart in the first place."""
    src = Path(bp.__file__).read_text()
    assert src.count('backup.cleanup_old_backups(') == 1
    assert src.count('_apply_retention(db)') == 2      # the def and the call


TESTS = [
    test_backup_now_cleans_up_after_a_new_backup,
    test_backup_now_passes_the_custom_location,
    test_backup_now_with_no_changes_removes_nothing,
    test_backup_now_keeps_everything_under_forever,
    test_a_backup_that_fails_never_reaches_the_cleanup,
    test_a_cleanup_that_fails_does_not_fail_the_backup,
    test_saving_a_shorter_retention_deletes_nothing,
    test_the_new_setting_takes_effect_at_the_next_backup,
    test_logout_with_no_backup_due_removes_nothing,
    test_the_automatic_backup_still_cleans_up_after_itself,
    test_manual_only_never_backs_up_or_cleans_up_on_its_own,
    test_there_is_exactly_one_cleanup_call_in_the_routes,
]


if __name__ == '__main__':
    print('=== Retention After Backup Tests ===\n')
    failed = 0
    for test in TESTS:
        try:
            test()
            passed, detail = True, ''
        except Exception as e:  # noqa: BLE001 - report and keep going
            passed = False
            detail = f'  ({type(e).__name__}: {e})'
        failed += not passed
        print(f"  {'✓ PASS' if passed else '✗ FAIL'}  {test.__name__}{detail}")
    print(f"\n{'=' * 40}")
    print('ALL TESTS PASSED' if not failed else f'{failed} TEST(S) FAILED')
    print('=' * 40)
    sys.exit(1 if failed else 0)
