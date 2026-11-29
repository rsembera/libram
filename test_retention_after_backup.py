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

Run with:  ./venv/bin/python -m pytest test_retention_after_backup.py
"""

import sys
from pathlib import Path

import pytest
from flask import Flask

sys.path.insert(0, str(Path(__file__).parent))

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


@pytest.fixture
def cleanups(monkeypatch):
    """Every call to the retention cleanup, as (retention, location)."""
    calls = []
    monkeypatch.setattr(backup, 'cleanup_old_backups',
                        lambda retention, loc=None: calls.append((retention, loc)))
    return calls


@pytest.fixture
def made(monkeypatch):
    """Stand-ins for the engine, so no zip is written and no file is hashed.
    `made['result']` is what create_backup returns: a dict for a new backup,
    None for "nothing changed"."""
    state = {'result': {'filename': 'libram_full_x.zip', 'type': 'full',
                        'backup_size': 1024}}

    def create(backup_dir, db):
        if isinstance(state['result'], Exception):
            raise state['result']
        return state['result']

    monkeypatch.setattr(backup, 'create_backup', create)
    monkeypatch.setattr(backup, 'get_backup_dir', lambda db=None: Path('/tmp'))
    monkeypatch.setattr(backup, 'record_backup_state', lambda db: None)
    monkeypatch.setattr(backup, 'detect_cloud_folders', lambda: [])
    return state


def client_for(db):
    app = Flask(__name__)
    app.get_db = lambda: db
    app.register_blueprint(bp.backups_bp, url_prefix='/backups')
    return app, app.test_client()


# ---- Backup Now ------------------------------------------------------------

def test_backup_now_cleans_up_after_a_new_backup(cleanups, made):
    db = FakeDB(backup_retention='1_month', backup_location='')
    _, client = client_for(db)
    r = client.post('/backups/create')
    assert r.get_json()['status'] == 'ok'
    assert cleanups == [('1_month', None)]


def test_backup_now_passes_the_custom_location(cleanups, made):
    db = FakeDB(backup_retention='6_months', backup_location='/home/x/Dropbox/L')
    _, client = client_for(db)
    client.post('/backups/create')
    assert cleanups == [('6_months', '/home/x/Dropbox/L')]


def test_backup_now_with_no_changes_removes_nothing(cleanups, made):
    """No new backup was made, so nothing has replaced the old ones."""
    made['result'] = None
    db = FakeDB(backup_retention='1_month')
    _, client = client_for(db)
    body = client.post('/backups/create').get_json()
    assert body['no_changes'] is True
    assert cleanups == []


def test_backup_now_keeps_everything_under_forever(cleanups, made):
    db = FakeDB(backup_retention='forever')
    _, client = client_for(db)
    client.post('/backups/create')
    assert cleanups == []


def test_a_backup_that_fails_never_reaches_the_cleanup(cleanups, made):
    made['result'] = OSError('disk full')
    db = FakeDB(backup_retention='1_month')
    _, client = client_for(db)
    r = client.post('/backups/create')
    assert r.status_code == 500
    assert cleanups == []


def test_a_cleanup_that_fails_does_not_fail_the_backup(monkeypatch, made):
    def broken(retention, loc=None):
        raise PermissionError('Permission denied')

    monkeypatch.setattr(backup, 'cleanup_old_backups', broken)
    db = FakeDB(backup_retention='1_month')
    _, client = client_for(db)
    r = client.post('/backups/create')
    assert r.status_code == 200
    assert r.get_json()['filename'] == 'libram_full_x.zip'


# ---- saving the settings ---------------------------------------------------

def test_saving_a_shorter_retention_deletes_nothing(cleanups, made):
    """The slip this was changed for: 6 Months -> 1 Month by accident."""
    db = FakeDB(backup_retention='6_months', backup_location='')
    _, client = client_for(db)
    r = client.post('/backups/settings',
                    data={'frequency': 'daily', 'retention': '1_month',
                          'location': 'default'})
    assert r.get_json()['status'] == 'ok'
    assert db.settings['backup_retention'] == '1_month'   # saved...
    assert cleanups == []                                 # ...and nothing removed


def test_the_new_setting_takes_effect_at_the_next_backup(cleanups, made):
    db = FakeDB(backup_retention='6_months', backup_location='')
    _, client = client_for(db)
    client.post('/backups/settings',
                data={'frequency': 'manual', 'retention': '1_month',
                      'location': 'default'})
    assert cleanups == []
    client.post('/backups/create')
    assert cleanups == [('1_month', None)]


# ---- logout and shutdown ---------------------------------------------------

def test_logout_with_no_backup_due_removes_nothing(cleanups, monkeypatch):
    """check_auto_backup used to clean up first, "regardless of whether a
    backup is created"."""
    ran = []
    monkeypatch.setattr(backup, 'check_and_run_auto_backup',
                        lambda db: ran.append(1) or None)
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
