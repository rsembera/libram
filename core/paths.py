"""
Where Libram keeps its data.

Everything it writes, and everything it ever deletes, is under one folder:
HOME. That is the folder the code is in, unless LIBRAM_HOME names another, so
a second copy of Libram (a test run, a try-out) can be kept wholly apart.

A path that is empty counts as not set, and a relative one is refused. Either
would otherwise mean "whatever folder this happened to be started from", and a
clean-up pointed at that has already cost a sibling app its real records.
"""

from __future__ import annotations

import os
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent


def _from_env(name: str) -> Path | None:
    """An absolute path from the environment, or None if it is unset or blank."""
    value = os.environ.get(name, '').strip()
    if not value:
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise RuntimeError(f'{name} must be a full path, starting with /. It is: {value!r}')
    return path


_other_home = _from_env('LIBRAM_HOME')
HOME = _other_home or CODE

DATA_DIR = HOME / 'data'
COVERS_DIR = HOME / 'covers'
BACKUPS_DIR = HOME / 'backups'
# Beside the code these have always lived among the static files
USER_BG_DIR = (HOME / 'user_backgrounds' if _other_home
               else CODE / 'web' / 'static' / 'user_backgrounds')


def db_path() -> Path:
    """The live database: LIBRAM_DB_PATH if set, or the one in the data folder.
    Read each time, because tests change it."""
    return _from_env('LIBRAM_DB_PATH') or DATA_DIR / 'libram.db'
