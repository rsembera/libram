# Libram Architecture

Technical reference for navigating and maintaining the Libram codebase.

---

## Application Structure

Libram follows the Flask application factory pattern with blueprints for route organization and a separate `core/` package for business logic.

```
libram/
├── main.py                  # Entry point (Waitress server, CLI args)
├── testguard.py             # Keeps the tests away from real data (see DEV_NOTES)
├── core/                    # Business logic (no Flask dependency except database.py's g)
│   ├── paths.py             # Where the data lives (LIBRAM_HOME, LIBRAM_DB_PATH)
│   ├── database.py          # All SQLite operations, schema, migrations
│   ├── backup.py            # Backup/restore logic, hash-based change detection
│   ├── fortunes.py          # Lazy-loads fortunes.json on first call
│   ├── fortunes.json        # 1,666 fortune strings
│   ├── astrology.py         # Sun/moon sign calculation via ephem
│   └── thumbnails.py        # Cover thumbnail generation (Pillow)
├── web/
│   ├── app.py               # Flask app factory, config, context processors
│   ├── blueprints/          # Route handlers (7 blueprints)
│   ├── static/              # CSS, JS, fonts, images
│   └── templates/           # Jinja2 templates (names starting with _ are shared pieces)
├── data/                    # Runtime data (gitignored)
│   ├── libram.db            # SQLite database (WAL mode)
│   └── .secret_key          # Auto-generated Flask secret key
├── covers/                  # Cover images (gitignored)
│   └── thumbs/              # Auto-generated JPEG thumbnails
└── backups/                 # Database backups (gitignored)
```

---

## Request Flow

```
Browser → Waitress → Flask
  → before_request (session timeout check, heartbeat)
  → Blueprint route handler
  → core/database.py (SQLite operations)
  → Jinja2 template → Response
  → teardown_appcontext (close DB connection)
```

---

## Blueprints & Routes

### auth (`/login`, `/logout`, `/setup`, `/change-password`)
Authentication and session management. Login sets `session['logged_in']` and `session['last_activity']`. The `before_request` handler in `app.py` enforces timeout.

### books (`/`, `/stats`, `/book/new`, `/book/<id>`, `/book/<id>/edit`)
The home page (reading now, shelf, timeline), the Stats page and its five chart endpoints (`/api/...`), a page for each book, and the add/edit form. Moving a book along is a POST each: `/book/<id>/start`, `pause`, `resume`, `finish`, `shelve`. A move that makes no sense from where the book is changes nothing.

### covers (`/covers/`)
Cover image management. Routes: `serve_cover` (full-size), `serve_thumb` (thumbnail with fallback), `upload`, `search` (Open Library ISBN lookup), `delete`. Thumbnails generated on upload/search via `core/thumbnails.py`.

### settings (`/settings/`)
Day/night, font, text size, rating colors, astrology toggle, session timeout. Each setting has its own POST API endpoint with input validation against allowlists.

### types (`/types`)
Book type CRUD. Types have name (9 char max), color, and bubble_color. Deletion blocked if books are assigned to the type.

### exports (`/export/`)
CSV and Markdown export with date range filtering and sort order, with or without the shelf. Markdown supports compact (list) and detailed (table) styles.

### backups (`/backups/`)
Backup/restore with auto-backup on logout/shutdown. Supports cloud folder detection (iCloud, Dropbox, Google Drive, OneDrive). Calendar-based scheduling: Every Session, Daily, Weekly, or Manual. WAL checkpoint before every backup copy.

---

## Database

### Connection Management
- `app.get_db()` stores connection in Flask's `g` object (per-request lifecycle)
- `teardown_appcontext` closes connection after each request
- WAL mode enabled on connect for concurrent access
- Foreign keys enabled via PRAGMA

### Schema
Four tables: `books`, `pauses`, `book_types`, `settings`. Book dates are Unix integers (local midnight); pause dates are ISO text. Schema created in `database.py` `_run_migrations()` with `CREATE TABLE IF NOT EXISTS`; `_migrate_books_for_shelf()` rebuilds a books table from before the shelf.

### Where a book is
`status` is derived in `_row_to_book()`, never stored, so it cannot disagree with the dates:

| Status | When |
|--------|------|
| `shelf` | no `date_begun` |
| `abandoned` | `did_not_finish` |
| `finished` | has `date_finished` |
| `paused` | has a pause with no `resumed_on` |
| `reading` | anything else |

`get_all_books()` returns started books only; `get_shelf()` returns the rest.

### Password Storage
Format: `pbkdf2:600000:<salt_hex>:<hash_hex>`
- 600,000 PBKDF2-HMAC-SHA256 iterations
- 16-byte random salt per password
- Legacy SHA-256 hashes (64-char hex) auto-migrate on successful login

---

## Day and Night

`themes.css` holds six colours as CSS custom properties, each written once with its day (`--d-`) and night (`--n-`) values. `data-colour` on `<html>` picks the colour, and `data-theme` is `auto` (follows the device), `day` or `night`; one short list for each time says which values are in use. The night list is written twice, once inside the media query. To add a colour, add its block there and its name and band to `COLOURS` in `settings.py`: `test_colours.py` checks that the two agree, that nothing is missing, and the contrast of every pair that carries text. The block at the end of the file maps the names the older stylesheets use onto the current ones.

The add/edit form is `book_form.html`, `book_form.css` and `book_form.js`. Its ISBN and cover controls sit in the band, outside the `<form>` element, tied to it with `form="book-form"`; code that changes them dispatches `form-guard:refresh`.

`libram.css` is the band across the top, the home page, the book page, dialogs and stats. It is written for phones first, with breakpoints at 640px and 960px. `shared.css` has the fonts, buttons and forms; `rooms.css` is for book types, settings, backup, export and the password page, and has what the creature holds in each (`{% call creature() %}` puts something other than a book in its grip). Those pages and the book form share the `.room` and `.parts` layout in `libram.css`. `dropdown.js` replaces every `<select>` in `.parts` with a dropdown in the app's look; the select stays, hidden, and still holds the value and fires `change`. The remaining stylesheets belong to one page each.

The creature is an SVG macro in `templates/_book.html`, drawn in two layers with the cover between them. `creature.js` moves its pupil and keeps still under `prefers-reduced-motion`.

---

## Cover Thumbnail System

`core/thumbnails.py` generates 300px-height JPEG thumbnails using Pillow:

- **On upload/ISBN fetch**: thumbnail generated immediately
- **On startup**: `generate_missing_thumbnails()` catches any covers without thumbs
- **Graceful degradation**: if Pillow unavailable, `/covers/thumb/<file>` falls back to original
- **Cleanup**: `delete_thumbnail()` called whenever a cover is removed

Lists use the `/covers/thumb/` route; the creature and the book page use `/covers/` (full-size). A book with no cover gets a cloth one: colour and emblem are picked by id (`CLOTH_COLOURS`, `EMBLEMS` in `web/app.py`).

---

## Session & Security

### Session Fixes (Safari/Firefox)
Four changes prevent the double-login race condition:
1. `session.clear()` before setting new values
2. `session['last_activity']` set during login (not just in `before_request`)
3. `SESSION_COOKIE_NAME = 'libram_session'`
4. `make_response()` for explicit cookie handling

### Secret Key
Auto-generated on first run via `secrets.token_hex(32)`, persisted to `data/.secret_key` with 0o600 permissions. Environment variable `LIBRAM_SECRET_KEY` takes priority if set.

### Input Validation
Settings API endpoints validate against allowlists (`VALID_THEMES`, `VALID_FONTS`, etc.) defined at module level in `settings.py`.

---

## Auto-Backup System

Triggered on logout and app shutdown (not login):

1. Check frequency setting (startup/daily/weekly/manual)
2. For daily/weekly, compare calendar dates (not hours elapsed)
3. Compare a hash of the database's contents (`db_fingerprint()`, which leaves out the `modified_at` columns) against the one recorded at the last backup (`data/.backup_state.json`) — skip if unchanged
4. Checkpoint WAL, then zip a consistent snapshot of the database (SQLite backup API) plus covers and uploaded backgrounds
5. If a backup was made, run retention cleanup (1 month / 6 months / 1 year / forever)

Retention cleanup runs only straight after a new backup: here, and after Backup Now. It does not run at a logout that made no backup, and it does not run when the backup settings are saved, so changing the retention setting deletes nothing until the next backup. The newest chain is always kept, whatever its age, and nothing goes unless a newer chain has just been read through and works. A chain with a file missing is not added to; the next backup starts a new one. An automatic backup that fails is kept in `data/.backup_state.json` and shown at the next login.

Restore rebuilds the chosen point in a staging folder (full backup, then each incremental in order, applying an incremental's deletions before extracting its files), checks it, and then puts the database, covers, and backgrounds in place, all or nothing (see DEV_NOTES.md). `backups/manifest.json` records the chains; a copy is kept beside backups stored in a custom location, and the manifest is rebuilt from the zip files if it is ever missing.

Cloud detection scans for iCloud, Dropbox, Google Drive, and OneDrive folders.

---

## Key Patterns

### Fortunes (Lazy Loading)
`core/fortunes.py` loads `fortunes.json` on first call to `get_fortune()`, caches in module-level `_fortunes`. Avoids 157KB of Python source parsing at import time.

### CSS Custom Properties
All theming via `var(--property-name)`. Theme CSS sets properties on `[data-theme]`, components reference them. No theme-specific class names in templates.

### Settings Storage
All settings in a single `settings` table (key/value). `get_setting(key, default)` and `set_setting(key, value)` are the only access pattern. No ORM.
