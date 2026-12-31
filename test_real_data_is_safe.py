#!/usr/bin/env python3
"""
Real data is out of reach of the tests, and of Libram's own tidying up.

    ./venv/bin/python test_real_data_is_safe.py
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402 - before any project import

from core import backup, paths  # noqa: E402
from core.database import Database  # noqa: E402
from web.blueprints import covers  # noqa: E402

COVER = 'a' * 32 + '.jpg'


@contextmanager
def scratch():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@contextmanager
def swapped(owner, **values):
    """Replace attributes for the length of a test."""
    saved = {name: getattr(owner, name) for name in values}
    for name, value in values.items():
        setattr(owner, name, value)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(owner, name, value)


def run(code, **env):
    """Run a line of Python in a fresh interpreter, in the repository's setting."""
    full = {k: v for k, v in os.environ.items() if not k.startswith('LIBRAM_')}
    full.update(env)
    return subprocess.run([sys.executable, '-c', f'import sys; sys.path.insert(0, {str(testguard.ROOT)!r}); {code}'],
                          env=full, capture_output=True, text=True, timeout=60)


# ---------------------------------------------------------------- the guard

def test_every_test_file_imports_the_guard_first():
    files = sorted(testguard.ROOT.glob('test_*.py'))
    assert len(files) >= 7
    for file in files:
        text = file.read_text()
        guard = re.search(r'^import testguard', text, re.M)
        project = re.search(r'^\s*(?:from|import) (?:core|web)\b', text, re.M)
        assert guard, f'{file.name} does not import testguard'
        assert not project or guard.start() < project.start(), f'{file.name} imports Libram before the guard'
    assert (testguard.ROOT / 'conftest.py').read_text().index('import testguard') < \
        (testguard.ROOT / 'conftest.py').read_text().index('import pytest')


def test_the_tests_refuse_to_start_beside_real_data():
    """Both ways in, pytest and a script, for each thing that marks a real copy."""
    for marker in testguard.REAL_DATA:
        with scratch() as repo:
            for name in ('testguard.py', 'conftest.py'):
                shutil.copy2(testguard.ROOT / name, repo / name)
            (repo / 'test_x.py').write_text(
                'import testguard\nfrom pathlib import Path\n'
                f'def test_x(): Path({str(repo / "it-ran")!r}).touch()\n'
                'if __name__ == "__main__": test_x()\n')
            real = repo / marker
            real.parent.mkdir(parents=True, exist_ok=True)
            real.write_text('dummy')
            for command in ([sys.executable, 'test_x.py'], [sys.executable, '-m', 'pytest', '-q']):
                result = subprocess.run(command, cwd=repo, capture_output=True, text=True, timeout=60)
                assert result.returncode != 0, (marker, command)
                assert 'NOT RUN' in result.stdout + result.stderr, (marker, command)
            assert not (repo / 'it-ran').exists(), marker
            assert real.read_text() == 'dummy', marker


def test_a_dangling_link_counts_as_real_data():
    with scratch() as repo:
        (repo / 'data').mkdir()
        (repo / 'data' / 'libram.db').symlink_to(repo / 'unplugged-drive' / 'libram.db')
        assert testguard.real_data_in(repo) == ['data/libram.db']


def test_everything_points_at_the_temporary_folder():
    tmp = testguard.SUITE_TMP
    for path in (paths.HOME, paths.DATA_DIR, paths.COVERS_DIR, paths.BACKUPS_DIR, paths.USER_BG_DIR,
                 paths.db_path(), backup.DATA_DIR, backup.COVERS_DIR, backup.BACKUPS_DIR, backup.MANIFEST_FILE,
                 backup.USER_BG_DIR, Path(covers.COVERS_DIR), Path(Database().db_path),
                 Path(tempfile.gettempdir()), Path.cwd()):
        assert path.resolve().is_relative_to(tmp), path
    # An empty path means the current folder, and that is not the repository
    assert not Path('').resolve().is_relative_to(testguard.ROOT)


# ---------------------------------------------------------------- the paths

def test_an_empty_path_counts_as_not_set():
    result = run('from core import paths; print(paths.HOME == paths.CODE, paths.db_path() == paths.CODE/"data"/"libram.db")',
                 LIBRAM_HOME='  ', LIBRAM_DB_PATH='')
    assert result.stdout.split() == ['True', 'True'], result.stderr


def test_a_relative_path_is_refused():
    for name, line in (('LIBRAM_HOME', 'import core.paths'),
                       ('LIBRAM_DB_PATH', 'from core import paths; paths.db_path()')):
        for value in ('.', 'data', '../libram'):
            result = run(line, **{name: value})
            assert result.returncode != 0 and 'must be a full path' in result.stderr, (name, value)


def test_libram_home_moves_everything():
    result = run('from core import paths as p; print(all(x.is_relative_to("/tmp/elsewhere") for x in '
                 '(p.DATA_DIR, p.COVERS_DIR, p.BACKUPS_DIR, p.USER_BG_DIR, p.db_path())))', LIBRAM_HOME='/tmp/elsewhere')
    assert result.stdout.strip() == 'True', result.stderr


# ---------------------------------------------------------------- tidying up

@contextmanager
def library(books=1):
    """A covers folder with one cover, and its own database beside it."""
    with scratch() as home:
        (home / 'covers').mkdir()
        (home / 'covers' / COVER).write_text('art')
        with Database(str(home / 'data' / 'libram.db')) as db:
            for i in range(books):
                db.add_book(f'Book {i}', cover_filename=COVER if i == 0 else None)
        with swapped(covers, COVERS_DIR=str(home / 'covers')):
            yield home, home / 'covers' / COVER


def test_starting_on_another_database_leaves_the_covers_alone():
    """Until December 31, 2026 this deleted every cover of the real library."""
    with library() as (home, cover):
        other = home / 'try-out.db'
        with Database(str(other)) as db:
            db.add_book('Made up')
        assert covers.cleanup_orphaned_covers(str(other)) == 0
        assert cover.exists()


def test_a_database_with_no_books_leaves_the_covers_alone():
    with library(books=0) as (home, cover):
        assert covers.cleanup_orphaned_covers(str(home / 'data' / 'libram.db')) == 0
        assert cover.exists()


def test_a_missing_database_leaves_the_covers_alone():
    with library() as (_, cover):
        assert covers.cleanup_orphaned_covers('') == 0
        assert cover.exists()


def test_a_real_orphan_is_still_tidied_away():
    with library() as (home, cover):
        orphan = home / 'covers' / ('b' * 32 + '.jpg')
        orphan.write_text('abandoned')
        (home / 'covers' / 'my own scan.jpg').write_text('not ours')
        assert covers.cleanup_orphaned_covers(str(home / 'data' / 'libram.db')) == 1
        assert not orphan.exists() and cover.exists() and (home / 'covers' / 'my own scan.jpg').exists()


def test_a_backup_with_no_folder_recorded_is_not_looked_for_in_the_current_one():
    """A blank backup_dir in the manifest used to mean the current folder."""
    with scratch() as tmp:
        old, new = 'libram_full_2020-01-01_090000.zip', 'libram_full_2020-02-01_090000.zip'
        here, backups = tmp / 'here', tmp / 'backups'
        here.mkdir()
        backups.mkdir()
        for folder in (here, backups):
            (folder / old).write_text('zip')
        # The newer one has to work, or the old one is kept
        with zipfile.ZipFile(backups / new, 'w') as zf:
            zf.writestr('data/libram.db', b'')
        long_ago = (datetime.now() - timedelta(days=900)).isoformat()
        before = os.getcwd()
        with swapped(backup, BACKUPS_DIR=backups, MANIFEST_FILE=backups / 'manifest.json'):
            backup.save_manifest({'backups': [
                {'filename': old, 'type': 'full', 'chain_id': 'a', 'created_at': long_ago, 'backup_dir': ''},
                {'filename': new, 'type': 'full', 'chain_id': 'b', 'created_at': datetime.now().isoformat(), 'backup_dir': ''},
            ]})
            os.chdir(here)
            try:
                backup.cleanup_old_backups('1_month')
            finally:
                os.chdir(before)
        assert (here / old).exists(), 'deleted a file from the current folder'
        assert not (backups / old).exists()


TESTS = [value for name, value in list(globals().items()) if name.startswith('test_') and callable(value)]


if __name__ == '__main__':
    failed = 0
    for test in TESTS:
        try:
            test()
            print(f'  PASS  {test.__name__}')
        except Exception as e:  # noqa: BLE001 - report and keep going
            failed += 1
            print(f'  FAIL  {test.__name__}  ({type(e).__name__}: {e})')
    print('ALL TESTS PASSED' if not failed else f'{failed} TEST(S) FAILED')
    sys.exit(1 if failed else 0)
