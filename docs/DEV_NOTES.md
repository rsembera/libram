# Development Notes

Patterns, gotchas, and lessons learned during Libram development. Reference for future maintenance and for applying these patterns to other projects.

---

## Real Data and the Tests

Libram keeps its reading log in the folder the code is in, so a checkout that is used is also a checkout with real records in it. On December 29, 2026 a test's clean-up line in EdgeCase was given an empty path, which means the current folder, and deleted a live folder. The rules here since:

- **Work in a separate clone.** The live folder is only ever updated with git, after a backup. No tests, scripts or edits there.
- **The tests refuse to start beside real data.** `testguard.py` looks for `data/libram.db`, `data/.secret_key`, `backups/`, `covers/`, uploaded backgrounds and `docs/private/`. Every `test_*.py` imports it before anything of Libram's, so running one directly is covered too, and `conftest.py` does the same for pytest. A test checks that none forgets.
- **Everything the tests write is in one temporary folder**, removed at the end, and they run from inside it.
- **`LIBRAM_HOME` moves all of Libram's data** (database, key, covers, backups, backgrounds) to another folder; `core/paths.py` is the one place those paths are worked out. Use it to try the app out: `LIBRAM_HOME=/tmp/try LIBRAM_PORT=8197 ./venv/bin/python main.py`. `LIBRAM_DB_PATH` moves only the database.
- **An empty path counts as not set, and a relative one is refused.**
- **The covers clean-up at startup** (`cleanup_orphaned_covers()`) works only on the database that belongs to that covers folder, and never when it has no books. Started on another database it used to delete every cover.

On the Mac, `~/.config/libram-dev/run-tests.sh` runs the tests with macOS refusing writes to the rest of the home folder.

---

## Pages Per Month — Proportional Attribution

**What it does:** The "Pages Per Month" chart distributes each book's pages across the calendar months its reading spanned, weighted by how many days fell in each month. A book read June 27 → July 12 (4 days in June, 12 in July) splits its pages 25% / 75%.

**Deliberate asymmetry with "Books Per Month":** Books Per Month counts each book once, in its *finish* month. Pages Per Month *spreads* pages across the span. This is intentional — don't "fix" it to match. A 900-page book finished in July shouldn't make July look like a 900-page month if most of it was read in June.

**Pauses:** Days inside a dated pause get no pages: a book read in June, paused all July and finished in August gives July nothing. The older `days_paused` count still can't be used here, because it says how many days, not which.

**In-progress books are excluded:** A book with no `date_finished` has an unknown final page count, so there's nothing reliable to attribute yet. DNF books contribute `pages_completed` over their begun→finished window.

**Where the logic lives:** `distribute_pages_across_months(begun, finished, pages)` in `core/database.py` is a pure function (no DB, no `self`) so it's directly unit-testable — see `test_pages_per_month.py`. `get_pages_per_month()` is thin glue: build 12 month buckets, run every finished/DNF book through the helper, drop contributions outside the window.

---

## Pauses: Which Days Count

The day of a pause is a day off; the day of the return is a day of reading. So a pause from the 11th to the 21st is 10 days off, `(to - from).days`, and one that ends the day it began is no pause at all: `_close_pause()` deletes it, which makes Pause pressed by accident harmless. Pausing again on the day of a return reopens the same pause.

Pause dates are ISO text rather than local-midnight timestamps, so day arithmetic on them never meets a clock change.

---

## Titles That Fit

Long words ("Philosophical Investigations", on a phone) used to break mid-word beside the creature. The template passes the length of a title's longest word as `--long`, and the font size is the smaller of the intended size and what fits that word in its container (`cqi` units). The factor per letter is a little generous, for titles with a lot of m's.

---

## Flask Session Race Condition (Safari/Firefox Double-Login)

**Problem:** After entering correct credentials, Safari and Firefox redirect back to login with `?timeout=1`. User has to log in twice. Chrome works fine.

**Root cause:** `before_request` checks `session['last_activity']` for timeout, but `last_activity` wasn't set during login — only in `before_request` itself. Safari/Firefox are stricter about cookie timing; the redirect fires before the cookie is fully persisted.

**Fix (all four required):**
1. `session.clear()` before setting new session values
2. Set `session['last_activity'] = time.time()` during login
3. Use unique cookie name: `SESSION_COOKIE_NAME = 'libram_session'`
4. Use `make_response()` for explicit cookie handling

**See also:** `Flask_Double_Login_Fix.md` in the EdgeCase project for the full writeup.

---

## PBKDF2 Password Migration

**Problem:** Passwords were stored as unsalted SHA-256 hashes. If the database file is compromised, rainbow tables crack it instantly.

**Solution:** PBKDF2-HMAC-SHA256 with 600k iterations and 16-byte random salt. Stored as `pbkdf2:600000:<salt_hex>:<hash_hex>`.

**Migration logic in `verify_password()`:**
- If stored hash starts with `pbkdf2:` → verify with PBKDF2
- If stored hash is 64-char hex (legacy SHA-256) → verify with SHA-256, then **auto-upgrade** by calling `set_password()` on success
- Migration is transparent — happens on next login, no user action needed

**Note:** Synesius uses plain SHA-256 for its stored hash because its real security layer is SQLCipher encryption. Libram's stored hash IS the only security layer, so PBKDF2 matters more here.

---

## Secret Key Auto-Generation

**Problem:** `app.secret_key` had a hardcoded fallback (`'dev-secret-key-change-in-production'`) that was actually being used in production on Sentinel.

**Solution:** `_get_or_create_secret_key()` in `app.py`:
1. Check for `data/.secret_key` file
2. If missing, generate `secrets.token_hex(32)` (64-char hex)
3. Write to file with `chmod 0o600`
4. Environment variable `LIBRAM_SECRET_KEY` still takes priority

**Side effect:** First deploy after this change invalidates all existing sessions (one-time re-login).

---

## Cover Thumbnails

**Problem:** Users uploading high-res cover scans (4.7MB PNGs) caused slow compact view loading, especially over Tailscale.

**Solution:** `core/thumbnails.py` generates 300px-height JPEG thumbnails at save time:
- Generated on upload, ISBN fetch, and at app startup (migration for existing covers)
- Stored in `covers/thumbs/` as `<stem>_thumb.jpg`
- Compact view uses `/covers/thumb/<filename>` route (falls back to original if no thumb)
- Lightbox still loads full-size via `/covers/<filename>`
- Graceful degradation: if Pillow not installed, serves originals (no crash)

**Dependency:** `Pillow>=10.0.0` added to requirements.txt.

**Loading (Nov 2026):** The main page used to request every thumbnail at once, including those in collapsed years and in the hidden compact layout while in detailed view. With 4 Waitress threads that queued requests on every page load ("Task queue depth" warnings, ~1,800 in six weeks). Three changes: thumbnails are `loading="lazy"` (only visible ones are fetched), covers and thumbnails are sent with `Cache-Control: private, max-age=31536000, immutable` (filenames are unique per upload, so they never go stale), and Waitress runs 8 threads (`LIBRAM_THREADS`), more than the 6 connections a browser opens per site.

**Gotcha — session cookie vs. browser cache:** `Cache-Control` alone did nothing at first. Every authenticated response carries a refreshed session cookie and `Vary: Cookie`, so the cached image never matched the next request and the browser re-validated all of them. Cover responses now set `g.skip_session_cookie`, which `LibramSessionInterface` (in `app.py`) honours by leaving the cookie and `Vary` header off. The login check still runs on the request.

---

## WAL Mode and Backup Integrity

SQLite WAL (Write-Ahead Logging) is enabled in `connect()`. This means recent writes may be in the WAL file rather than the main `.db` file. Copying just the `.db` file without checkpointing can produce an incomplete backup.

**Fix, part 1:** `db.checkpoint()` (which runs `PRAGMA wal_checkpoint(TRUNCATE)`) is called before every backup.

**Fix, part 2 (Nov 2026):** A checkpoint is silently skipped while another connection is reading (the session-status poller runs on its own Waitress thread), so the checkpoint alone is not a guarantee. Backups now zip a snapshot taken with SQLite's backup API (`_consistent_sources()` in `core/backup.py`), which includes WAL content and can't catch the file mid-write. Hashes in the manifest are taken from that snapshot, so "what was hashed" and "what was zipped" are always the same bytes.

---

## Fortunes: Lazy Loading from JSON

**Problem:** `core/fortunes.py` was 1,684 lines — a giant Python list literal (157KB) parsed by the interpreter on every import.

**Solution (matching Synesius pattern):**
- Extract list to `core/fortunes.json`
- Module-level `_fortunes: list[str] | None = None`
- `_load_fortunes()` reads JSON on first call, caches in module global
- `get_fortune()` calls `_load_fortunes()` then `random.choice()`

---

## Auto-Backup System

**Key design decisions:**
1. Triggered on logout (not login) — avoids backing up before user makes changes
2. Calendar-based frequency: Daily = different calendar day, Weekly = 7+ days
3. Change detection via `db_fingerprint()`: a SHA-256 of the tables' contents without `modified_at`, not of the file's bytes (since December 31, 2026) and not its mtime
4. State stored in external JSON file (`data/.backup_state.json`), never in database

**Critical fix (Feb 2026):** Must check frequency FIRST, then hash. The reverse order caused backups on every logout because reading DB settings could affect timing. Pattern matches Synesius.

```python
# CORRECT order (frequency first)
if frequency == 'manual':
    return None
if not backup_due:  # Check date/frequency
    return None
if current == last:  # Then compare the contents
    return None
# Now create backup
```

**Recording it:** take the fingerprint BEFORE making the backup and store that one, so that something saved meanwhile still counts as a change. The hashes in the manifest are a different thing: those are of the bytes in the zips, and decide which files go in an incremental. `test_backup_only_when_changed.py` logs in and out to check all this.

---

## Restore: Order of Operations in a Chain

**Bug (fixed Nov 2026, same one found in Hermanubis):** restore collected the deletion lists from every incremental and applied them all at the end. A file deleted in one incremental and back in a later one was extracted and then deleted again. Reachable from the UI: delete a book with a cover → back up → restore to before the delete → back up → restore the newest point.

**Rule:** apply archives oldest first, and for each incremental apply its deletion list *before* extracting its files. The list names files that were gone when that incremental was made; the files inside it existed at that moment. See `_stage_backup_chain()`.

**Related rules:**
- A chain stops at its first missing zip. Later incrementals depend on the missing one, so they are not offered as restore points.
- Covers are always replaced, even when the backup has none; otherwise covers newer than the backup linger.
- The database and secret key are swapped in with copy-to-temp + `os.replace`, never unlink-then-copy.
- `manifest.json` is written atomically and mirrored into any custom backup folder. `recover_manifest()` adopts that mirror, or rebuilds the chains from the zip filenames, when the local manifest is missing. After a recovery the next backup is always a full one.

- A manifest adopted from a backup folder is not trusted: `_adoptable_entry()` keeps only entries that name a Libram backup, by bare file name, present in a folder that was searched, and records it there. The retention cleanup deletes only files named like Libram backups. Anyone who can write to the backup folder can write its `manifest.json`.
- **Shared backup rules.** This backup system is one of five siblings (EdgeCase, MailRepo, Hermanubis, Libram, Daybook) that were copied from one another and have since diverged. The rules all five must obey are kept in one place, in the EdgeCase repo: `../edgecase/docs/Backup_Rules.md` (https://github.com/rsembera/edgecase/blob/main/docs/Backup_Rules.md). Before closing any change to backup, restore or pruning code, check it against those rules, and check the same spot in the other four apps.

- **How a restore works (since December 31, 2026).** Everything happens in `data/.restore`: `staged` is rebuilt from the backup and its database checked; then the safety backup; then what is here is moved to `previous`, and `journal.json` says so. The covers go in, then the database, through SQLite's backup API: one transaction in the live file, so other connections simply see the new contents, and no `-wal` file is ever paired with the wrong database. An error is undone from `previous`; after a crash, `recover_interrupted_restore()` does it, first thing in `create_app()`. The journal names the database file, so an interrupted restore is never undone in another. Requests that save something wait (`wait_for_restore()`).
- **Every rule has a test**, named by its number, in `test_backup_rules.py`. The one for rule 15 stops a restore before each of its steps in turn and checks that what is left is all of the old or all of the new.

**Tests:** `test_backup_restore.py` (runs entirely in temp folders); `test_manifest_adoption.py` and `test_retention_after_backup.py`. All are plain scripts (`./venv/bin/python <file>`) and also run under pytest.

---

## Day Counts and Daylight Saving Time

Dates are stored as local-midnight Unix timestamps. A span that crosses the spring clock change is an hour short of a whole number of days, so `(finished - begun) // 86400 + 1` came out one day low (March 1–20 showed 19 days). Use `round((finished - begun) / 86400) + 1` in Python and `ROUND(.../86400.0) + 1` in SQL. Never floor.

---

## Session Keep-Alive

The session-status poll deliberately does not count as activity. Typing and clicking do: `base.html` notes them and POSTs `/api/keep-alive` at most once a minute, so writing long notes on the book form no longer runs out the session. "Stay Logged In" uses the same endpoint instead of reloading the page (a reload discards unsaved edits and trips the form guard's leave prompt).

Desktop mode: the login and setup pages ping `/api/session-status` so the heartbeat monitor sees them, the timeout is 90 seconds (browsers throttle background-tab timers to once a minute), and the monitor resets the clock after the computer wakes from sleep.

---

## Settings Input Validation

Settings API endpoints now validate against module-level allowlists:

```python
VALID_THEMES = {'auto', 'day', 'night'}
VALID_FONTS = {'lexend', 'libre-baskerville', 'lora', 'source-sans', 'literata'}
VALID_FONT_SIZES = {'s', 'm', 'l'}
VALID_TIMEOUTS = {'0', '15', '30', '60', '120'}
```

Rating colors and book type colors must be `#RRGGBB` (both end up inside inline `style` attributes).

---

## Cross-Project Patterns

These patterns are shared with Synesius and/or EdgeCase:

| Pattern | Origin | Notes |
|---------|--------|-------|
| Session race condition fix | EdgeCase | All four fixes required |
| Fortunes lazy-load from JSON | Synesius | Identical module structure |
| Secret key auto-generation | Synesius | Same `_get_or_create_secret_key()` pattern |
| WAL mode + checkpoint before backup | Synesius | Standard SQLite best practice |
| CSS custom properties for theming | Synesius | Theme system inherited, expanded |
| `get_setting()` / `set_setting()` | Synesius | Single key/value table pattern |

---

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LIBRAM_HOST` | `127.0.0.1` | Server bind address |
| `LIBRAM_PORT` | `8090` | Server port |
| `LIBRAM_SECRET_KEY` | (auto-generated) | Flask secret key override |
| `LIBRAM_HOME` | the app's folder | Folder for all of Libram's data (a full path) |
| `LIBRAM_DB_PATH` | `data/libram.db` | Database file location (a full path) |
| `LIBRAM_BROWSER` | unset | Set to `1` to auto-open browser on start |
| `LIBRAM_DESKTOP` | unset | Set to `1` for desktop mode (heartbeat monitoring) |
| `LIBRAM_THREADS` | `8` | Waitress worker threads |
