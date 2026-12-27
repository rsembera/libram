#!/usr/bin/env python3
"""
A manifest found in a backup folder is checked before it is believed.

When Libram's own manifest is missing (a new machine, a lost file), opening
the Backups page adopts the copy mirrored into the backup folder. Before
December 27, 2026, that copy was taken whole: each entry's folder and file
name were kept exactly as written. The retention cleanup later deletes
whatever old entries point at, so a manifest altered by anyone who could
write to the backup folder (a cloud account, for one) could have files
anywhere on the machine deleted the next time old backups were removed.

Now an adopted entry must be a Libram backup, by name, that is really in
one of the folders searched, and it is recorded as living there. The
cleanup also refuses to delete anything that is not named like a Libram
backup, whatever the manifest says.

Found by comparing the backup code of EdgeCase, MailRepo, Hermanubis,
Daybook and Libram after a related fault turned up in EdgeCase.

Run with:  ./venv/bin/python -m pytest test_manifest_adoption.py
"""

import json
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from core import backup                      # noqa: E402


@pytest.fixture
def lib(tmp_path, monkeypatch):
    root = tmp_path / 'libram'
    monkeypatch.delenv('LIBRAM_DB_PATH', raising=False)
    monkeypatch.setattr(backup, 'APP_ROOT', root)
    monkeypatch.setattr(backup, 'DATA_DIR', root / 'data')
    monkeypatch.setattr(backup, 'COVERS_DIR', root / 'covers')
    monkeypatch.setattr(backup, 'BACKUPS_DIR', root / 'backups')
    monkeypatch.setattr(backup, 'MANIFEST_FILE', root / 'backups' / 'manifest.json')
    monkeypatch.setattr(backup, 'USER_BG_DIR', root / 'web' / 'static' / 'user_backgrounds')
    (root / 'data').mkdir(parents=True)
    (root / 'covers' / 'thumbs').mkdir(parents=True)
    cloud = tmp_path / 'cloud' / 'Libram Backups'
    cloud.mkdir(parents=True)
    return cloud


def _stamp(days_ago):
    return datetime.now() - timedelta(days=days_ago)


def _zip_in(folder, kind, days_ago):
    """A real, minimal Libram backup zip in `folder`; returns its manifest entry."""
    when = _stamp(days_ago)
    name = f"libram_{kind}_{when:%Y-%m-%d_%H%M%S}.zip"
    with zipfile.ZipFile(folder / name, 'w') as zf:
        zf.writestr('data/libram.db', 'db')
    return {'filename': name,
            'type': {'full': 'full', 'incr': 'incremental', 'pre_restore': 'pre_restore'}[kind],
            'chain_id': 'pre_restore' if kind == 'pre_restore' else f"{when:%Y%m%d_%H%M%S}",
            'created_at': when.isoformat(), 'file_count': 1, 'backup_size': 100,
            'backup_dir': str(folder)}


def _mirror(cloud, entries):
    (cloud / 'manifest.json').write_text(json.dumps(
        {'backups': entries, 'last_full_hashes': {}, 'current_chain_id': None}))


def _adopted():
    return backup.load_manifest()['backups']


# -- the fault ---------------------------------------------------------------

def test_altered_manifest_cannot_get_an_outside_file_deleted(lib, tmp_path):
    cloud = lib
    documents = tmp_path / 'Documents'
    documents.mkdir()
    victim = documents / 'tax_return.pdf'
    victim.write_text('irreplaceable')

    old = _stamp(400)
    planted = {'filename': 'tax_return.pdf', 'type': 'full',
               'chain_id': f"{old:%Y%m%d_%H%M%S}", 'created_at': old.isoformat(),
               'file_count': 1, 'backup_size': 1, 'backup_dir': str(documents)}
    recent = _zip_in(cloud, 'full', 2)          # a newer chain, so the old one is removable
    _mirror(cloud, [planted, recent])

    backup.recover_manifest([cloud])
    backup.cleanup_old_backups('1_month', cloud)

    assert victim.exists(), "an altered manifest in the backup folder got an outside file deleted"
    assert [e['filename'] for e in _adopted()] == [recent['filename']]


def test_backup_shaped_name_in_another_folder_is_not_adopted(lib, tmp_path):
    cloud = lib
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    stray = _zip_in(elsewhere, 'full', 400)     # looks like a backup, lives outside
    recent = _zip_in(cloud, 'full', 2)
    _mirror(cloud, [stray, recent])

    backup.recover_manifest([cloud])
    backup.cleanup_old_backups('1_month', cloud)

    assert (elsewhere / stray['filename']).exists()
    assert [e['filename'] for e in _adopted()] == [recent['filename']]


@pytest.mark.parametrize("filename", [
    '../../Documents/tax_return.pdf',
    '/etc/hosts',
    'libram_full_2026-01-01_000000.zip/../../x',
    'notes.txt',
    '',
    None,
    42,
])
def test_entries_that_do_not_name_a_backup_are_not_adopted(lib, filename):
    cloud = lib
    good = _zip_in(cloud, 'full', 2)
    bad = dict(good, filename=filename, chain_id='20250101_000000',
               created_at=_stamp(400).isoformat())
    _mirror(cloud, [bad, 'not even an entry', good])

    assert backup.recover_manifest([cloud]) == 1
    assert [e['filename'] for e in _adopted()] == [good['filename']]


def test_entries_with_unusable_details_are_not_adopted(lib):
    cloud = lib
    good = _zip_in(cloud, 'full', 2)
    other = _zip_in(cloud, 'full', 5)
    _mirror(cloud, [dict(other, created_at='yesterday-ish'), good])
    assert backup.recover_manifest([cloud]) == 1
    backup.get_restore_points()                  # must not raise on what was adopted


# -- the cleanup does not trust the manifest either -------------------------

def test_cleanup_never_deletes_a_file_that_is_not_a_backup(lib, tmp_path):
    cloud = lib
    victim = tmp_path / 'thesis.docx'
    victim.write_text('irreplaceable')
    old = _stamp(400)
    recent = _zip_in(cloud, 'full', 2)
    manifest = backup.load_manifest()
    manifest['backups'] = [
        {'filename': 'thesis.docx', 'type': 'full', 'chain_id': f"{old:%Y%m%d_%H%M%S}",
         'created_at': old.isoformat(), 'backup_dir': str(tmp_path)},
        {'filename': 'thesis.docx', 'type': 'pre_restore', 'chain_id': 'pre_restore',
         'created_at': old.isoformat(), 'backup_dir': str(tmp_path)},
        recent,
    ]
    backup.save_manifest(manifest)

    backup.cleanup_old_backups('1_month', cloud)

    assert victim.exists()
    assert [e['filename'] for e in _adopted()] == [recent['filename']]


# -- honest manifests are adopted as before ---------------------------------

def test_honest_mirror_is_adopted_and_old_chains_still_pruned(lib):
    cloud = lib
    old_full, old_incr = _zip_in(cloud, 'full', 400), _zip_in(cloud, 'incr', 399)
    old_incr['chain_id'] = old_full['chain_id']
    recent = _zip_in(cloud, 'full', 2)
    _mirror(cloud, [old_full, old_incr, recent])

    assert backup.recover_manifest([cloud]) == 3
    backup.cleanup_old_backups('1_month', cloud)

    assert not (cloud / old_full['filename']).exists()
    assert not (cloud / old_incr['filename']).exists()
    assert (cloud / recent['filename']).exists()


def test_mirror_written_on_another_machine_is_pointed_at_this_folder(lib):
    cloud = lib
    a, b = _zip_in(cloud, 'full', 3), _zip_in(cloud, 'full', 2)
    for entry in (a, b):                         # the path it had on the old machine
        entry['backup_dir'] = '/Users/someone-else/Dropbox/Libram Backups'
    _mirror(cloud, [a, b])

    assert backup.recover_manifest([cloud]) == 2
    assert {e['backup_dir'] for e in _adopted()} == {str(cloud)}


def test_mirror_listing_nothing_usable_falls_back_to_the_zip_files(lib):
    cloud = lib
    real = _zip_in(cloud, 'full', 2)
    _mirror(cloud, [{'filename': '/etc/hosts', 'type': 'full', 'chain_id': 'x',
                     'created_at': _stamp(400).isoformat()}])

    assert backup.recover_manifest([cloud]) == 1
    assert [e['filename'] for e in _adopted()] == [real['filename']]
