# Libram User Guide

December 2026

Libram is a personal reading tracker. It helps you log the books you read, track your reading pace, and look back on your reading history over the years.

---

## Getting Started

### First Launch

When you first open Libram, you'll be asked to create a password. This protects access to your reading data. After that, you'll land on the main dashboard.

### The Home Page

- **Reading now** — What you have open, held by the resident creature. Its eye follows your pointer. When nothing is open, it sleeps
- **Paused** — Books you have set aside for now
- **Shelf** — Books you own and have not started
- **Timeline** — Everything you have started, by year

On a phone, Timeline and Shelf are two tabs. Tap any book to see its page: the cover, the details and your notes.

---

## Adding Books

Click **Add book** and choose where it goes:

- **Shelf** — You just bought it. Only the title is needed
- **Reading now** — You have started it
- **Already read** — You have finished it, or given up on it

### Cover Art

You can add cover art two ways:

1. **ISBN lookup** — Enter the ISBN and click **Look it up**. Libram fetches the cover, title, author and page count from Open Library. It only fills in fields you have left empty.
2. **Upload** — Click **Upload a cover** to add your own image.

A book with no cover art gets a cloth binding with an emblem of its own.

---

## Moving a Book Along

- **Start reading** takes a book off the shelf. It gets today's date and its numbers
- **Pause** sets it aside. It keeps its place in the timeline, and the days off don't count against your pages per day
- **Resume** picks it up again
- **Finish** asks for the day and a rating. If you gave up on the book, tick the box and say how far you got; it won't count toward your ratings or your average pace
- **Back to shelf** is for "not now, start fresh someday". It wipes the dates, pauses, rating and numbers. Your notes stay

Forgot to press Pause? Open the book, click **Edit**, open **Time off from it**, and add the pause with its dates. **Other days off** is for days off you don't have dates for.

---

## Book Numbering

Every book gets two numbers:

- **All-Time #** — Your lifetime book count (e.g., #347)
- **Yearly #** — Count within the year (e.g., #12 for 2025)

A book gets its numbers when you start it. Books on the shelf have none.

**Year assignment is based on when you began the book**, not when you finished. A book started December 28, 2024 belongs to 2024 even if you finish it in January 2025.

**Monthly stats** (books per month, average pages per day) are based on when you **finished** a book. These measure your reading output — what you actually completed each month.

---

## Editing and Deleting Books

Click on any book to open it, then **Edit**. Make your changes, then click **Save Changes**.

To delete a book, click the **Delete** button at the bottom of the edit page. You'll be asked to confirm.

---

## Search

Type in the search box to filter the shelf and the timeline. Search looks at titles, subtitles, authors and notes, across all years. On a phone, tap the magnifying glass first.

---

## Book Types

Book types let you categorize your reading. Libram comes with Fiction and Non-Fict (9-character limit), but you can create your own.

Go to **Book types** in the menu to add, edit, or delete types. Each type has a color that appears as a badge on book cards.

---

## Settings

Settings is in the menu, at the top right. Changes are saved as you make them.

### The Look

- **Colour** — Sage, Sky, Lavender, Rose, Peach, or Mist
- **Light** — Day, night, or like the device
- **Letters** — Choose from Lexend, Libre Baskerville, Lora, Source Sans 3, or Literata
- **Size** — Small, Medium, or Large

### The Stars

Customize the colors for your 1-star and 5-star ratings. Ratings 2-4 (bronze, silver, gold) are fixed. Choose from colors like Black, Green, Blue, Purple, and more.

**Show where the sun and moon are** turns their signs on or off beside the date on the home page.

### The Door

- **Log out after** — 15 minutes to 2 hours without activity, or never
- **Change password**

---

## Export

Go to **Export** to download your reading data.

**Formats:**

- **Counting** — A CSV file, for any spreadsheet
- **Reading** — A Markdown file, good for sharing or printing, as a list with notes or as tables

**Options:**

- **Begun from / Until** — Leave both alone for every book
- **Order** — Newest first or oldest first
- **Bring the shelf too** — Books on the shelf have no dates, so a date range leaves them out

---

## Backup

Go to **Backup** to manage your data backups.

### Manual Backup

Click **Back up now** to save a snapshot of your books, covers and settings.

### Auto-Backup

Enable automatic backups with your preferred frequency and retention period:

- **Back up:** Every session, Daily, Weekly, or By hand
- **Keep each one for:** 1 month, 6 months, 1 year, or Forever
- **Where:** Libram's own folder (default) or a detected cloud folder (iCloud, Dropbox, Google Drive, OneDrive)

If an automatic backup fails, the home page says so the next time you log in, until one succeeds.

Backups are created on logout and app shutdown. If the database hasn't changed since the last backup, it's skipped.

Backups older than the retention period are removed when a new backup is made, automatic or manual. Changing the retention setting deletes nothing by itself. The most recent set of backups is always kept, whatever its age.

### Restore

To restore from a backup, click **Restore** beside any backup. This replaces your current data with the backup — use with caution. Libram saves a safety backup of the current state first, and that safety backup appears in the list too. If anything goes wrong on the way, everything is put back as it was.

Backups include the database, cover images, and any background images you uploaded.

**Restoring on a new computer:** copy your backup `.zip` files into Libram's `backups` folder (or choose the same cloud folder under **Where**), then open the Backup page. Libram rebuilds its list of restore points from the files it finds.

---

## Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `Escape` | Close a dialog, the menu or a large cover; clear the search |

---

## Data Storage

All your data stays on your machine:

- **Database** — `data/libram.db`
- **Cover images** — `covers/` (thumbnails in `covers/thumbs/`)
- **Backups** — `backups/` (or cloud folder if configured)

Nothing is sent to the cloud. Your reading history is yours.

---

## Tips

- **Track DNF honestly** — It's useful to know which books you abandoned and why
- **Use Pause** — If life interrupts a book, pause it so your pace stats stay meaningful
- **Regular backups** — Enable auto-backup for peace of mind

---

## Running Libram

**Normal mode (production):**
```bash
python main.py
```

**Development mode (auto-reloads on code changes):**
```bash
python main.py --debug
```

**Environment variables:**
- `LIBRAM_HOST` — Bind address (default: `127.0.0.1`)
- `LIBRAM_PORT` — Port (default: `8090`)
- `LIBRAM_DEBUG=1` — Enable development mode (equivalent to `--debug`)
- `LIBRAM_BROWSER=1` — Auto-open browser on start

---

*Happy reading!* 📚
