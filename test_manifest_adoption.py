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

Runs entirely inside temporary directories (core.backup's module-level paths
are pointed at a scratch folder for each test), so it never touches real data.
Plain script, like the other Libram tests: no pytest needed.

    ./venv/bin/python test_manifest_adoption.py
"""

import json
import os
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402,F401 - before any project import

from core import backup                      # noqa: E402

_PATH_ATTRS = ('DATA_DIR', 'COVERS_DIR', 'BACKUPS_DIR', 'MANIFEST_FILE', 'USER_BG_DIR')


@contextmanager
def sandbox():
    """
    Point core.backup at a fresh temp folder; restore the real paths after.

    Yields (cloud, tmp_path): `cloud` is an empty custom backup folder, and
    `tmp_path` is the scratch root, for files that must live outside it.
    """
    saved = {name: getattr(backup, name) for name in _PATH_ATTRS}
    saved_env = os.environ.pop('LIBRAM_DB_PATH', None)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        root = tmp_path / 'libram'
        backup.DATA_DIR = root / 'data'
        backup.COVERS_DIR = root / 'covers'
        backup.BACKUPS_DIR = root / 'backups'
        backup.MANIFEST_FILE = root / 'backups' / 'manifest.json'
        backup.USER_BG_DIR = root / 'web' / 'static' / 'user_backgrounds'
        (root / 'data').mkdir(parents=True)
        (root / 'covers' / 'thumbs').mkdir(parents=True)
        cloud = tmp_path / 'cloud' / 'Libram Backups'
        cloud.mkdir(parents=True)
        try:
            yield cloud, tmp_path
        finally:
            for name, value in saved.items():
                setattr(backup, name, value)
            if saved_env is not None:
                os.environ['LIBRAM_DB_PATH'] = saved_env


def _stamp(days_ago):
    return datetime.now() - timedelta(days=days_ago)


def _zip_in(folder, kind, days_ago):
    """A real, minimal Libram backup zip in `folder`; returns its manifest entry."""
    when = _stamp(days_ago)
    name = f"libram_{kind}_{when:%Y-%m-%d_%H%M%S}.zip"
    with zipfile.ZipFile(folder / name, 'w') as zf:
        zf.writestr('data/libram.db', b'')  # an empty file is an empty database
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

def test_altered_manifest_cannot_get_an_outside_file_deleted():
    with sandbox() as (cloud, tmp_path):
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


def test_backup_shaped_name_in_another_folder_is_not_adopted():
    with sandbox() as (cloud, tmp_path):
        elsewhere = tmp_path / 'elsewhere'
        elsewhere.mkdir()
        stray = _zip_in(elsewhere, 'full', 400)     # looks like a backup, lives outside
        recent = _zip_in(cloud, 'full', 2)
        _mirror(cloud, [stray, recent])

        backup.recover_manifest([cloud])
        backup.cleanup_old_backups('1_month', cloud)

        assert (elsewhere / stray['filename']).exists()
        assert [e['filename'] for e in _adopted()] == [recent['filename']]


_NOT_BACKUP_NAMES = [
    '../../Documents/tax_return.pdf',
    '/etc/hosts',
    'libram_full_2026-01-01_000000.zip/../../x',
    'notes.txt',
    '',
    None,
    42,
]


def test_entries_that_do_not_name_a_backup_are_not_adopted():
    for filename in _NOT_BACKUP_NAMES:
        with sandbox() as (cloud, _tmp_path):
            good = _zip_in(cloud, 'full', 2)
            bad = dict(good, filename=filename, chain_id='20250101_000000',
                       created_at=_stamp(400).isoformat())
            _mirror(cloud, [bad, 'not even an entry', good])

            assert backup.recover_manifest([cloud]) == 1, f"filename {filename!r}"
            assert [e['filename'] for e in _adopted()] == [good['filename']], f"filename {filename!r}"


def test_entries_with_unusable_details_are_not_adopted():
    with sandbox() as (cloud, _tmp_path):
        good = _zip_in(cloud, 'full', 2)
        other = _zip_in(cloud, 'full', 5)
        _mirror(cloud, [dict(other, created_at='yesterday-ish'), good])
        assert backup.recover_manifest([cloud]) == 1
        backup.get_restore_points()                  # must not raise on what was adopted


# -- the cleanup does not trust the manifest either -------------------------

def test_cleanup_never_deletes_a_file_that_is_not_a_backup():
    with sandbox() as (cloud, tmp_path):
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

def test_honest_mirror_is_adopted_and_old_chains_still_pruned():
    with sandbox() as (cloud, _tmp_path):
        old_full, old_incr = _zip_in(cloud, 'full', 400), _zip_in(cloud, 'incr', 399)
        old_incr['chain_id'] = old_full['chain_id']
        recent = _zip_in(cloud, 'full', 2)
        _mirror(cloud, [old_full, old_incr, recent])

        assert backup.recover_manifest([cloud]) == 3
        backup.cleanup_old_backups('1_month', cloud)

        assert not (cloud / old_full['filename']).exists()
        assert not (cloud / old_incr['filename']).exists()
        assert (cloud / recent['filename']).exists()


def test_mirror_written_on_another_machine_is_pointed_at_this_folder():
    with sandbox() as (cloud, _tmp_path):
        a, b = _zip_in(cloud, 'full', 3), _zip_in(cloud, 'full', 2)
        for entry in (a, b):                         # the path it had on the old machine
            entry['backup_dir'] = '/Users/someone-else/Dropbox/Libram Backups'
        _mirror(cloud, [a, b])

        assert backup.recover_manifest([cloud]) == 2
        assert {e['backup_dir'] for e in _adopted()} == {str(cloud)}


def test_mirror_listing_nothing_usable_falls_back_to_the_zip_files():
    with sandbox() as (cloud, _tmp_path):
        real = _zip_in(cloud, 'full', 2)
        _mirror(cloud, [{'filename': '/etc/hosts', 'type': 'full', 'chain_id': 'x',
                         'created_at': _stamp(400).isoformat()}])

        assert backup.recover_manifest([cloud]) == 1
        assert [e['filename'] for e in _adopted()] == [real['filename']]


TESTS = [
    test_altered_manifest_cannot_get_an_outside_file_deleted,
    test_backup_shaped_name_in_another_folder_is_not_adopted,
    test_entries_that_do_not_name_a_backup_are_not_adopted,
    test_entries_with_unusable_details_are_not_adopted,
    test_cleanup_never_deletes_a_file_that_is_not_a_backup,
    test_honest_mirror_is_adopted_and_old_chains_still_pruned,
    test_mirror_written_on_another_machine_is_pointed_at_this_folder,
    test_mirror_listing_nothing_usable_falls_back_to_the_zip_files,
]


if __name__ == '__main__':
    print('=== Manifest Adoption Tests ===\n')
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
