# Changelog

All notable changes to Libram, organized by date.

---

## December 31, 2026 — Version 2.1, "P.K. Dick"

The rest of the pages in the new look, colours to choose from, and backups that meet every rule the sibling apps share.

### Changed
- **Six colours** to choose from in Settings, each by day and by night: Sage (the green, unchanged), Sky, Lavender, Rose, Peach and Mist. The names and hues are Daybook's; the band across the top stays dark in all of them, so the creature stands out.
- **Book types, Settings, Backup, Export and Change password** look like the rest. The creature holds something different in each: ribbons in your types' colours, a card with the sun or the moon, a safe, the file you are about to get, a lock.
- Every date is picked on Libram's own calendar, in the Finish box and for pauses too. It works from the keyboard, and days before the book was begun cannot be picked.
- Dropdowns are Libram's own, not the browser's, and each font in the list is shown in itself.
- Book types shows how many books wear each type. Backups have a Restore button that names the day, and all but the latest six are folded away.
- **Home remembers your place.** Coming back from a book, by the Back button or by a link, finds the page where you left it: the same book at the same height, the same years open, the same search.

### Fixes
- **A backup is made only when something has changed.** The check was of the database file's bytes, so trying a colour and going back to the old one, or choosing the one already in use, moved a timestamp and made a backup. It now compares what the database says, without the timestamps, and something saved while a backup is being made still counts as a change next time.
- **Backups meet all the shared rules** (`../edgecase/docs/Backup_Rules.md`; the numbers are the rules'). Checked on December 31, and these were not met:
  - An automatic backup that fails is shown on the home page at the next login, until one succeeds (12). It used to fail in silence.
  - A set of backups with a file missing or unreadable is not added to: the next backup starts a new set, even if nothing has changed (13). So does a new backup folder.
  - Old backups are removed only when a newer set has just been read through and works (8).
  - A restore is all or nothing. An error is undone on the spot, and a crash at the next start (15). Nothing can be saved while it runs (14), and the backup is opened and checked before anything is touched.
  - A backup's database is opened and checked after it is written (11). A damaged one can still be the reason to restore.
  - A folder that cannot be read stops the backup, instead of its files being taken for deleted (16); the recorded hash is of the bytes in the zip (17); a backup whose list of deletions reaches outside is refused whole (1); a clean-up that fails does not fail the backup (7).
- In Safari, a cover seen large was at the left, in a ring round the whole window.
- Settings did not show which of day, night or match device was chosen.
- A second book type with the same name is refused without losing what was typed.

---

## December 31, 2026 — Version 2.0, "P.K. Dick"

The refresh of December 30, with real data put out of harm's way and a new form for adding books.

### Changed
- **The add and edit form.** The creature holds the book you are describing: its title appears on the cloth cover as you type, and cover art takes its place when there is some. The ISBN comes first, since it fills in the rest, and what the lookup found is said beside it, not in a pop-up. Types are tags to tap, and one can be taken off again (None). Pauses and other days off are folded away until wanted. The button says what it will do: put it on the shelf, start reading, add to the timeline.
- The creature also looks at the field you are typing in.

### Fixes
- **Covers are shown whole, in their own proportions.** They were cropped to one shape, and on a book's page stretched to the height of the text beside them.
- **Starting Libram on another database could delete every cover.** At startup it removes covers that no book uses, and it asked whichever database it was started on, even one set with `LIBRAM_DB_PATH` for a try-out. It now does this only for the covers folder's own database, and never when that database has no books.
- A backup entry with a blank folder in the manifest was looked for, and could be deleted, in whatever folder Libram had been started from. It now means the backups folder.
- An empty `LIBRAM_DB_PATH` counts as not set; a relative one is refused.

### New
- `LIBRAM_HOME` moves all of Libram's data to another folder, for a test or a try-out.

### Implementation
- The tests refuse to run in a folder that holds real data, and write only to a temporary folder: `testguard.py`, `conftest.py`, `core/paths.py`, `test_real_data_is_safe.py`. Prompted by the loss of EdgeCase's live folder to a test on December 29.

---

## December 30, 2026 — The shelf, pausing, and a new look

The version before this one is kept as Libram Classic, in a folder of its own.

### New
- **The shelf.** Books you own and have not started. Only a title is needed. A book gets its all-time and yearly numbers when it is started, not when it is bought. "Back to shelf" wipes a started book's dates, pauses, rating and numbers; its notes and cover stay.
- **Pause and Resume.** A paused book keeps its place in the timeline and its numbers. Libram records the dates and leaves the days off out of the day count and the pages per day. Pauses can be added, corrected or backdated on the edit form. The old count of days paused is kept, as "Other Days Paused".
- **Start, Pause, Resume and Finish are buttons**, on the home page and on a book's own page. Finish asks for the day and a rating, or how far you got if you are giving up.
- **A page for each book**, with its cover, where it stands, and the notes. Editing is a button on it.
- **A Stats page** with the totals and all five charts.
- Search also looks in subtitles and notes, and at the shelf.
- Exports can include the shelf, and the CSV has two new columns at the end: Status and Pauses.

### Changed
- The home page opens on what you are reading, then the shelf, then the timeline. One layout that adapts to phone, tablet and desktop replaces Detailed and Compact.
- Day and night replace the six themes. A database that had one of the old themes follows the device.
- The newest year that has books is the one shown open. It used to be the calendar year, so on January 1 every year was closed.
- Pages per month skips the days a book was paused, where the dates are known.
- A book needs its page count once it is finished, not before. Author and type are optional.

### Removed
- The draggable cards, border styles, and background images. Uploaded backgrounds are still included in backups.

### Implementation
- The books table is rebuilt once, to allow books with no start date (SQLite cannot drop NOT NULL). A copy of the database is left beside it first, as `libram.db.before-shelf-<date>`. **Libram Classic cannot use an upgraded database.**
- New `pauses` table. A book's status is worked out from its dates and pauses, never stored.
- `test_shelf_and_pauses.py`.

---

## December 27, 2026 — A manifest found in a backup folder is checked before it is used

### Security
- **An altered manifest in the backup folder could get files elsewhere on the computer deleted.** When Libram's own manifest is missing (a new machine, a lost file), opening the Backups page adopts the copy mirrored into the backup folder. That copy used to be taken whole, with each entry's folder and file name exactly as written, and the retention cleanup later deletes whatever old entries point at. Anyone able to write to the backup folder (a cloud account, for instance) could plant an entry pointing at any file. It needed three things together: write access to that folder, Libram's own manifest being empty at the time, and a retention setting other than "Keep Forever".
- An adopted entry must now name a Libram backup, by name alone, that is really in one of the folders searched. It is recorded as living in that folder, whatever folder the mirrored copy claimed, and nothing else in it is carried over unchecked.
- The retention cleanup refuses to delete any file that is not named like a Libram backup, whatever the manifest says.

### Behaviour change
- After a manifest is recovered, backups that sit in a folder Libram is not currently using (an earlier custom location) are no longer listed. Point Libram at that folder to recover them.

### Implementation
- `_adoptable_entry()` and `_is_backup_name()` in `core/backup.py`; `recover_manifest()` builds a fresh manifest from checked entries and falls back to scanning the zip files if the mirror lists nothing usable.
- New `test_manifest_adoption.py` (14 tests, temp folders only). Twelve fail against the previous code, including one that reproduces the deletion.
- Found by comparing the backup code of EdgeCase, MailRepo, Hermanubis, Daybook and Libram after a related fault turned up in EdgeCase.
- The rules all five apps' backup systems must obey are kept in the EdgeCase repo, `../edgecase/docs/Backup_Rules.md`; `docs/DEV_NOTES.md` and the top of `core/backup.py` point to it.

---

## November 29, 2026 — Old backups are removed only after a new backup

- **Saving the backup settings no longer deletes anything.** Choosing a shorter retention used to remove older backups the moment the setting was saved, so one slip onto "1 Month" cost every older chain on the spot. The new setting now takes effect when the next backup is made.
- **Logging out no longer deletes anything by itself.** The retention cleanup used to run at every logout and shutdown, whether or not a backup was made. It now runs only straight after a new backup.
- **Backup Now applies the retention setting.** It did not before; a library set to "Manual Only" now has its old backups cleaned up when a manual backup is made.
- A cleanup that fails does not fail the backup that was just taken.
- Found while checking Daybook, Hermanubis, MailRepo and Libram against a retention bug in EdgeCase; all of them now follow the same rule. `test_retention_after_backup.py` (12 tests).

---

## December 15, 2026 — Favicons

### Fixes
- Favicons now appear on iPhone and on the login page. Three things were wrong: `base.html` linked `favicon-32.png` / `favicon-16.png` but the files are `favicon-32x32.png` / `favicon-16x16.png`; the login and setup pages had no icon links at all; and the root paths browsers request by themselves (`/favicon.ico`, `/apple-touch-icon.png`) were redirected to the login page
- The Home Screen icon has a solid background (iOS fills transparent areas with black)

### Implementation
- Icon links live in `templates/_favicons.html`, included by `base.html`, `login.html` and `setup.html`
- `root_icon` route serves `/favicon.ico`, `/apple-touch-icon.png` and `/apple-touch-icon-precomposed.png` without a login
- New `static/site.webmanifest` with regular and maskable icons, for Add to Home Screen on Android

---

## November 12, 2026 — Code Review Fixes

### Backup and Restore
- **Fix restore so a file deleted and re-added in one chain survives.** Deletions recorded by an incremental are now applied before that incremental's files are extracted, instead of all deletions being applied at the end (same bug as Hermanubis)
- A chain with a missing backup file stops there: later incrementals, which depend on the missing one, are no longer offered as restore points. Restore checks that every file it needs exists before doing anything
- Restoring a backup that contains no covers now clears the covers folder instead of leaving newer covers behind
- Every safety (pre-restore) backup is listed as a restore point, not just the newest
- Backups zip a consistent snapshot of the database (SQLite backup API) rather than the live file
- `manifest.json` is written atomically and copied into any custom backup folder; if it is missing, it is rebuilt from that copy or from the backup files themselves
- Uploaded background images are included in backups and restored
- `LIBRAM_DB_PATH` is honoured by backup and restore
- Two backups in the same second no longer overwrite each other
- Old safety backups are cleaned up even when only one backup chain exists
- Removed the unused `last_auto_backup` setting write, which changed the database right after backing it up

### Fixes
- Day counts no longer come out one short for books spanning the spring clock change (March 1–20 is 20 days, not 19); the pages/day averages use the same rule
- A validation error on the add/edit form keeps everything entered, including both dates, rating, type and cover (the dates used to reset to today / blank)
- Date Finished earlier than Date Begun is rejected; ratings are limited to 0–5
- Pressing Enter in the ISBN field searches again (it threw an error); ISBNs are checked before being sent to Open Library
- The cover lightbox opens for titles containing an apostrophe
- "Stay Logged In" extends the session in place instead of reloading the page, and typing or clicking now counts as activity, so long notes can't time out mid-sentence
- Desktop mode: the login and setup pages keep the server alive, the heartbeat timeout is 90 seconds (background tabs), and waking the computer no longer shuts the server down
- Searching updates the per-year book counts
- A book's yearly number is reassigned when its begun date moves to another year
- The edit form decides which old cover to delete from the database, not from a form field
- Thumbnails respect photo orientation (EXIF)
- Malformed JSON sent to a settings endpoint no longer causes a server error; background and type colour values are validated
- Multi-line notes and `|` characters no longer break Markdown exports; DNF page totals in exports match the dashboard

### Performance
- Cover thumbnails load only when visible, and the browser now caches covers instead of re-requesting them on every page load
- Waitress runs 8 worker threads (was 4; `LIBRAM_THREADS` to change), which stops the "Task queue depth" warnings on page load

### Implementation
- Schema setup runs once per process instead of on every request; theme settings load in one query instead of nine (`Database.get_settings()`)
- `add_book` / `edit_book` share `_parse_book_form()`; the five chart renderers are two (`renderMonthlyBarChart`, `renderHorizontalBarChart`) driven by a `CHART_VIEWS` table; `main.py` shutdown paths share `_run_shutdown_tasks()`; the Markdown exporters share `_group_by_year()`
- Removed dead code: `/covers/delete` route, `updateTime()`, server-side search filter, `original_cover_filename` field
- New `/api/keep-alive` endpoint
- New `test_backup_restore.py` (10 tests, temp folders only)

---

## November 5, 2026 — Save Button Fix

### Fixes
- Changing Date Begun or Date Finished now enables Save Changes. The date picker stops its clicks from bubbling, so the dirty check (a document-level bubble listener) never ran; it now listens in the capture phase on `window` for clicks and keydowns and re-checks after the handlers finish (`setTimeout 0`). The Cancel warning was unaffected because it compares on demand

---

## November 1, 2026 — Auto-Growing Notes Field, Unsaved-Changes Warning

### Improvements
- The Notes field on the add/edit book form now grows to fit its content, both on load and while typing, so long notes are visible in full without scrolling inside the box (100px minimum height retained)
- Leaving the add/edit book form with unsaved changes now asks first: Cancel opens an "Unsaved Changes" modal (Stay Here / Leave Without Saving); closing the tab, reloading, or browser Back gets the browser's native prompt. Save and Delete never prompt
- On the edit form, Save is greyed out and reads "No Changes" until something actually changes (edit-then-undo returns it to "No Changes")

### Implementation
- Inline auto-resize handler in `book_form.html` (sets height from `scrollHeight` plus border width on `input` and window `resize`)
- `overflow-y: hidden` on `.form-group textarea` in `shared.css` to prevent scrollbar flash during resize
- New `static/js/form-guard.js`, ported from EdgeCase (leave protection plus dirty-state Save button via `[data-dirty-save]`). Async cover upload / ISBN lookup dispatch `form-guard:refresh` since their writes fire no events. Generic `.btn:disabled` style added to `shared.css`. Opt-in via `<form data-dirty-guard>`; snapshot-and-compare dirty detection so programmatic picker writes and edit-then-undo are handled. Loaded after the page's inline init so the baseline is taken after the date pickers set their initial values, with a re-baseline at window `load` if the user hasn't touched the form

---

## August 26, 2026 — Books by Rating Chart

### Features
- Add a "By Rating" view to the dashboard chart card (toggles in after "By Type")
- All-time book counts for the five rating tiers, ordered 5 (best) to 1, each bar in its rating tier's color (custom 5/1 colors and names from settings carry through)
- Unrated books (rating 0, including in-progress books) are excluded; all five tiers are always shown, even at zero

### Implementation
- `get_books_by_rating_stats()` in `core/database.py` returns fixed-order tier counts
- New `/api/books-by-rating` endpoint resolves tier display names (`rating_5_name`/`rating_1_name` settings, Gold/Silver/Bronze fixed)
- `renderRatingsChart()` renderer reuses the By Type horizontal bar layout; tier colors read from `--rating-5-star`/`--rating-1-star` CSS variables with the same fallbacks as the rating star classes

---

## June 20, 2026 — Pages Per Month Chart

### Features
- Add a "Pages Per Month" view to the dashboard chart card (toggles in after "Books Per Month")
- Each book's pages are distributed across the calendar months its reading spanned, proportional to the days in each month — a book read 25% in June and 75% in July contributes pages to both months in that ratio, rather than dumping the whole total into the finish month

### Implementation
- `distribute_pages_across_months()` pure helper in `core/database.py` (unit-tested, no DB required)
- `get_pages_per_month()` aggregates attributed pages into the last 12 monthly buckets; in-progress books are excluded (final page count unknown), DNF books contribute `pages_completed`
- New `/api/pages-per-month` endpoint and `renderPagesPerMonthChart()` renderer

### Testing
- Add `test_pages_per_month.py` covering single-month, 25/75 split, multi-month, single-day, year-boundary, and sum-invariant cases

---

## February 15, 2026 — Backup System Improvements

### Backup Retention
- Fix: Retention cleanup now runs on every logout, not just when settings change or backups are created
- This ensures old backups are pruned even if the user doesn't actively create new ones
- Safety: Always keeps at least one backup chain, even if it exceeds retention period

### UI Cleanup
- Remove download button from backup restore points (users who need raw files can access the backups folder directly)

### Testing
- Add `test_cleanup.py` script to verify backup retention logic

---

## February 6, 2026 — Security Audit & Performance

### Security
- Auto-generate and persist Flask secret key to `data/.secret_key`
- Upgrade password hashing from unsalted SHA-256 to PBKDF2-HMAC-SHA256 (600k iterations, random salt)
- Legacy password hashes auto-migrate on login
- Validate settings API inputs against allowed values (theme, font, size, border, timeout, card order)

### Performance
- Cover thumbnails: pre-generate 300px JPEG thumbnails for fast compact view loading
- Fortunes migrated from 1684-line Python source to lazy-loaded JSON file
- N+1 query on types page replaced with single GROUP BY query

### Database
- Enable WAL journal mode for concurrent read/write support
- Checkpoint WAL before all backup operations (manual and auto)

### Cleanup
- Remove dead `export_csv` route from books blueprint (exports blueprint handles this)
- Remove dead `_get_date_options()` helper and all call sites

---

## January 21, 2026

- Replace Status column with Books count in Manage Types
- Narrow Manage Types page to 600px

---

## January 8, 2026

- Fix book form button alignment and remove redundant Back button
- Fix compact view cover vertical alignment
- Remove duplicate `.form-actions` from add_edit_type.css

---

## January 6, 2026

- Add logout modal with spinner animation
- Add heartbeat monitoring for desktop mode (`LIBRAM_DESKTOP=1`)

---

## January 1, 2026

- Move auto-backup from login to logout/shutdown
- Move book count next to year in year headers
- Skip backup if database unchanged since last backup

---

## December 25, 2025

- Add hidden username field for password manager compatibility

---

## December 23, 2025

- Force compact view on iPad Mini and smaller devices
- Column header bar styling (shadow, removed border)
- Change auto-backup to calendar-based scheduling (Every Session / Daily / Weekly / Manual)

---

## December 22, 2025

### Theme Overhaul
- Replace Grimoire/Wasteland/Lost World with Ink/Slate/Parchment
- Simplify to 6 themes (3 light, 3 dark), make Ink the default
- Restyle login, setup, and about modal to match Ink theme
- Add logo image to login and setup pages

### Other
- Markdown export: add Compact/Detailed style toggle, include notes in compact format
- Fix corrupted font files (Lora, Literata, Libre Baskerville)
- Backups: add cloud folder detection (iCloud, Dropbox, Google Drive, OneDrive)
- Convert Settings and Backups native selects to custom dropdowns
- Force font inheritance on form elements

---

## December 20–21, 2025

- ISBN lookup now auto-populates title, author, pages, and cover
- Add theme-specific danger/delete button colors
- Transparent logo backgrounds (login + about modal)
- Fix hardcoded paths to be relative to app root
- Remove unused imports (ruff cleanup)

---

## December 17–18, 2025

- Add Terminal dark theme, rename old Terminal to Nautilus
- Convert Crimson Veil and Hardboiled to dark themes
- Make Witching Hour the default theme
- Theme-aware empty state banner
- Normalize ISBN on save (strip hyphens and spaces)
- Add user guide documentation
- Fix user backgrounds sync

---

## December 16, 2025 — v1.0 Release

- Responsive design for phones and tablets
- Consolidate database schema (remove inline migrations)
- Switch to Waitress production server
- Code audit and cleanup
- Add type hints to core modules and blueprints
- Add packaging files and documentation

---

## December 15, 2025

- Cover art system with Open Library ISBN search and manual upload
- Sun/moon sign display in fortune bar (with toggle in Settings)
- Replace alerts with modals in book form
- Session timeout warning system with countdown modal
- Fix fortune bar layout for long quotes

---

## December 14, 2025

- Fortune bar with 1,666 quotes, shown per session
- Export page with CSV and Markdown formats, date range filtering
- Auto-backup settings with frequency and retention
- Subtitle field for books
- Enhanced DNF feature: pages read field, auto-set date finished
- Border Style setting (Accent vs Vibrant)

---

## December 13, 2025

- Remove SQLCipher encryption, use plain SQLite
- Instant search-as-you-type filtering
- Genre-based theme names (Grimoire, Crimson Veil, etc.)
- Theme palette enrichment: saturated accents, tinted cards
- Gradient backgrounds and accent borders
- Restyle login page (dark glassmorphism)

---

## December 11, 2025

- Book types feature with management UI and color badges
- By Type chart in dashboard

---

## December 9, 2025

- New book/star logo and favicons
- About modal

---

## December 7–8, 2025

- Comprehensive theme system (8 themes)
- Font options (5 families) and S/M/L size selector
- Customizable rating colors (1-star and 5-star)
- Switch from Lucide to Phosphor icons
- Simplify info cards to 3 (Pages, Chart, Navigation)
- Compact view book card layout redesign

---

## December 6, 2025 — Project Start

- Initial commit: book tracking, dual numbering, password protection
- Custom background upload
- Font selector, port 8090
- Books Per Month chart
