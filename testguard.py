"""
Keeps the tests away from real data. Every test file imports this before
anything of Libram's; conftest.py does the same for pytest.

On 2026-12-29 a test's clean-up line in EdgeCase was given an empty path, which
means the current folder, and deleted a working copy with real records in it.
Libram keeps its reading log in the folder the code is in, so:

1. The tests refuse to start in a copy that holds one. Use a separate clone.
2. Everything they write goes in one temporary folder, removed at the end. All
   of Libram's own paths are pointed there too (LIBRAM_HOME, see core/paths.py),
   whatever the shell had set.
3. They run from inside that folder, so an empty or relative path cannot reach
   the repository.
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

REAL_DATA = (
    'data/libram.db',
    'data/.secret_key',
    'backups',
    'covers',
    'web/static/user_backgrounds',
    'docs/private',
)


def real_data_in(folder):
    """Which of a real installation's files are in `folder` (dangling links count)."""
    return [name for name in REAL_DATA if os.path.lexists(Path(folder) / name)]


_found = real_data_in(ROOT)
if _found:
    sys.exit(f"\nNOT RUN: {ROOT} holds real data ({', '.join(_found)}). "
             "Run the tests in a separate clone.\n")

if any(name == 'core' or name.startswith(('core.', 'web.')) for name in sys.modules):
    sys.exit('\nNOT RUN: import testguard before anything of Libram\'s, '
             'which reads its paths as it loads.\n')

SUITE_TMP = Path(tempfile.mkdtemp(prefix='libram-suite-')).resolve()
atexit.register(shutil.rmtree, SUITE_TMP, ignore_errors=True)
tempfile.tempdir = os.environ['TMPDIR'] = str(SUITE_TMP)
os.environ.pop('PYTEST_DEBUG_TEMPROOT', None)
os.environ.pop('LIBRAM_DB_PATH', None)
os.environ['LIBRAM_HOME'] = str(SUITE_TMP / 'home')


def move_in():
    """Work from inside the temporary folder from now on."""
    os.chdir(SUITE_TMP)


# Under pytest, conftest.py does this once pytest has found the tests
if 'pytest' not in sys.modules:
    move_in()
