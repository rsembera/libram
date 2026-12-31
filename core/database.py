"""
Libram Database Module
SQLite database for book tracking.
"""

from __future__ import annotations

import os
import time
import hashlib
import hmac
import sqlite3
from collections import Counter
from datetime import datetime, date, timedelta
from typing import Iterable, Optional

from core import paths


def distribute_pages_across_months(
    begun: date, finished: date, pages: int,
    pauses: Iterable[tuple[date, date]] = ()
) -> dict[tuple[int, int], float]:
    """
    Distribute a book's pages across the calendar months its reading window spans,
    proportional to the number of days read within each month.

    A book read June 20 -> July 10 contributes a slice of its pages to June and the
    rest to July, in proportion to how many days landed in each month. Reading is
    assumed to proceed uniformly across the inclusive [begun, finished] span, less
    any `pauses`: (paused_on, resumed_on) pairs, where the day of the pause is a day
    off and the day of the return is a day of reading.

    The older `days_paused` count is NOT used here: it says how many days, not which,
    so it cannot change the month proportions.

    Returns a dict mapping (year, month) -> pages attributed to that month (float).
    Callers round for display.
    """
    if finished < begun:
        finished = begun
    span = [begun + timedelta(days=i) for i in range((finished - begun).days + 1)]
    read = [d for d in span if not any(off <= d < on for off, on in pauses)] or span

    result: dict[tuple[int, int], float] = {}
    for month, days in Counter((d.year, d.month) for d in read).items():
        result[month] = pages * days / len(read)
    return result


def _to_timestamp(day: date) -> int:
    """A day as the Unix time of its local midnight, the way book dates are stored."""
    return int(datetime.combine(day, datetime.min.time()).timestamp())


BOOKS_TABLE = """
    CREATE TABLE IF NOT EXISTS {name} (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        subtitle TEXT DEFAULT '',
        author TEXT NOT NULL DEFAULT '',
        pages INTEGER,
        pages_completed INTEGER,
        date_begun INTEGER,
        date_finished INTEGER,
        days_paused INTEGER DEFAULT 0,
        rating INTEGER DEFAULT 0,
        did_not_finish INTEGER DEFAULT 0,
        notes TEXT DEFAULT '',
        type_id INTEGER REFERENCES book_types(id),
        cover_filename TEXT,
        isbn TEXT,
        all_time_number INTEGER,
        yearly_number INTEGER,
        shelved_at INTEGER,
        created_at INTEGER NOT NULL,
        modified_at INTEGER NOT NULL
    )
"""


class Database:
    """SQLite database for Libram.
    
    Where a book is (its 'status') is worked out from its dates and pauses,
    never stored, so the two cannot disagree:
        shelf      no date begun
        abandoned  marked did-not-finish
        finished   has a finish date
        paused     has a pause that is still going on
        reading    anything else
    """
    
    # Database files whose schema has already been set up in this process.
    # A connection is opened per request, so table/index creation only needs
    # to run for the first one.
    _schema_ready: set[str] = set()
    
    @classmethod
    def reset_schema_cache(cls) -> None:
        """Forget which files are set up (call after the db file is replaced)."""
        cls._schema_ready.clear()
    
    def __init__(self, db_path: Optional[str] = None) -> None:
        """
        Initialize database connection.
        
        Args:
            db_path: Path to database file. Defaults to the live one (core/paths.py)
        """
        if not db_path:
            db_path = str(paths.db_path())
        
        self.db_path = db_path
        self.conn = None
        
        # Ensure data directory exists
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
    
    def connect(self) -> Database:
        """Open database connection."""
        self.conn = sqlite3.connect(self.db_path)
        
        # Enable foreign keys
        self.conn.execute("PRAGMA foreign_keys = ON")
        
        # Enable WAL mode for concurrent access
        self.conn.execute("PRAGMA journal_mode = WAL")
        
        # Run migrations (once per process for each database file)
        if self.db_path not in Database._schema_ready:
            self._run_migrations()
            Database._schema_ready.add(self.db_path)
        
        return self
    
    def close(self) -> None:
        """Close database connection."""
        if self.conn:
            self.conn.close()
            self.conn = None
    
    def __enter__(self) -> Database:
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
    
    def _run_migrations(self) -> None:
        """Create tables if they don't exist."""
        cursor = self.conn.cursor()
        
        # Books table. A book with no date_begun is on the shelf: not started,
        # so it has no numbers yet, and its author and pages may be unknown.
        cursor.execute(BOOKS_TABLE.format(name='books'))
        self._migrate_books_for_shelf()
        
        # Pauses. A pause with no resumed_on is still going on.
        # Dates are ISO text (YYYY-MM-DD): whole days, no clock to shift.
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS pauses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                book_id INTEGER NOT NULL REFERENCES books(id) ON DELETE CASCADE,
                paused_on TEXT NOT NULL,
                resumed_on TEXT
            )
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_pauses_book_id ON pauses(book_id)")
        
        # Settings table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                modified_at INTEGER NOT NULL
            )
        """)
        
        # Book Types table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS book_types (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT UNIQUE NOT NULL,
                color TEXT NOT NULL,
                bubble_color TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                modified_at INTEGER NOT NULL
            )
        """)
        
        # Create indexes
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_books_date_begun 
            ON books(date_begun)
        """)
        
        cursor.execute("""
            CREATE INDEX IF NOT EXISTS idx_books_all_time_number 
            ON books(all_time_number)
        """)
        
        # Seed default book types if none exist
        cursor.execute("SELECT COUNT(*) FROM book_types")
        if cursor.fetchone()[0] == 0:
            now = int(time.time())
            cursor.execute("""
                INSERT INTO book_types (name, color, bubble_color, created_at, modified_at)
                VALUES (?, ?, ?, ?, ?)
            """, ('Fiction', '#D4C5E0', '#F3EDF7', now, now))
            cursor.execute("""
                INSERT INTO book_types (name, color, bubble_color, created_at, modified_at)
                VALUES (?, ?, ?, ?, ?)
            """, ('Non-Fict', '#9FCFC0', '#E0F2EE', now, now))
        
        self.conn.commit()
    
    def _migrate_books_for_shelf(self) -> None:
        """
        Bring a books table from before the shelf (date_begun and pages were
        required) up to date. SQLite cannot drop NOT NULL from a column, so the
        table is rebuilt and the rows copied over, in one transaction. A copy
        of the database is left beside it first.
        """
        def columns() -> dict[str, int]:
            return {row[1]: row[3] for row in self.conn.execute("PRAGMA table_info(books)")}
        
        def up_to_date() -> bool:
            cols = columns()
            return 'shelved_at' in cols and not cols['date_begun'] and not cols['pages']
        
        if up_to_date():
            return
        
        self.conn.commit()
        stamp = datetime.now().strftime('%Y-%m-%d_%H%M%S')
        copy = sqlite3.connect(f'{self.db_path}.before-shelf-{stamp}')
        try:
            self.conn.backup(copy)
        finally:
            copy.close()
        
        # Dropping the old table must not disturb rows that point at it, and
        # this pragma only takes effect outside a transaction
        self.conn.execute("PRAGMA foreign_keys = OFF")
        try:
            self.conn.execute("BEGIN IMMEDIATE")
            if not up_to_date():
                self.conn.execute("DROP TABLE IF EXISTS books_new")
                self.conn.execute(BOOKS_TABLE.format(name='books_new'))
                new = {row[1] for row in self.conn.execute("PRAGMA table_info(books_new)")}
                shared = ', '.join(c for c in columns() if c in new)
                self.conn.execute(f"INSERT INTO books_new ({shared}) SELECT {shared} FROM books")
                self.conn.execute("DROP TABLE books")
                self.conn.execute("ALTER TABLE books_new RENAME TO books")
            self.conn.commit()
        except Exception:
            self.conn.rollback()
            raise
        finally:
            self.conn.execute("PRAGMA foreign_keys = ON")
    
    # =========================================================================
    # BOOK CRUD OPERATIONS
    # =========================================================================
    
    def next_book_id(self) -> int:
        """The id the next book will probably get. Only for show: it picks the
        cloth cover the add form previews, so the book keeps it once added."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM books")
        return cursor.fetchone()[0]
    
    def add_book(self, title: str, author: str = '', pages: Optional[int] = None, 
                 date_begun: Optional[date] = None, date_finished: Optional[date] = None,
                 days_paused: int = 0, rating: int = 0, 
                 did_not_finish: bool = False, notes: str = '',
                 type_id: Optional[int] = None, pages_completed: Optional[int] = None,
                 subtitle: str = '', isbn: Optional[str] = None,
                 cover_filename: Optional[str] = None) -> int:
        """
        Add a new book to the database. With no date_begun it goes on the
        shelf, and gets its numbers when it is started.
        
        Returns:
            The ID of the newly created book.
        """
        cursor = self.conn.cursor()
        now = int(time.time())
        
        # Convert dates to timestamps
        begun_ts = _to_timestamp(date_begun) if date_begun else None
        finished_ts = None
        if date_finished:
            finished_ts = _to_timestamp(date_finished)
        
        # Calculate book numbers
        all_time_number = self._get_next_all_time_number() if date_begun else None
        yearly_number = self._get_next_yearly_number(date_begun.year) if date_begun else None
        
        cursor.execute("""
            INSERT INTO books (
                title, subtitle, author, pages, date_begun, date_finished,
                days_paused, rating, did_not_finish, notes,
                all_time_number, yearly_number,
                type_id, pages_completed, isbn, cover_filename,
                shelved_at, created_at, modified_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            title, subtitle, author, pages, begun_ts, finished_ts,
            days_paused, rating, 1 if did_not_finish else 0, notes,
            all_time_number, yearly_number,
            type_id, pages_completed, isbn, cover_filename,
            None if date_begun else now, now, now
        ))
        
        self.conn.commit()
        return cursor.lastrowid
    
    _BOOK_SELECT = """
        SELECT b.*, bt.name as type_name, bt.color as type_color, bt.bubble_color as type_bubble
        FROM books b
        LEFT JOIN book_types bt ON b.type_id = bt.id
    """
    
    def _get_pauses(self, book_id: Optional[int] = None) -> dict[int, list[dict]]:
        """Pauses by book id, each {'id', 'from': date, 'to': date or None}, oldest first."""
        query = "SELECT id, book_id, paused_on, resumed_on FROM pauses"
        args: tuple = ()
        if book_id is not None:
            query += " WHERE book_id = ?"
            args = (book_id,)
        pauses: dict[int, list[dict]] = {}
        # A pause still going on sorts after one that began and ended that day
        for pid, bid, off, on in self.conn.execute(
                query + " ORDER BY paused_on, resumed_on IS NULL, resumed_on, id", args):
            pauses.setdefault(bid, []).append({
                'id': pid,
                'from': date.fromisoformat(off),
                'to': date.fromisoformat(on) if on else None,
            })
        return pauses
    
    def get_book(self, book_id: int) -> Optional[dict]:
        """Get a single book by ID."""
        cursor = self.conn.cursor()
        cursor.execute(self._BOOK_SELECT + " WHERE b.id = ?", (book_id,))
        row = cursor.fetchone()
        
        if row:
            return self._row_to_book(row, cursor.description,
                                     self._get_pauses(book_id).get(book_id, []))
        return None
    
    def get_all_books(self) -> list[dict]:
        """Get every book that has been started, latest begun first."""
        return self._get_books("""
            WHERE b.date_begun IS NOT NULL
            ORDER BY b.date_begun DESC, b.id DESC
        """)
    
    def get_shelf(self) -> list[dict]:
        """Get the books on the shelf, latest arrival first."""
        return self._get_books("""
            WHERE b.date_begun IS NULL
            ORDER BY b.shelved_at DESC, b.id DESC
        """)
    
    def _get_books(self, where: str) -> list[dict]:
        cursor = self.conn.cursor()
        cursor.execute(self._BOOK_SELECT + where)
        pauses = self._get_pauses()
        return [self._row_to_book(row, cursor.description, pauses.get(row[0], []))
                for row in cursor.fetchall()]
    
    def get_books_by_year(self) -> dict[int, list[dict]]:
        """
        Get all books grouped by year (based on date_begun).
        
        Returns:
            Dict with years as keys, list of books as values.
            Years are sorted descending (most recent first).
        """
        books = self.get_all_books()
        
        # Group by year
        by_year = {}
        for book in books:
            year = book['year']
            if year not in by_year:
                by_year[year] = []
            by_year[year].append(book)
        
        # Sort years descending
        return dict(sorted(by_year.items(), reverse=True))
    
    def update_book(self, book_id: int, **kwargs) -> bool:
        """
        Update a book's fields.
        
        Args:
            book_id: The book ID to update.
            **kwargs: Fields to update (title, author, pages, etc.)
        
        Returns:
            True if successful, False if book not found.
        """
        cursor = self.conn.cursor()
        
        # Build UPDATE statement dynamically
        allowed_fields = {
            'title', 'subtitle', 'author', 'pages', 'date_begun', 'date_finished',
            'days_paused', 'rating', 'did_not_finish', 'notes', 'type_id',
            'pages_completed', 'isbn', 'cover_filename'
        }
        
        updates = []
        values = []
        
        # A book's yearly number belongs to the year it was begun. If the
        # begun date moves to a different year, give it the next free number
        # in the new year rather than keeping one from the old year.
        new_begun = kwargs.get('date_begun')
        if isinstance(new_begun, date):
            cursor.execute("SELECT date_begun FROM books WHERE id = ?", (book_id,))
            row = cursor.fetchone()
            if row and row[0] is None:
                updates += ["all_time_number = ?", "yearly_number = ?", "shelved_at = NULL"]
                values += [self._get_next_all_time_number(),
                           self._get_next_yearly_number(new_begun.year)]
            elif row and datetime.fromtimestamp(row[0]).year != new_begun.year:
                updates.append("yearly_number = ?")
                values.append(self._get_next_yearly_number(new_begun.year))
        
        for key, value in kwargs.items():
            if key not in allowed_fields:
                continue
            
            # Convert dates to timestamps
            if key in ('date_begun', 'date_finished') and value:
                if isinstance(value, date):
                    value = _to_timestamp(value)
            
            # Convert bool to int
            if key == 'did_not_finish':
                value = 1 if value else 0
            
            updates.append(f"{key} = ?")
            values.append(value)
        
        if not updates:
            return False
        
        # Add modified_at
        updates.append("modified_at = ?")
        values.append(int(time.time()))
        
        # Add book_id for WHERE clause
        values.append(book_id)
        
        cursor.execute(f"""
            UPDATE books 
            SET {', '.join(updates)}
            WHERE id = ?
        """, values)
        
        self.conn.commit()
        return cursor.rowcount > 0
    
    def delete_book(self, book_id: int) -> bool:
        """Delete a book by ID."""
        cursor = self.conn.cursor()
        cursor.execute("DELETE FROM books WHERE id = ?", (book_id,))
        self.conn.commit()
        return cursor.rowcount > 0
    
    # =========================================================================
    # MOVING A BOOK ALONG: start, pause, resume, finish, back to the shelf
    # Each returns False, changing nothing, if the book is not in a state the
    # move makes sense from (a stale page, a button pressed twice).
    # =========================================================================
    
    def start_book(self, book_id: int, on: Optional[date] = None) -> bool:
        """Take a book off the shelf and start reading it."""
        book = self.get_book(book_id)
        if not book or book['status'] != 'shelf':
            return False
        return self.update_book(book_id, date_begun=on or date.today())
    
    def pause_book(self, book_id: int, on: Optional[date] = None) -> bool:
        """Set a book aside, keeping its place, dates and numbers."""
        on = on or date.today()
        book = self.get_book(book_id)
        if not book or book['status'] != 'reading' or on < book['date_begun_date']:
            return False
        last = book['pauses'][-1] if book['pauses'] else None
        if last and on < last['to']:
            return False
        if last and on == last['to']:
            # Picked up and put down again the same day: the same pause
            self.conn.execute("UPDATE pauses SET resumed_on = NULL WHERE id = ?", (last['id'],))
        else:
            self.conn.execute("INSERT INTO pauses (book_id, paused_on) VALUES (?, ?)",
                              (book_id, on.isoformat()))
        return self._touch(book_id)
    
    def resume_book(self, book_id: int, on: Optional[date] = None) -> bool:
        """Pick a paused book back up."""
        on = on or date.today()
        book = self.get_book(book_id)
        if not book or book['status'] != 'paused' or on < book['pauses'][-1]['from']:
            return False
        self._close_pause(book['pauses'][-1], on)
        return self._touch(book_id)
    
    def finish_book(self, book_id: int, on: Optional[date] = None, rating: int = 0,
                    pages: Optional[int] = None, did_not_finish: bool = False,
                    pages_completed: Optional[int] = None) -> bool:
        """Mark a book finished, or given up on. A pause still going on ends that day."""
        on = on or date.today()
        book = self.get_book(book_id)
        if not book or book['status'] not in ('reading', 'paused') or on < book['date_begun_date']:
            return False
        if any(on < (p['to'] or p['from']) for p in book['pauses']):
            return False
        changes: dict = {
            'date_finished': on,
            'did_not_finish': did_not_finish,
            'rating': 0 if did_not_finish else rating,
            'pages_completed': pages_completed if did_not_finish else None,
        }
        if pages:
            changes['pages'] = pages
        if book['status'] == 'paused':
            self._close_pause(book['pauses'][-1], on)
        return self.update_book(book_id, **changes)
    
    def shelve_book(self, book_id: int) -> bool:
        """
        Put a book back on the shelf as if it had never been started: its dates,
        numbers, pauses and rating go. What describes the book itself, its cover
        and its notes stay.
        """
        book = self.get_book(book_id)
        if not book or book['status'] == 'shelf':
            return False
        self.conn.execute("DELETE FROM pauses WHERE book_id = ?", (book_id,))
        self.conn.execute("""
            UPDATE books
            SET date_begun = NULL, date_finished = NULL, days_paused = 0, rating = 0,
                did_not_finish = 0, pages_completed = NULL,
                all_time_number = NULL, yearly_number = NULL, shelved_at = ?
            WHERE id = ?
        """, (int(time.time()), book_id))
        return self._touch(book_id)
    
    def set_pauses(self, book_id: int, pauses: list[tuple[date, Optional[date]]]) -> None:
        """Replace a book's pauses with (paused_on, resumed_on) pairs."""
        self.conn.execute("DELETE FROM pauses WHERE book_id = ?", (book_id,))
        self.conn.executemany(
            "INSERT INTO pauses (book_id, paused_on, resumed_on) VALUES (?, ?, ?)",
            [(book_id, off.isoformat(), on.isoformat() if on else None) for off, on in pauses])
        self._touch(book_id)
    
    def _close_pause(self, pause: dict, on: date) -> None:
        """End a pause. One that ends the day it began never happened."""
        if on == pause['from']:
            self.conn.execute("DELETE FROM pauses WHERE id = ?", (pause['id'],))
        else:
            self.conn.execute("UPDATE pauses SET resumed_on = ? WHERE id = ?",
                              (on.isoformat(), pause['id']))
    
    def _touch(self, book_id: int) -> bool:
        self.conn.execute("UPDATE books SET modified_at = ? WHERE id = ?",
                          (int(time.time()), book_id))
        self.conn.commit()
        return True
    
    # =========================================================================
    # BOOK TYPE OPERATIONS
    # =========================================================================
    
    def get_all_book_types_with_counts(self) -> list[dict]:
        """Get all book types with book counts in a single query."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT bt.*, COUNT(b.id) as book_count
            FROM book_types bt
            LEFT JOIN books b ON b.type_id = bt.id
            GROUP BY bt.id
            ORDER BY bt.name
        """)
        rows = cursor.fetchall()
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in rows]

    def get_all_book_types(self) -> list[dict]:
        """Get all book types."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM book_types ORDER BY name")
        rows = cursor.fetchall()
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in rows]

    def get_book_types_for_dropdown(self) -> list[dict]:
        """Get book types ordered by usage frequency (most used first), then alphabetically."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT bt.*, COUNT(b.id) as book_count
            FROM book_types bt
            LEFT JOIN books b ON b.type_id = bt.id
            GROUP BY bt.id
            ORDER BY book_count DESC, bt.name ASC
        """)
        rows = cursor.fetchall()
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in rows]
    
    def get_book_type(self, type_id: int) -> Optional[dict]:
        """Get a single book type by ID."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT * FROM book_types WHERE id = ?", (type_id,))
        row = cursor.fetchone()
        if row:
            columns = [desc[0] for desc in cursor.description]
            return dict(zip(columns, row))
        return None
    
    def add_book_type(self, name: str, color: str, bubble_color: str) -> int:
        """Add a new book type."""
        cursor = self.conn.cursor()
        now = int(time.time())
        cursor.execute("""
            INSERT INTO book_types (name, color, bubble_color, created_at, modified_at)
            VALUES (?, ?, ?, ?, ?)
        """, (name, color, bubble_color, now, now))
        self.conn.commit()
        return cursor.lastrowid
    
    def update_book_type(self, type_id: int, name: Optional[str] = None, 
                         color: Optional[str] = None, bubble_color: Optional[str] = None) -> bool:
        """Update a book type."""
        cursor = self.conn.cursor()
        now = int(time.time())
        
        updates = ['modified_at = ?']
        values = [now]
        
        if name is not None:
            updates.append('name = ?')
            values.append(name)
        if color is not None:
            updates.append('color = ?')
            values.append(color)
        if bubble_color is not None:
            updates.append('bubble_color = ?')
            values.append(bubble_color)
        
        values.append(type_id)
        cursor.execute(f"""
            UPDATE book_types SET {', '.join(updates)} WHERE id = ?
        """, values)
        self.conn.commit()
        return cursor.rowcount > 0
    
    def delete_book_type(self, type_id: int) -> bool:
        """Delete a book type (only if no books assigned)."""
        cursor = self.conn.cursor()
        # Check if any books use this type
        cursor.execute("SELECT COUNT(*) FROM books WHERE type_id = ?", (type_id,))
        if cursor.fetchone()[0] > 0:
            return False
        # Check if this is the last type
        cursor.execute("SELECT COUNT(*) FROM book_types")
        if cursor.fetchone()[0] <= 1:
            return False
        cursor.execute("DELETE FROM book_types WHERE id = ?", (type_id,))
        self.conn.commit()
        return cursor.rowcount > 0
    
    def get_books_count_by_type(self, type_id: int) -> int:
        """Get number of books assigned to a type."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM books WHERE type_id = ?", (type_id,))
        return cursor.fetchone()[0]

    def get_books_by_type_stats(self, limit: int = 6) -> list[dict]:
        """Get book counts by type for chart, ordered by count descending."""
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT bt.name, bt.color, COUNT(b.id) as book_count
            FROM book_types bt
            LEFT JOIN books b ON b.type_id = bt.id AND b.date_begun IS NOT NULL
            GROUP BY bt.id
            ORDER BY book_count DESC
            LIMIT ?
        """, (limit,))
        return [{'name': row[0], 'color': row[1], 'count': row[2]} for row in cursor.fetchall()]

    def get_books_by_rating_stats(self) -> list[dict]:
        """Get all-time book counts by rating for chart, ordered 5 (best) to 1.

        Unrated books (rating 0, including in-progress books) are excluded.
        All five tiers are always returned, even with a count of zero, so the
        chart shows the full rating scale.
        """
        cursor = self.conn.cursor()
        cursor.execute("""
            SELECT rating, COUNT(*) FROM books
            WHERE rating BETWEEN 1 AND 5
            GROUP BY rating
        """)
        counts = {row[0]: row[1] for row in cursor.fetchall()}
        return [{'rating': r, 'count': counts.get(r, 0)} for r in range(5, 0, -1)]

    # =========================================================================
    # SETTINGS
    # =========================================================================
    
    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        """Get a setting value."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row[0] if row else default
    
    def get_settings(self, defaults: dict[str, str]) -> dict[str, str]:
        """Get several settings in one query: {key: stored value or its default}."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT key, value FROM settings")
        stored = dict(cursor.fetchall())
        return {key: stored.get(key, default) for key, default in defaults.items()}
    
    def set_setting(self, key: str, value: str) -> None:
        """Set a setting value. One that is already so is left alone."""
        if self.get_setting(key) == value:
            return
        cursor = self.conn.cursor()
        now = int(time.time())
        
        cursor.execute("""
            INSERT INTO settings (key, value, modified_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = ?, modified_at = ?
        """, (key, value, now, value, now))
        
        self.conn.commit()
    
    # =========================================================================
    # STATISTICS
    # =========================================================================
    
    def get_stats(self) -> dict:
        """Get reading statistics for the dashboard."""
        cursor = self.conn.cursor()
        current_year = datetime.now().year
        
        # Total books
        cursor.execute("SELECT COUNT(*) FROM books WHERE date_begun IS NOT NULL")
        total_books = cursor.fetchone()[0]
        
        # Books this year
        year_start = int(datetime(current_year, 1, 1).timestamp())
        cursor.execute("""
            SELECT COUNT(*) FROM books 
            WHERE date_begun >= ?
        """, (year_start,))
        books_this_year = cursor.fetchone()[0]
        
        # Total pages this year (only count completed books or DNF books)
        # In-progress books (no date_finished, not DNF) are not counted
        cursor.execute("""
            SELECT COALESCE(SUM(
                CASE 
                    WHEN did_not_finish = 1 THEN COALESCE(pages_completed, 0)
                    WHEN date_finished IS NOT NULL THEN pages
                    ELSE 0 
                END
            ), 0) FROM books 
            WHERE date_begun >= ?
        """, (year_start,))
        pages_this_year = cursor.fetchone()[0]
        
        # Total pages all time (only count completed books or DNF books)
        cursor.execute("""
            SELECT COALESCE(SUM(
                CASE 
                    WHEN did_not_finish = 1 THEN COALESCE(pages_completed, 0)
                    WHEN date_finished IS NOT NULL THEN pages
                    ELSE 0 
                END
            ), 0) FROM books
        """)
        total_pages = cursor.fetchone()[0]
        
        # Average days of reading to finish a book (completed books only)
        books = self.get_all_books()
        spans = [b['active_days'] for b in books if b['status'] == 'finished']
        avg_days = round(sum(spans) / len(spans), 1) if spans else 0
        
        # Currently reading (started, not finished, not paused)
        currently_reading = sum(b['status'] == 'reading' for b in books)
        
        return {
            'total_books': total_books,
            'books_this_year': books_this_year,
            'pages_this_year': pages_this_year,
            'total_pages': total_pages,
            'avg_days_to_finish': avg_days,
            'currently_reading': currently_reading
        }
    
    def get_books_per_month(self, months: int = 12) -> list[dict]:
        """
        Get books finished per month for the last N months.
        
        Args:
            months: Number of months to include (default 12)
            
        Returns:
            List of dicts with 'month', 'year', 'label', and 'count' keys,
            ordered from oldest to newest.
        """
        cursor = self.conn.cursor()
        
        # Calculate the start date (beginning of month, N months ago)
        now = datetime.now()
        
        results = []
        for i in range(months - 1, -1, -1):
            # Calculate month/year for this slot
            month_offset = now.month - 1 - i
            year = now.year + (month_offset // 12)
            month = (month_offset % 12) + 1
            
            # Get timestamp range for this month
            month_start = int(datetime(year, month, 1).timestamp())
            if month == 12:
                month_end = int(datetime(year + 1, 1, 1).timestamp())
            else:
                month_end = int(datetime(year, month + 1, 1).timestamp())
            
            # Count books finished in this month
            cursor.execute("""
                SELECT COUNT(*) FROM books 
                WHERE date_finished >= ? AND date_finished < ?
                AND did_not_finish = 0
            """, (month_start, month_end))
            count = cursor.fetchone()[0]
            
            # Create short month label
            month_label = datetime(year, month, 1).strftime('%b')
            
            results.append({
                'month': month,
                'year': year,
                'label': month_label,
                'count': count
            })
        
        return results
    
    def get_avg_pages_per_day_by_month(self, months: int = 12) -> list[dict]:
        """
        Get average pages per day for books finished in each of the last N months.
        
        Args:
            months: Number of months to include (default 12)
            
        Returns:
            List of dicts with 'month', 'year', 'label', and 'avg' keys,
            ordered from oldest to newest.
        """
        now = datetime.now()
        
        # Each finished book's own pace, by the month it was finished
        paces: dict[tuple[int, int], list[float]] = {}
        for book in self.get_all_books():
            if book['status'] == 'finished' and book['pages']:
                done = book['date_finished_date']
                paces.setdefault((done.year, done.month), []).append(
                    book['pages'] / book['active_days'])
        
        results = []
        for i in range(months - 1, -1, -1):
            # Calculate month/year for this slot
            month_offset = now.month - 1 - i
            year = now.year + (month_offset // 12)
            month = (month_offset % 12) + 1
            month_paces = paces.get((year, month))
            
            results.append({
                'month': month,
                'year': year,
                'label': datetime(year, month, 1).strftime('%b'),
                'avg': round(sum(month_paces) / len(month_paces), 1) if month_paces else 0
            })
        
        return results
    
    def get_pages_per_month(self, months: int = 12) -> list[dict]:
        """
        Get total pages read per month for the last N months.

        Unlike get_books_per_month (which counts each book in its finish month),
        each book's pages are distributed across the calendar months its reading
        spanned, proportional to the days in each month — so a book read 25% in
        June and 75% in July contributes pages to both months in that ratio.

        Finished books contribute their full page count; did-not-finish books
        contribute pages_completed. In-progress books (no finish date) are excluded
        because their final page total isn't yet known.

        Returns:
            List of dicts with 'month', 'year', 'label', and 'pages' keys,
            ordered from oldest to newest.
        """
        now = datetime.now()

        # Build the ordered month slots and a (year, month) -> total accumulator
        slots: list[tuple[int, int]] = []
        totals: dict[tuple[int, int], float] = {}
        for i in range(months - 1, -1, -1):
            month_offset = now.month - 1 - i
            year = now.year + (month_offset // 12)
            month = (month_offset % 12) + 1
            slots.append((year, month))
            totals[(year, month)] = 0.0

        # Pull every book with both a begun and finished date, then attribute its
        # pages across months. A book spanning outside the window still contributes
        # its in-window months; out-of-window months are simply dropped below.
        for book in self.get_all_books():
            if not book['date_finished_date']:
                continue
            page_count = (book['pages_completed'] if book['did_not_finish'] else book['pages']) or 0
            if page_count <= 0:
                continue
            pauses = [(p['from'], p['to']) for p in book['pauses'] if p['to']]
            for ym, attributed in distribute_pages_across_months(
                    book['date_begun_date'], book['date_finished_date'],
                    page_count, pauses).items():
                if ym in totals:
                    totals[ym] += attributed

        results = []
        for (year, month) in slots:
            results.append({
                'month': month,
                'year': year,
                'label': datetime(year, month, 1).strftime('%b'),
                'pages': round(totals[(year, month)])
            })

        return results
    
    # =========================================================================
    # HELPER METHODS
    # =========================================================================
    
    def _get_next_all_time_number(self) -> int:
        """Get the next all-time book number."""
        cursor = self.conn.cursor()
        cursor.execute("SELECT MAX(all_time_number) FROM books")
        result = cursor.fetchone()[0]
        return (result or 0) + 1
    
    def _get_next_yearly_number(self, year: int) -> int:
        """Get the next yearly book number for a given year."""
        cursor = self.conn.cursor()
        year_start = int(datetime(year, 1, 1).timestamp())
        year_end = int(datetime(year + 1, 1, 1).timestamp())
        
        cursor.execute("""
            SELECT MAX(yearly_number) FROM books 
            WHERE date_begun >= ? AND date_begun < ?
        """, (year_start, year_end))
        
        result = cursor.fetchone()[0]
        return (result or 0) + 1
    
    def _row_to_book(self, row, description, pauses: list[dict]) -> dict:
        """Convert a database row to a book dictionary."""
        columns = [col[0] for col in description]
        book = dict(zip(columns, row))
        book['did_not_finish'] = bool(book['did_not_finish'])
        book['pauses'] = pauses
        
        # Convert timestamps to dates
        begun = finished = None
        if book['date_begun'] is not None:
            begun = datetime.fromtimestamp(book['date_begun']).date()
        if book['date_finished'] is not None:
            finished = datetime.fromtimestamp(book['date_finished']).date()
        book['date_begun_date'] = begun
        book['date_finished_date'] = finished
        book['year'] = begun.year if begun else None
        
        still_paused = bool(pauses) and pauses[-1]['to'] is None
        if not begun:
            book['status'] = 'shelf'
        elif book['did_not_finish']:
            book['status'] = 'abandoned'
        elif finished:
            book['status'] = 'finished'
        else:
            book['status'] = 'paused' if still_paused else 'reading'
        
        # Days off: the pauses, plus the count typed in by hand (which is all
        # there was before pauses had dates). The day of a pause is a day off,
        # the day of the return is a day of reading.
        book['paused_days'] = (book['days_paused'] or 0) + sum(
            (p['to'] - p['from']).days for p in pauses if p['to'])
        
        # total_days:   begun to finished, both included; None until finished
        # active_days:  the same less the days off, at least 1
        # days_so_far:  days of reading up to today, or to the pause
        book['total_days'] = book['active_days'] = None
        book['days_so_far'] = book['pages_per_day'] = None
        if begun and finished:
            book['total_days'] = (finished - begun).days + 1
            book['active_days'] = max(1, book['total_days'] - book['paused_days'])
            read = book['pages']
            if book['did_not_finish'] and book['pages_completed']:
                read = book['pages_completed']
            if read:
                book['pages_per_day'] = read // book['active_days']
        elif begun:
            until = pauses[-1]['from'] if still_paused else date.today() + timedelta(days=1)
            book['days_so_far'] = max(1, (until - begun).days - book['paused_days'])
        
        return book
    
    # =========================================================================
    # PASSWORD MANAGEMENT
    # =========================================================================
    
    def verify_password(self, password: str) -> bool:
        """Verify the master password.
        
        Supports both legacy SHA-256 hashes (64-char hex) and modern
        PBKDF2 hashes (pbkdf2:iterations:salt:hash). Legacy hashes are
        automatically upgraded to PBKDF2 on successful verification.
        """
        stored_hash = self.get_setting('password_hash')
        if not stored_hash:
            return False
        
        if stored_hash.startswith('pbkdf2:'):
            # Modern PBKDF2 format
            parts = stored_hash.split(':')
            if len(parts) != 4:
                return False
            _, iterations, salt_hex, hash_hex = parts
            test_hash = hashlib.pbkdf2_hmac(
                'sha256',
                password.encode(),
                bytes.fromhex(salt_hex),
                int(iterations)
            ).hex()
            return hmac.compare_digest(test_hash, hash_hex)
        else:
            # Legacy SHA-256 format — verify then auto-migrate
            test_hash = hashlib.sha256(password.encode()).hexdigest()
            if hmac.compare_digest(test_hash, stored_hash):
                # Upgrade to PBKDF2 on successful login
                self.set_password(password)
                return True
            return False
    
    def set_password(self, password: str) -> None:
        """Set or change the master password using PBKDF2-HMAC-SHA256."""
        salt = os.urandom(16)
        iterations = 600_000
        password_hash = hashlib.pbkdf2_hmac(
            'sha256',
            password.encode(),
            salt,
            iterations
        ).hex()
        stored = f'pbkdf2:{iterations}:{salt.hex()}:{password_hash}'
        self.set_setting('password_hash', stored)
    
    def has_password(self) -> bool:
        """Check if a password has been set."""
        return self.get_setting('password_hash') is not None
    
    def checkpoint(self) -> None:
        """Flush WAL to main database file (if WAL mode is enabled)."""
        if self.conn:
            try:
                self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.OperationalError:
                pass  # Not in WAL mode, ignore
