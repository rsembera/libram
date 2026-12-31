"""
Libram Backup System
Handles full and incremental backups with cover images.

SHARED RULES. This is one of five sibling backup systems (EdgeCase,
MailRepo, Hermanubis, Libram, Daybook), copied from one another and since
diverged. Before closing a change to backup, restore or pruning code,
check it against ../edgecase/docs/Backup_Rules.md (in the edgecase repo)
and check the same spot in the other four apps.

User-facing simplification:
- Single "Backup Now" button (system auto-decides full vs incremental)
- All backups are valid restore points
- No exposed complexity about backup chains

Backup contents:
- data/libram.db (database)
- data/.secret_key (if exists)
- covers/ (cover images)
- covers/thumbs/ (thumbnails)
- user_backgrounds/ (uploaded background images)
"""

from __future__ import annotations

import contextlib
import errno
import functools
import os
import re
import json
import hashlib
import sqlite3
import tempfile
import zipfile
import shutil
import stat
import threading
from datetime import datetime, timedelta
from pathlib import Path

from core import paths

DATA_DIR = paths.DATA_DIR
COVERS_DIR = paths.COVERS_DIR
BACKUPS_DIR = paths.BACKUPS_DIR
MANIFEST_FILE = BACKUPS_DIR / 'manifest.json'
USER_BG_DIR = paths.USER_BG_DIR

# Name of the database inside every backup zip. Fixed, regardless of where
# the live database file actually lives (see _db_path).
DB_ARCNAME = 'data/libram.db'
METADATA_NAME = '_backup_metadata.json'

# libram_<kind>_<YYYY-MM-DD_HHMMSS>[_n].zip
_BACKUP_NAME_RE = re.compile(
    r'^libram_(full|incr|pre_restore)_(\d{4}-\d{2}-\d{2}_\d{6})(?:_\d+)?\.zip$'
)


# One backup, restore or clean-up at a time: two requests can ask at once, and
# each reads the manifest, works, and writes it back. Reentrant, because they
# call one another.
_backup_lock = threading.RLock()

# Set, except while a restore is replacing things (see wait_for_restore)
_no_restore = threading.Event()
_no_restore.set()


def _serialized(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _backup_lock:
            return fn(*args, **kwargs)
    return wrapper


def _db_path() -> Path:
    """Path of the live database. Honours LIBRAM_DB_PATH, like the web app."""
    if os.environ.get('LIBRAM_DB_PATH', '').strip():
        return paths.db_path()
    return DATA_DIR / 'libram.db'


def ensure_backup_dir():
    """Create backups directory if it doesn't exist."""
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)


def get_file_hash(filepath):
    """Calculate SHA-256 hash of a file."""
    sha256 = hashlib.sha256()
    with open(filepath, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            sha256.update(chunk)
    return sha256.hexdigest()


def _walk_files(folder):
    """
    Every file under a folder. One that is not there is simply empty; one that
    cannot be read raises OSError, so that there is no backup at all rather
    than one that takes the files for deleted. (Path.rglob skips it silently.)
    """
    folder = Path(folder)

    def refuse(error):
        if not (isinstance(error, FileNotFoundError) and Path(error.filename or '') == folder):
            raise error

    found = []
    for directory, _, names in os.walk(folder, onerror=refuse):
        for name in names:
            path = Path(directory) / name
            try:
                mode = path.stat().st_mode
            except FileNotFoundError:
                continue  # removed as we looked
            if stat.S_ISREG(mode) and not name.startswith('.'):
                found.append(path)
    return sorted(found)


def get_all_backup_files():
    """
    Get list of all files that should be backed up.
    Returns dict: {relative_path: absolute_path}
    """
    files = {}
    
    # Database
    db_path = _db_path()
    if db_path.exists():
        files[DB_ARCNAME] = db_path
    
    # Secret key (essential for session security)
    secret_key_path = DATA_DIR / '.secret_key'
    if secret_key_path.exists():
        files['data/.secret_key'] = secret_key_path
    
    # Cover images, and uploaded backgrounds (of old versions)
    for folder, name in ((COVERS_DIR, 'covers'), (USER_BG_DIR, 'user_backgrounds')):
        for filepath in _walk_files(folder):
            files[f'{name}/{filepath.relative_to(folder).as_posix()}'] = filepath
    
    return files


def _copy_database(source, target):
    """Put one database's contents in another, through SQLite: all or nothing,
    taking its turn with whoever else has either of them open."""
    with contextlib.closing(sqlite3.connect(str(source))) as src, \
            contextlib.closing(sqlite3.connect(str(target), timeout=30)) as dst:
        src.backup(dst)


def _check_database(path):
    """Raise ValueError if a database is damaged."""
    try:
        with contextlib.closing(sqlite3.connect(str(path))) as conn:
            result = conn.execute('PRAGMA integrity_check').fetchone()[0]
    except sqlite3.Error as e:
        result = str(e)
    if result != 'ok':
        raise ValueError(f'the database in it is damaged ({result})')


@contextlib.contextmanager
def _consistent_sources(files, damaged_ok=False):
    """
    Yield {relative_path: path_to_read} for a backup, with the live database
    swapped for a consistent snapshot taken through SQLite's backup API.

    Zipping the live .db file directly can miss commits still sitting in the
    WAL (a checkpoint is skipped, without error, while another connection is
    reading) or catch the file mid-write. The snapshot has neither problem.
    
    A database that cannot be read stops the backup, unless `damaged_ok`: the
    copy taken before a restore has to be possible when a damaged database is
    the reason for restoring.
    """
    live_db = files.get(DB_ARCNAME)
    if live_db is None:
        yield files
        return
    
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / 'libram.db'
        try:
            _copy_database(live_db, snapshot)
        except sqlite3.Error as e:
            if not damaged_ok:
                raise ValueError(f'The database cannot be read: {e}') from e
            snapshot = live_db
        
        sources = dict(files)
        sources[DB_ARCNAME] = snapshot
        yield sources


def _zip_and_hash(zf, path, arcname):
    """Add a file to a zip, and return the hash of the very bytes that went in."""
    sha256 = hashlib.sha256()
    info = zipfile.ZipInfo.from_file(path, arcname, strict_timestamps=False)
    info.compress_type = zipfile.ZIP_DEFLATED
    with open(path, 'rb') as src, zf.open(info, 'w') as dst:
        for chunk in iter(lambda: src.read(65536), b''):
            sha256.update(chunk)
            dst.write(chunk)
    return sha256.hexdigest()


def get_file_hashes():
    """
    Calculate hashes for all backup files.
    Returns dict: {relative_path: hash}
    """
    files = get_all_backup_files()
    hashes = {}
    for rel_path, abs_path in files.items():
        hashes[rel_path] = get_file_hash(abs_path)
    return hashes



def _empty_manifest():
    return {
        'backups': [],
        'last_full_hashes': {},
        'current_chain_id': None,
        'last_backup_check': None
    }


def _write_json_atomic(path, data, **dump_kwargs):
    """Write JSON via a temp file + rename so a crash can't leave half a file."""
    path = Path(path)
    tmp_path = path.with_name(path.name + '.tmp')
    with open(tmp_path, 'w') as f:
        json.dump(data, f, **dump_kwargs)
    os.replace(tmp_path, path)


def load_manifest():
    """Load backup manifest from disk."""
    if MANIFEST_FILE.exists():
        try:
            with open(MANIFEST_FILE, 'r') as f:
                manifest = json.load(f)
            if not isinstance(manifest, dict) or not isinstance(manifest.get('backups'), list):
                raise ValueError('unexpected manifest structure')
            for key, default in _empty_manifest().items():
                manifest.setdefault(key, default)
            return manifest
        except (json.JSONDecodeError, ValueError, OSError):
            # Manifest corrupted - backup the bad file and start fresh
            try:
                shutil.copy(MANIFEST_FILE, MANIFEST_FILE.with_suffix('.json.corrupted'))
            except OSError:
                pass
    return _empty_manifest()


def save_manifest(manifest):
    """
    Save backup manifest to disk.

    Also mirrors it into every other folder that holds backups (e.g. a cloud
    folder), so the backups there can still be restored if this machine's
    copy of the manifest is lost. See recover_manifest().
    """
    ensure_backup_dir()
    _write_json_atomic(MANIFEST_FILE, manifest, indent=2)
    
    mirror_dirs = {b.get('backup_dir') for b in manifest.get('backups', [])}
    for mirror_dir in mirror_dirs:
        if not mirror_dir:
            continue
        mirror = Path(mirror_dir) / 'manifest.json'
        if mirror == MANIFEST_FILE:
            continue
        try:
            if mirror.parent.is_dir():
                _write_json_atomic(mirror, manifest, indent=2)
        except OSError:
            pass  # Mirror is best-effort


_ENTRY_TYPES = ('full', 'incremental', 'pre_restore')


def _is_backup_name(name):
    """True for a bare Libram backup file name: no folder, nothing else."""
    return isinstance(name, str) and bool(_BACKUP_NAME_RE.match(name))


def _adoptable_entry(entry, dirs):
    """A clean copy of a manifest entry read from a backup folder, or None.

    A mirrored manifest is only as trustworthy as everyone who can write to
    the folder it sits in. Until December 27, 2026 it was adopted whole,
    folder and file name included, and the retention cleanup later deleted
    whatever its old entries pointed at: an altered manifest could have a
    file anywhere on the machine removed. An entry is now kept only if it
    names a Libram backup, by name alone, that is really in one of the
    folders searched; it is recorded as living there, whatever folder the
    mirror claimed. Nothing else in the entry is carried over unchecked.
    """
    if not isinstance(entry, dict):
        return None
    filename = entry.get('filename')
    if not _is_backup_name(filename):
        return None
    if entry.get('type') not in _ENTRY_TYPES:
        return None
    chain_id = entry.get('chain_id')
    created_at = entry.get('created_at')
    if not isinstance(chain_id, str) or not chain_id or not isinstance(created_at, str):
        return None
    try:
        datetime.fromisoformat(created_at)
    except ValueError:
        return None
    for candidate in dirs:
        zip_path = candidate / filename
        if zip_path.is_file():
            file_count = entry.get('file_count')
            return {
                'filename': filename,
                'type': entry['type'],
                'chain_id': chain_id,
                'created_at': created_at,
                'file_count': file_count if isinstance(file_count, int) else 0,
                'backup_size': zip_path.stat().st_size,
                'backup_dir': str(candidate),
            }
    return None


def recover_manifest(search_dirs=()):
    """
    Rebuild the manifest when it is missing or empty but backup zips exist.

    Looks in the default backups folder plus any `search_dirs` (the custom
    backup location). Prefers a mirrored manifest.json found there; otherwise
    reconstructs the chains from the zip filenames (each full backup starts a
    chain, and the incrementals that follow it belong to that chain).

    Does nothing if the manifest already lists backups.
    Returns the number of backups recovered.
    """
    manifest = load_manifest()
    if manifest['backups']:
        return 0
    
    dirs = []
    for d in [BACKUPS_DIR, *search_dirs]:
        if not d:
            continue
        d = Path(d)
        if d.is_dir() and d not in dirs:
            dirs.append(d)
    
    # 1. A mirrored manifest written by save_manifest()
    for d in dirs:
        mirror = d / 'manifest.json'
        if mirror == MANIFEST_FILE or not mirror.exists():
            continue
        try:
            with open(mirror, 'r') as f:
                data = json.load(f)
        except (json.JSONDecodeError, ValueError, OSError):
            continue
        if not isinstance(data, dict) or not isinstance(data.get('backups'), list) or not data['backups']:
            continue
        # Keep only entries that name a real Libram backup in a folder we
        # searched, recorded where it actually is (see _adoptable_entry).
        adopted = [clean for clean in (_adoptable_entry(e, dirs) for e in data['backups'])
                   if clean is not None]
        if not adopted:
            continue  # Nothing usable listed: look at the zip files instead
        recovered = _empty_manifest()
        recovered['backups'] = adopted
        current = data.get('current_chain_id')
        if isinstance(current, str) and any(e['chain_id'] == current for e in adopted):
            recovered['current_chain_id'] = current
        recovered['last_full_hashes'] = {}  # Unknown local state: next backup is a full one
        save_manifest(recovered)
        return len(adopted)
    
    # 2. No manifest anywhere: reconstruct from the zip files themselves
    found = []
    for d in dirs:
        for zip_path in d.glob('libram_*.zip'):
            match = _BACKUP_NAME_RE.match(zip_path.name)
            if not match:
                continue
            try:
                with zipfile.ZipFile(zip_path, 'r') as zf:
                    file_count = len([n for n in zf.namelist() if n != METADATA_NAME])
            except (zipfile.BadZipFile, OSError):
                continue
            created = datetime.strptime(match.group(2), '%Y-%m-%d_%H%M%S')
            found.append((created, zip_path.name, match.group(1), zip_path, file_count))
    found.sort(key=lambda item: (item[0], item[1]))
    
    chain_id = None
    for position, (created, _name, kind, zip_path, file_count) in enumerate(found):
        # Filenames only have one-second resolution; keep same-second
        # backups in order by nudging each timestamp by its position
        created = created + timedelta(microseconds=position)
        if kind == 'full':
            chain_id = created.strftime('%Y%m%d_%H%M%S')
            backup_type, entry_chain = 'full', chain_id
        elif kind == 'pre_restore':
            backup_type, entry_chain = 'pre_restore', 'pre_restore'
        elif chain_id is None:
            continue  # Incremental with no full backup before it: unusable
        else:
            backup_type, entry_chain = 'incremental', chain_id
        manifest['backups'].append({
            'filename': zip_path.name,
            'type': backup_type,
            'chain_id': entry_chain,
            'created_at': created.isoformat(),
            'file_count': file_count,
            'backup_size': zip_path.stat().st_size,
            'backup_dir': str(zip_path.parent)
        })
    
    if manifest['backups']:
        manifest['current_chain_id'] = chain_id
        manifest['last_full_hashes'] = {}
        save_manifest(manifest)
    return len(manifest['backups'])


def generate_backup_filename(backup_type, backup_dir=None):
    """Generate unique backup filename (never one that already exists in backup_dir)."""
    timestamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
    filename = f"libram_{backup_type}_{timestamp}.zip"
    if backup_dir is not None:
        counter = 2
        while (Path(backup_dir) / filename).exists():
            filename = f"libram_{backup_type}_{timestamp}_{counter}.zip"
            counter += 1
    return filename


def validate_backup_location(backup_dir):
    """
    Validate that backup location is accessible and writable.
    Returns (success, error_message) tuple.
    """
    backup_dir = Path(backup_dir)
    
    # Check if it's a cloud folder
    cloud_indicators = ['iCloud', 'CloudDocs', 'Dropbox', 'Google Drive', 'OneDrive', 'CloudStorage']
    is_cloud = any(indicator in str(backup_dir) for indicator in cloud_indicators)
    
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        
        # Try to write a test file
        test_file = backup_dir / '.write_test'
        try:
            test_file.write_text('test')
            test_file.unlink()
        except PermissionError:
            if is_cloud:
                return False, "Cannot write to cloud folder. Please check that the cloud service is running and you're signed in."
            return False, "Permission denied. Cannot write to this location."
        except OSError as e:
            if is_cloud:
                return False, "Cloud folder not accessible. Please check your internet connection."
            return False, f"Cannot write to backup location: {e}"
        
        return True, None
        
    except PermissionError:
        if is_cloud:
            return False, "Cannot access cloud folder. Please check that the cloud service is running and you're signed in."
        return False, "Permission denied. Cannot access this location."
    except OSError as e:
        if is_cloud:
            return False, "Cloud folder not accessible. Please check your internet connection."
        return False, f"Cannot access backup location: {e}"



def _same_folder(a, b):
    return os.path.realpath(a) == os.path.realpath(b)


def _path_of(entry):
    return Path(entry.get('backup_dir') or BACKUPS_DIR) / entry['filename']


def _chain_entries(manifest, chain_id):
    """A chain's entries in order, or [] if it has no full backup."""
    entries = [b for b in manifest['backups'] if chain_id and b.get('chain_id') == chain_id]
    fulls = [b for b in entries if b['type'] == 'full']
    return fulls[-1:] and fulls[-1:] + sorted((b for b in entries if b['type'] == 'incremental'),
                                              key=lambda b: b['created_at'])


def _chain_problems(entries, thorough=False):
    """
    What keeps a chain from being restored to its end; [] if nothing.
    
    Normally each zip's index is read, which will do before adding to a chain.
    `thorough` reads every byte, before deleting what this chain replaces.
    """
    if not entries:
        return ['no full backup']
    problems = []
    for entry in entries:
        path = _path_of(entry)
        try:
            if thorough:
                check_backup_file(path)
            with zipfile.ZipFile(path) as zf:
                if entry['type'] == 'full' and DB_ARCNAME not in zf.namelist():
                    problems.append(f'{path.name}: no database in it')
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            problems.append(f'{path.name}: {type(e).__name__}')
    return problems


def _chain_is_broken(manifest, backup_dir):
    """
    Can nothing more be added to the current chain? So when a file of it is
    missing or unreadable, or it is in another folder than the one now used.
    """
    chain = _chain_entries(manifest, manifest['current_chain_id'])
    if not chain or not _same_folder(Path(chain[0].get('backup_dir') or BACKUPS_DIR), backup_dir):
        return True
    problems = _chain_problems(chain)
    if problems:
        print(f"[Backup] The current set is not complete ({'; '.join(problems)})")
    return bool(problems)


@_serialized
def create_backup(backup_dir=None, db=None):
    """
    Create a backup, automatically deciding between full and incremental.
    
    Full when there is no chain to add to, when nothing more can be added to
    it (see _chain_is_broken), or when it is a week old. Otherwise incremental:
    only the files that changed.
    
    Args:
        backup_dir: Optional custom backup directory (for cloud folders)
        db: Optional database instance for checkpointing
    
    Returns:
        dict with backup info, or None if no changes (for incremental)
    """
    manifest = load_manifest()
    backup_dir = Path(backup_dir) if backup_dir else BACKUPS_DIR
    
    if not manifest['last_full_hashes'] or _chain_is_broken(manifest, backup_dir):
        return create_full_backup(backup_dir, db)
    
    # Calendar days since the chain began
    began = _chain_entries(manifest, manifest['current_chain_id'])[0]['created_at']
    if (datetime.now().date() - datetime.fromisoformat(began).date()).days >= 7:
        return create_full_backup(backup_dir, db)
    return create_incremental_backup(backup_dir, db)


def create_full_backup(backup_dir=None, db=None):
    """
    Create a full backup of all data.
    
    Args:
        backup_dir: Optional custom backup directory
        db: Optional database instance for checkpointing
    
    Returns:
        dict with backup info or raises exception
    """
    if backup_dir is None:
        backup_dir = BACKUPS_DIR
    else:
        backup_dir = Path(backup_dir)
    
    # Validate location before starting
    valid, error = validate_backup_location(backup_dir)
    if not valid:
        raise ValueError(error)
    
    # Checkpoint WAL to ensure all data is in main db file
    if db:
        db.checkpoint()
    
    files = get_all_backup_files()
    if not files:
        raise ValueError("No files to backup")
    
    filename = generate_backup_filename('full', backup_dir)
    backup_path = backup_dir / filename
    
    # Calculate hashes and create zip
    hashes = {}
    total_size = 0
    
    try:
        with _consistent_sources(files) as sources:
            with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for rel_path, src_path in sources.items():
                    hashes[rel_path] = _zip_and_hash(zf, src_path, rel_path)
                    total_size += src_path.stat().st_size
    except OSError as e:
        if backup_path.exists():
            backup_path.unlink()
        raise ValueError(f"Failed to create backup: {e}")
    
    # Verify backup
    verify_backup(backup_path)
    
    # Update manifest
    manifest = load_manifest()
    chain_id = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    backup_info = {
        'filename': filename,
        'type': 'full',
        'chain_id': chain_id,
        'created_at': datetime.now().isoformat(),
        'file_count': len(files),
        'original_size': total_size,
        'backup_size': backup_path.stat().st_size,
        'backup_dir': str(backup_dir)
    }
    
    manifest['backups'].append(backup_info)
    manifest['last_full_hashes'] = hashes
    manifest['current_chain_id'] = chain_id
    save_manifest(manifest)
    
    return backup_info


def create_incremental_backup(backup_dir=None, db=None):
    """
    Create an incremental backup (only changed files since last backup).
    
    Args:
        backup_dir: Optional custom backup directory
        db: Optional database instance for checkpointing
    
    Returns:
        dict with backup info, or None if no changes
    """
    manifest = load_manifest()
    
    if not manifest['last_full_hashes']:
        return create_full_backup(backup_dir, db)
    
    if backup_dir is None:
        backup_dir = BACKUPS_DIR
    else:
        backup_dir = Path(backup_dir)
    
    # Validate location
    valid, error = validate_backup_location(backup_dir)
    if not valid:
        raise ValueError(error)
    
    # Checkpoint WAL
    if db:
        db.checkpoint()
    
    # Note: despite the name, last_full_hashes is the state as of the most
    # recent backup in the chain (full or incremental).
    previous_hashes = manifest['last_full_hashes']
    files = get_all_backup_files()
    
    with _consistent_sources(files) as sources:
        # Hash exactly what would be written, so hashes and contents agree
        current_hashes = {rel: get_file_hash(src) for rel, src in sources.items()}
        
        changed_files = {
            rel: src for rel, src in sources.items()
            if previous_hashes.get(rel) != current_hashes[rel]
        }
        deleted_files = [p for p in previous_hashes if p not in current_hashes]
        
        if not changed_files and not deleted_files:
            return None  # No changes
        
        filename = generate_backup_filename('incr', backup_dir)
        backup_path = backup_dir / filename
        total_size = 0
        
        try:
            with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zf:
                for rel_path, src_path in changed_files.items():
                    current_hashes[rel_path] = _zip_and_hash(zf, src_path, rel_path)
                    total_size += src_path.stat().st_size
                
                # Include metadata about deleted files
                if deleted_files:
                    metadata = {'deleted_files': deleted_files}
                    zf.writestr(METADATA_NAME, json.dumps(metadata))
        except OSError as e:
            if backup_path.exists():
                backup_path.unlink()
            raise ValueError(f"Failed to create backup: {e}")
    
    # Verify backup
    verify_backup(backup_path)
    
    # Update manifest
    backup_info = {
        'filename': filename,
        'type': 'incremental',
        'chain_id': manifest['current_chain_id'],
        'created_at': datetime.now().isoformat(),
        'file_count': len(changed_files),
        'deleted_count': len(deleted_files),
        'original_size': total_size,
        'backup_size': backup_path.stat().st_size,
        'backup_dir': str(backup_dir)
    }
    
    manifest['backups'].append(backup_info)
    manifest['last_full_hashes'] = current_hashes
    save_manifest(manifest)
    
    return backup_info


def check_backup_file(backup_path):
    """
    Raise ValueError if a backup is damaged. Never changes it.
    
    Reads every byte, and opens the database if there is one in it: the zip's
    own checks only prove that it holds what was written, not that what was
    written was any good.
    """
    name = Path(backup_path).name
    try:
        with zipfile.ZipFile(backup_path, 'r') as zf:
            bad_file = zf.testzip()
            if bad_file:
                raise ValueError(f'{bad_file} in it is corrupted')
            if DB_ARCNAME in zf.namelist():
                with tempfile.TemporaryDirectory() as tmp:
                    _check_database(zf.extract(DB_ARCNAME, tmp))
    except zipfile.BadZipFile as e:
        raise ValueError(f'The backup {name} is no good: {e}') from e
    except ValueError as e:
        raise ValueError(f'The backup {name} is no good: {e}') from e


def verify_backup(backup_path):
    """Check a backup just written, and discard it if it is no good. Only for
    the code that wrote it; anything else uses check_backup_file."""
    try:
        check_backup_file(backup_path)
    except ValueError:
        os.remove(backup_path)
        raise


def list_backups():
    """
    List all available backups with details.
    Returns list sorted by date (newest first).
    """
    manifest = load_manifest()
    backups = []
    
    for backup in manifest['backups']:
        backup_dir = Path(backup.get('backup_dir') or BACKUPS_DIR)
        backup_path = backup_dir / backup['filename']
        
        if backup_path.exists():
            backups.append({
                'filename': backup['filename'],
                'type': backup['type'],
                'chain_id': backup['chain_id'],
                'created_at': backup['created_at'],
                'file_count': backup['file_count'],
                'backup_size': backup['backup_size'],
                'backup_size_formatted': format_size(backup['backup_size']),
                'path': str(backup_path),
                'backup_dir': str(backup_dir)
            })
    
    backups.sort(key=lambda x: x['created_at'], reverse=True)
    return backups



def _format_restore_time(created_at):
    created = datetime.fromisoformat(created_at)
    return created.strftime('%b %d, %Y at %I:%M %p').replace(' 0', ' ')


def get_restore_points():
    """
    Get available restore points.
    
    ALL backups are valid restore points:
    - Full backups restore directly
    - Incremental backups restore by applying chain (full + incrementals)
    - Pre-restore backups are also valid restore points
    
    An incremental is only offered if the full backup and every incremental
    before it are still on disk; a chain with a missing link stops there.
    
    Returns list of restore points with display info.
    """
    manifest = load_manifest()
    
    def path_of(backup):
        return Path(backup.get('backup_dir') or BACKUPS_DIR) / backup['filename']
    
    # Group by chain
    chains = {}
    restore_points = []
    for backup in manifest['backups']:
        if backup['type'] == 'pre_restore':
            # Safety backups are standalone restore points
            backup_path = path_of(backup)
            if backup_path.exists():
                restore_points.append({
                    'id': f"pre_restore_{backup['filename']}",
                    'filename': backup['filename'],
                    'display_name': f"{_format_restore_time(backup['created_at'])} (Safety backup)",
                    'created_at': backup['created_at'],
                    'type': 'pre_restore',
                    'is_safety': True,
                    'chain_id': 'pre_restore',
                    'dependent_count': 0,
                    'files_needed': [str(backup_path)]
                })
            continue
        
        chain = chains.setdefault(backup['chain_id'], {'full': None, 'incrementals': []})
        if backup['type'] == 'full':
            chain['full'] = backup
        else:
            chain['incrementals'].append(backup)
    
    for chain_id, chain in chains.items():
        full_backup = chain['full']
        if not full_backup:
            continue  # Skip orphaned incrementals
        
        full_path = path_of(full_backup)
        if not full_path.exists():
            continue  # Nothing in this chain can be restored without its full backup
        
        # Sort incrementals by date
        chain['incrementals'].sort(key=lambda x: x['created_at'])
        
        restore_points.append({
            'id': f"{chain_id}_full",
            'filename': full_backup['filename'],
            'display_name': _format_restore_time(full_backup['created_at']),
            'created_at': full_backup['created_at'],
            'type': 'full',
            'is_safety': False,
            'chain_id': chain_id,
            'dependent_count': len(chain['incrementals']),
            'files_needed': [str(full_path)]
        })
        
        # Each incremental is also a restore point, as long as the chain
        # leading up to it is unbroken
        files_needed = [str(full_path)]
        for i, incr in enumerate(chain['incrementals']):
            incr_path = path_of(incr)
            if not incr_path.exists():
                break  # Later incrementals depend on this one
            files_needed = files_needed + [str(incr_path)]
            
            restore_points.append({
                'id': f"{chain_id}_incr_{i}",
                'filename': incr['filename'],
                'display_name': _format_restore_time(incr['created_at']),
                'created_at': incr['created_at'],
                'type': 'incremental',
                'is_safety': False,
                'chain_id': chain_id,
                'dependent_count': 0,
                'files_needed': files_needed.copy()
            })
    
    restore_points.sort(key=lambda x: x['created_at'], reverse=True)
    return restore_points


def create_pre_restore_backup():
    """Create a backup of current state before restore (safety net)."""
    ensure_backup_dir()
    
    files = get_all_backup_files()
    if not files:
        return None
    
    # A damaged database is a reason to restore, not a reason to refuse
    filename = generate_backup_filename('pre_restore', BACKUPS_DIR)
    backup_path = BACKUPS_DIR / filename
    
    with _consistent_sources(files, damaged_ok=True) as sources:
        with zipfile.ZipFile(backup_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for rel_path, src_path in sources.items():
                _zip_and_hash(zf, src_path, rel_path)
    with zipfile.ZipFile(backup_path) as zf:
        if zf.testzip():
            raise ValueError('The safety copy could not be made. Nothing was restored.')
    
    # Add to manifest
    manifest = load_manifest()
    manifest['backups'].append({
        'filename': filename,
        'type': 'pre_restore',
        'chain_id': 'pre_restore',
        'created_at': datetime.now().isoformat(),
        'file_count': len(files),
        'backup_size': backup_path.stat().st_size,
        'backup_dir': str(BACKUPS_DIR)
    })
    save_manifest(manifest)
    
    return str(backup_path)


def _checked_deletions(backup_path, zf, staging_root):
    """
    An incremental's list of deleted files, as paths inside the staging folder.
    
    Anyone who can write to the backup folder can write such a list. Libram
    never writes one that names anything outside, so a backup with one is
    damaged or has been altered, and is refused whole.
    """
    if METADATA_NAME not in zf.namelist():
        return []
    refusal = ValueError(f'The backup {Path(backup_path).name} is damaged or has been altered. '
                         'Nothing was restored.')
    try:
        listed = json.loads(zf.read(METADATA_NAME)).get('deleted_files', [])
    except (ValueError, AttributeError) as e:
        raise refusal from e
    if not isinstance(listed, list):
        raise refusal
    checked = []
    for name in listed:
        if not isinstance(name, str) or not name or '\0' in name:
            raise refusal
        path = (staging_root / name).resolve()
        if staging_root not in path.parents:
            raise refusal
        checked.append(path)
    return checked


def _stage_backup_chain(backup_paths, staging_path):
    """
    Rebuild the state captured by a restore point inside `staging_path`.

    Archives are applied oldest first. An incremental's deletion list is
    applied BEFORE its own files are extracted: the list names files that
    were gone when that incremental was made, while the files inside it are
    ones that existed at that moment. Doing it in this order means a file
    deleted in one incremental and added back in a later one survives.
    """
    staging_root = staging_path.resolve()
    
    for backup_path in backup_paths:
        with zipfile.ZipFile(backup_path, 'r') as zf:
            for staged_file in _checked_deletions(backup_path, zf, staging_root):
                if staged_file.is_file():
                    staged_file.unlink()
            for name in zf.namelist():
                if name != METADATA_NAME:
                    zf.extract(name, staging_path)


def _replace_file(staged_file, target):
    """Replace `target` with `staged_file` without ever leaving it missing."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_target = target.with_name(target.name + '.restoring')
    shutil.copy2(staged_file, tmp_target)
    os.replace(tmp_target, target)


# ----------------------------------------------------------------------------
# A restore is all or nothing. What it replaces is moved aside, not deleted,
# until everything new is in place, and a journal says how far it got: an error
# is undone on the spot, and a crash at the next start. All of it happens in
# data/.restore: `staged` (what is coming), `previous` (what was here) and
# `journal.json`.
# ----------------------------------------------------------------------------

def _restore_dir():
    return DATA_DIR / '.restore'


def _replaced_folders():
    """What a restore replaces besides the database: {name in the backup: folder}."""
    return {'covers': COVERS_DIR, 'user_backgrounds': USER_BG_DIR}


def _move(source, target):
    """Move a file or folder. `target` is there only once it is all there, even
    between two disks."""
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(source, target)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        part = target.with_name(target.name + '.part')
        _remove(part)
        if source.is_dir():
            shutil.copytree(source, part)
        else:
            shutil.copy2(source, part)
        os.replace(part, target)
        _remove(source)


def _remove(path):
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif os.path.lexists(path):
        path.unlink()


def _put_database(source, live):
    """Make the database `live` say what `source` says, in one step."""
    try:
        if live.exists():
            _check_database(live)
    except ValueError:
        # Too damaged for SQLite to write to: a new file in its place
        for suffix in ('-wal', '-shm'):
            _remove(Path(str(live) + suffix))
        _replace_file(source, live)
        return
    live.parent.mkdir(parents=True, exist_ok=True)
    _copy_database(source, live)


def _undo_restore(journal):
    """Put everything back as it was. Safe to repeat: each step either has
    happened or has not."""
    previous = _restore_dir() / 'previous'
    folders = _replaced_folders()
    for name, had in journal['folders'].items():
        live, saved = folders[name], previous / name
        for child in list(live.iterdir()) if live.is_dir() else []:
            if child.name not in had or os.path.lexists(saved / child.name):
                _remove(child)  # the restore brought it
        for child in list(saved.iterdir()) if saved.is_dir() else []:
            if not child.name.endswith('.part'):
                _move(child, live / child.name)
    if (previous / '.secret_key').exists():
        _replace_file(previous / '.secret_key', DATA_DIR / '.secret_key')
    if (previous / 'libram.db').exists():
        # The one the restore was for, whichever Libram is started on now
        _put_database(previous / 'libram.db', Path(journal['database']))


def recover_interrupted_restore():
    """
    Settle a restore that a crash or a power cut stopped. Called as Libram
    starts, before the database is opened. Returns True if there was one.
    """
    folder = _restore_dir()
    journal_file = folder / 'journal.json'
    if not journal_file.exists():
        _remove(folder)  # stopped before anything was replaced
        return False
    try:
        journal = json.loads(journal_file.read_text())
        if journal['state'] != 'done':
            _undo_restore(journal)
            print('[Backup] A restore was interrupted. Everything is as it was before it.')
        _tidy_after_restore()
    except Exception as e:
        raise RuntimeError(f'A restore was interrupted and could not be undone: {e}. What was '
                           f'there before is in {folder / "previous"}, and in the newest '
                           f'libram_pre_restore backup in {BACKUPS_DIR}.') from e
    return True


def _tidy_after_restore():
    """The journal goes last, so that a stop here is taken up again here."""
    folder = _restore_dir()
    _remove(folder / 'staged')
    _remove(folder / 'previous')
    _remove(folder / 'journal.json')
    _remove(folder)


def wait_for_restore(timeout=120):
    """
    Hold on while a restore is replacing things. Requests that save something
    call this first: what they saved would be neither in the restored data nor
    in the safety copy.
    """
    _no_restore.wait(timeout)


@_serialized
def restore_immediate(restore_point_id):
    """
    Restore from a backup, without restarting. A safety copy is made first.
    
    Args:
        restore_point_id: The ID of the restore point to restore from
        
    Returns:
        dict with restore info
        
    Raises:
        ValueError: if it could not be done. Everything is then as it was.
    """
    recover_interrupted_restore()
    point = next((p for p in get_restore_points() if p['id'] == restore_point_id), None)
    if not point:
        raise ValueError(f"Restore point not found: {restore_point_id}")
    
    missing = [Path(p).name for p in point['files_needed'] if not Path(p).exists()]
    if missing:
        raise ValueError(f"Backup file missing: {', '.join(missing)}")
    
    folder = _restore_dir()
    staged, previous = folder / 'staged', folder / 'previous'
    _no_restore.clear()
    try:
        # Rebuild the backed-up state, and look at it, before touching anything
        try:
            staged.mkdir(parents=True)
            _stage_backup_chain(point['files_needed'], staged)
            if not (staged / DB_ARCNAME).is_file():
                raise ValueError('That backup has no database in it. Nothing was restored.')
            _check_database(staged / DB_ARCNAME)
            
            before = db_fingerprint()
            create_pre_restore_backup()
            
            previous.mkdir()
            live_db = _db_path()
            if live_db.exists():
                try:
                    _copy_database(live_db, previous / 'libram.db')
                except sqlite3.Error:
                    shutil.copy2(live_db, previous / 'libram.db')
            if (DATA_DIR / '.secret_key').exists():
                shutil.copy2(DATA_DIR / '.secret_key', previous / '.secret_key')
            if db_fingerprint() != before:
                raise ValueError('Something was saved just as the restore began. '
                                 'Nothing was restored; please try again.')
            
            # Covers are always replaced, even when the backup holds none, so that
            # nothing newer lingers. Backgrounds only if it has some: backups made
            # before those were added leave the folder alone.
            folders = {name: live for name, live in _replaced_folders().items()
                       if name == 'covers' or (staged / name).is_dir()}
            journal = {'state': 'replacing',
                       'database': str(live_db.resolve()),
                       'folders': {name: sorted(os.listdir(live)) if live.is_dir() else []
                                   for name, live in folders.items()}}
            _write_json_atomic(folder / 'journal.json', journal)
        except Exception:
            _remove(folder)
            raise
        
        try:
            for name, live in folders.items():
                live.mkdir(parents=True, exist_ok=True)
                for child in list(live.iterdir()):
                    _move(child, previous / name / child.name)
                for child in list((staged / name).iterdir()) if (staged / name).is_dir() else []:
                    _move(child, live / child.name)
            if (staged / 'data' / '.secret_key').is_file():
                _replace_file(staged / 'data' / '.secret_key', DATA_DIR / '.secret_key')
            _put_database(staged / DB_ARCNAME, live_db)
            _write_json_atomic(folder / 'journal.json', {**journal, 'state': 'done'})
        except Exception as e:
            try:
                _undo_restore(journal)
                _tidy_after_restore()
            except Exception as stuck:
                raise RuntimeError(f'The restore failed ({e}) and could not be undone ({stuck}). '
                                   'Restart Libram before doing anything else: it will try again.') from e
            raise ValueError(f'The restore failed, and everything is as it was: {e}') from e
        
        try:
            _tidy_after_restore()
        except OSError as e:
            print(f'[Backup] Restored, but tidying up is left for the next start: {e}')
    finally:
        _no_restore.set()
    
    return {
        'restored_at': datetime.now().isoformat(),
        'restored_from': point['display_name'],
        'restore_point_id': restore_point_id
    }


def _newest_working_chain(chains):
    """The id of the newest chain that restores to its end, or None. Every byte
    is read: this decides what may be deleted."""
    for chain_id in sorted((c for c in chains if chains[c]['full']),
                           key=lambda c: chains[c]['full']['created_at'], reverse=True):
        chain = chains[chain_id]
        if not _chain_problems([chain['full'], *chain['incrementals']], thorough=True):
            return chain_id
    return None


@_serialized
def cleanup_old_backups(retention, custom_location=None):
    """
    Delete backups older than the retention period.
    
    Retention periods:
    - '1_month': 30 days
    - '6_months': 180 days  
    - '1_year': 365 days
    - 'forever': no deletion
    
    Rules:
    - Delete entire chains, when the newest backup in one exceeds retention
    - ... and only when a newer chain has just been read through and works
    - Safety (pre-restore) backups older than the retention period are deleted
    """
    if retention == 'forever':
        return
    
    retention_days = {
        '1_month': 30,
        '6_months': 180,
        '1_year': 365
    }.get(retention)
    
    if not retention_days:
        return
    
    manifest = load_manifest()
    backup_dir = Path(custom_location) if custom_location else BACKUPS_DIR
    
    cutoff_date = (datetime.now() - timedelta(days=retention_days)).isoformat()
    
    # Group backups by chain
    chains = {}
    safety_backups = []
    for backup in manifest['backups']:
        if backup['type'] == 'pre_restore':
            safety_backups.append(backup)
            continue
        chain_id = backup.get('chain_id')
        if chain_id:
            if chain_id not in chains:
                chains[chain_id] = {'full': None, 'incrementals': []}
            if backup['type'] == 'full':
                chains[chain_id]['full'] = backup
            else:
                chains[chain_id]['incrementals'].append(backup)
    
    sorted_chain_ids = sorted(chains.keys(), 
                              key=lambda cid: chains[cid]['full']['created_at'] if chains[cid]['full'] else '')
    
    chains_to_delete = []
    manifest_changed = False
    
    # The newest chain is always kept, whatever its age
    for chain_id in sorted_chain_ids[:-1]:
        chain = chains[chain_id]
        if not chain['full']:
            continue
        
        all_in_chain = [chain['full']] + chain['incrementals']
        newest_date = max(b['created_at'] for b in all_in_chain)
        
        if newest_date < cutoff_date:
            chains_to_delete.append(chain_id)
    
    old_safety = [b for b in safety_backups if b['created_at'] < cutoff_date]
    if not chains_to_delete and not old_safety:
        return
    
    # Being the newest is not enough: with a file of it gone, it would let the
    # last good chain be deleted
    working = _newest_working_chain(chains)
    if working is None:
        print('[Backup] No backup could be read through, so no old one was removed')
        return
    newer = sorted_chain_ids[:sorted_chain_ids.index(working)]
    
    for chain_id in [c for c in chains_to_delete if c in newer]:
        chain = chains[chain_id]
        
        for incr in chain['incrementals']:
            incr_path = Path(incr.get('backup_dir') or backup_dir) / incr['filename']
            if _is_backup_name(incr['filename']) and incr_path.exists():
                incr_path.unlink()
            if incr in manifest['backups']:
                manifest['backups'].remove(incr)
        
        if chain['full']:
            full_path = Path(chain['full'].get('backup_dir') or backup_dir) / chain['full']['filename']
            if _is_backup_name(chain['full']['filename']) and full_path.exists():
                full_path.unlink()
            if chain['full'] in manifest['backups']:
                manifest['backups'].remove(chain['full'])
        manifest_changed = True
    
    # Clean up old safety backups
    for backup in old_safety:
        backup_path = Path(backup.get('backup_dir') or backup_dir) / backup['filename']
        if _is_backup_name(backup['filename']) and backup_path.exists():
            backup_path.unlink()
        if backup in manifest['backups']:
            manifest['backups'].remove(backup)
            manifest_changed = True
    
    if manifest_changed:
        save_manifest(manifest)


# ============================================================================
# BACKUP STATE (external file to avoid database modification issues)
# ============================================================================

def _get_backup_state_file():
    """Get path to backup state file (stored outside the database)."""
    return DATA_DIR / '.backup_state.json'


def _read_backup_state():
    """Read backup state from external JSON file."""
    state_file = _get_backup_state_file()
    if state_file.exists():
        try:
            with open(state_file, 'r') as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _write_backup_state(state):
    """Write backup state to external JSON file."""
    state_file = _get_backup_state_file()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(state_file, state)


def db_fingerprint():
    """
    A hash of what the database says, to tell whether anything has changed.
    
    Not of the file's bytes, and without the modified_at columns: trying a
    colour and going back to the old one, or choosing the one already in use,
    moves a timestamp and nothing else, and used to make a backup each time.
    
    If the contents cannot be read, the hash is of the file, which will look
    changed: when in doubt, make the backup.
    """
    db_path = _db_path()
    if not db_path.exists():
        return None
    try:
        with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
            conn.execute('BEGIN')  # one moment for all the tables
            sha256 = hashlib.sha256()
            tables = conn.execute("""SELECT name, sql FROM sqlite_master
                                     WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                                     ORDER BY name""").fetchall()
            for name, sql in tables:
                sha256.update(repr((name, sql)).encode())
                columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')
                           if row[1] != 'modified_at']
                listed = ', '.join(f'"{column}"' for column in columns)
                # In an order of their own, not the order they were written in
                rows = sorted(repr(row) for row in conn.execute(f'SELECT {listed} FROM "{name}"'))
                for row in rows:
                    sha256.update(row.encode())
            return sha256.hexdigest()
    except sqlite3.Error:
        return get_file_hash(db_path)


def record_backup_state(fingerprint):
    """
    Note what the database said when it was last backed up, and when that was
    checked, so that later checks can tell whether anything has changed.
    
    Take the fingerprint BEFORE making the backup. Something saved while the
    backup is being made may not be in it; this way it still counts as a
    change next time.
    """
    _write_backup_state({
        'last_backup_hash': fingerprint,
        'last_backup_check': datetime.now().isoformat()
    })


def record_backup_error(message):
    """
    Remember that something went wrong with an automatic backup. It runs as you
    log out or as Libram stops, with nobody there to tell, so it is shown at the
    next login, until a backup succeeds. Kept with the state, not in the
    database: a write there would be a change to back up.
    """
    print(f'[Backup] {message}')
    try:
        _write_backup_state({**_read_backup_state(), 'error': {
            'message': str(message), 'at': datetime.now().isoformat()}})
    except OSError as e:
        print(f'[Backup] That could not be noted either: {e}')


def get_backup_error():
    """What went wrong last, as {'message', 'when'}, or None."""
    error = _read_backup_state().get('error')
    if not isinstance(error, dict):
        return None
    try:
        when = _format_restore_time(error.get('at'))
    except (TypeError, ValueError):
        when = ''
    return {'message': error.get('message', ''), 'when': when}


@_serialized
def check_and_run_auto_backup(db, backup_dir=None):
    """
    Check if auto-backup is due and create one if needed.
    Called from logout route after WAL checkpoint.
    
    Frequencies:
    - 'startup': backup every session (if data changed)
    - 'daily': backup once per calendar day (if data changed)
    - 'weekly': backup once per calendar week (if data changed)
    - 'manual': never auto-backup
    
    Returns:
        dict with backup info, None if no backup needed, or raises exception
    """
    frequency = db.get_setting('backup_frequency', 'daily')
    if frequency == 'manual':
        return None
    
    state = _read_backup_state()
    
    # Check if backup is due based on frequency FIRST
    backup_due = False
    last_check = state.get('last_backup_check')
    
    if frequency == 'startup':
        backup_due = True
    elif not last_check:
        backup_due = True
    else:
        try:
            last_check_date = datetime.fromisoformat(last_check).date()
            today = datetime.now().date()
            
            if frequency == 'daily':
                backup_due = today > last_check_date
            elif frequency == 'weekly':
                backup_due = (today - last_check_date).days >= 7
        except ValueError:
            backup_due = True
    
    if not backup_due:
        return None
    
    # Backup is due - now check if anything actually changed
    current = db_fingerprint()
    if current is None:
        return None
    
    if backup_dir is None:
        backup_dir = get_backup_dir(db)
    
    if current == state.get('last_backup_hash') and not _chain_is_broken(load_manifest(), backup_dir):
        # No changes, and the backups are all there - just record that we checked
        record_backup_state(current)
        return None
    
    # Data changed and backup is due - create backup
    result = create_backup(backup_dir, db)
    
    # Also when create_backup found no file-level changes (a manual backup had
    # them already), so the check isn't repeated at every logout. Before the
    # clean-up: that cannot undo or fail the backup.
    record_backup_state(current)
    
    if result:
        retention = db.get_setting('backup_retention', '6_months')
        if retention != 'forever':
            custom_loc = db.get_setting('backup_location', '')
            try:
                cleanup_old_backups(retention, custom_loc if custom_loc else None)
            except Exception as e:
                record_backup_error(f'The backup was made, but old ones could not be cleared away: {e}')
    
    return result


def get_backup_status():
    """
    Get current backup status for display.
    
    Returns dict with status info.
    """
    manifest = load_manifest()
    backups = [b for b in manifest['backups'] if b['type'] in ('full', 'incremental')]
    
    if not backups:
        return {
            'has_backups': False,
            'last_backup': None,
            'last_backup_display': 'Never',
            'backup_count': 0
        }
    
    last = max(backups, key=lambda x: x['created_at'])
    last_datetime = datetime.fromisoformat(last['created_at'])
    last_date = last_datetime.date()
    
    now = datetime.now()
    today = now.date()
    yesterday = today - timedelta(days=1)
    
    time_str = last_datetime.strftime('%I:%M %p').lstrip('0')
    
    if last_date == today:
        diff_seconds = (now - last_datetime).total_seconds()
        if diff_seconds < 60:
            display = "Just now"
        elif diff_seconds < 3600:
            minutes = int(diff_seconds // 60)
            display = f"{minutes} minute{'s' if minutes != 1 else ''} ago"
        else:
            display = f"Today at {time_str}"
    elif last_date == yesterday:
        display = f"Yesterday at {time_str}"
    else:
        days_ago = (today - last_date).days
        if days_ago < 7:
            display = f"{days_ago} days ago"
        else:
            display = last_datetime.strftime('%B %d, %Y')
    
    return {
        'has_backups': True,
        'last_backup': last['created_at'],
        'last_backup_display': display,
        'last_backup_type': last['type'],
        'backup_count': len(backups)
    }


def detect_cloud_folders():
    """
    Detect available cloud sync folders.
    Returns list of {name, path} dicts.
    """
    home = Path.home()
    cloud_folders = []
    
    # iCloud Drive
    icloud = home / 'Library' / 'Mobile Documents' / 'com~apple~CloudDocs'
    if icloud.exists():
        cloud_folders.append({
            'name': 'iCloud Drive',
            'path': str(icloud / 'Libram Backups')
        })
    
    # Dropbox
    dropbox = home / 'Dropbox'
    if dropbox.exists():
        cloud_folders.append({
            'name': 'Dropbox',
            'path': str(dropbox / 'Apps' / 'Libram Backups')
        })
    
    # Google Drive (new location)
    google_drive_new = home / 'Library' / 'CloudStorage'
    if google_drive_new.exists():
        for folder in google_drive_new.iterdir():
            if folder.name.startswith('GoogleDrive'):
                cloud_folders.append({
                    'name': 'Google Drive',
                    'path': str(folder / 'My Drive' / 'Libram Backups')
                })
                break
    
    # Google Drive (old location)
    google_drive_old = home / 'Google Drive'
    if google_drive_old.exists() and not any(c['name'] == 'Google Drive' for c in cloud_folders):
        cloud_folders.append({
            'name': 'Google Drive',
            'path': str(google_drive_old / 'Libram Backups')
        })
    
    # OneDrive
    onedrive = home / 'OneDrive'
    if onedrive.exists():
        cloud_folders.append({
            'name': 'OneDrive',
            'path': str(onedrive / 'Libram Backups')
        })
    
    return cloud_folders


def format_size(size_bytes: int) -> str:
    """Format file size in human-readable format."""
    if size_bytes < 1024:
        return f'{size_bytes} B'
    elif size_bytes < 1024 * 1024:
        return f'{size_bytes / 1024:.1f} KB'
    else:
        return f'{size_bytes / (1024 * 1024):.1f} MB'


def get_backup_location_setting(db):
    """Get current backup location from database settings."""
    if db:
        return db.get_setting('backup_location', '')
    return ''


def get_backup_dir(db=None):
    """Get the current backup directory (custom or default)."""
    if db:
        custom_location = db.get_setting('backup_location', '')
        if custom_location:
            return Path(custom_location)
    return BACKUPS_DIR
