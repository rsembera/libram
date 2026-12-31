#!/usr/bin/env python3
"""
Tests for the shelf, pauses, and the upgrade of a database from before them.
A plain script (./venv/bin/python test_shelf_and_pauses.py); temp files only.
"""

import os
import sqlite3
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import testguard  # noqa: E402,F401 - before any project import

from core.database import Database, _to_timestamp, distribute_pages_across_months  # noqa: E402

results = []


def check(name, got, expected=True):
    ok = got == expected
    results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}: {name}" + ('' if ok else f'\n        got {got!r}, expected {expected!r}'))


def fresh(folder, name='libram.db'):
    return Database(os.path.join(folder, name)).connect()


# The books table exactly as v1.2 left it on a database with some history
OLD_BOOKS = """
    CREATE TABLE books (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL, author TEXT NOT NULL, pages INTEGER NOT NULL,
        date_begun INTEGER NOT NULL, date_finished INTEGER,
        days_paused INTEGER DEFAULT 0, rating INTEGER DEFAULT 0,
        did_not_finish INTEGER DEFAULT 0, notes TEXT DEFAULT '',
        all_time_number INTEGER, yearly_number INTEGER,
        created_at INTEGER NOT NULL, modified_at INTEGER NOT NULL,
        type_id INTEGER REFERENCES book_types(id), pages_completed INTEGER,
        subtitle TEXT DEFAULT '', cover_filename TEXT, isbn TEXT)
"""


def check_upgrade(folder):
    print('\nUpgrading an old database')
    path = os.path.join(folder, 'old.db')
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE book_types (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL,"
                " color TEXT NOT NULL, bubble_color TEXT NOT NULL, created_at INTEGER NOT NULL, modified_at INTEGER NOT NULL)")
    old.execute("INSERT INTO book_types VALUES (1, 'Fiction', '#D4C5E0', '#F3EDF7', 1, 1)")
    old.execute(OLD_BOOKS)
    for i in range(1, 6):
        old.execute("INSERT INTO books (id, title, author, pages, date_begun, date_finished, days_paused, rating,"
                    " notes, all_time_number, yearly_number, created_at, modified_at, type_id, subtitle)"
                    " VALUES (?, ?, 'A', 100, ?, ?, 2, 4, 'n', ?, ?, 11, 22, 1, 's')",
                    (i, f'Book {i}', _to_timestamp(date(2026, i, 1)),
                     _to_timestamp(date(2026, i, 10)) if i < 5 else None, i, i))
    old.execute("DELETE FROM books WHERE id = 3")
    old.commit()
    columns = [r[1] for r in old.execute("PRAGMA table_info(books)")]
    before = old.execute(f"SELECT {', '.join(columns)} FROM books ORDER BY id").fetchall()
    old.close()

    db = Database(path).connect()
    after = db.conn.execute(f"SELECT {', '.join(columns)} FROM books ORDER BY id").fetchall()
    check('every value of every book survives', after, before)
    check('foreign keys are sound', db.conn.execute("PRAGMA foreign_key_check").fetchall(), [])
    check('foreign keys are on again', db.conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
    check('typed-in paused days still count', db.get_book(1)['active_days'], 8)
    check('a book can go on the shelf now', db.get_book(db.add_book('New'))['status'], 'shelf')
    copies = [f for f in os.listdir(folder) if f.startswith('old.db.before-shelf-')]
    check('a copy of the old database is left beside it', len(copies), 1)
    copy = sqlite3.connect(os.path.join(folder, copies[0]))
    check('the copy holds the old books', copy.execute("SELECT COUNT(*) FROM books").fetchone()[0], 4)
    copy.close()
    db.close()

    Database.reset_schema_cache()
    Database(path).connect().close()
    copies = [f for f in os.listdir(folder) if f.startswith('old.db.before-shelf-')]
    check('an upgraded database is left alone', len(copies), 1)


def check_shelf(folder):
    print('\nThe shelf')
    db = fresh(folder)
    read = db.add_book('Read', 'A', 100, date(2026, 1, 1), date(2026, 1, 10))
    shelf = db.add_book('Bought')
    book = db.get_book(shelf)
    check('only a title is needed', (book['status'], book['author'], book['pages']), ('shelf', '', None))
    check('no numbers on the shelf', (book['all_time_number'], book['yearly_number']), (None, None))
    check('the shelf is not the timeline', [b['id'] for b in db.get_all_books()], [read])
    check('the shelf is not in the totals', db.get_stats()['total_books'], 1)
    check('nor in the types chart', sum(t['count'] for t in db.get_books_by_type_stats()), 0)

    check('starting it', db.start_book(shelf, date(2026, 2, 1)))
    book = db.get_book(shelf)
    check('gives it the next numbers',
          (book['status'], book['all_time_number'], book['yearly_number']), ('reading', 2, 2))
    check('starting twice does nothing', db.start_book(shelf), False)
    check('numbers unchanged by that', db.get_book(shelf)['all_time_number'], 2)

    db.update_book(shelf, notes='Keep me', rating=3, days_paused=4)
    db.pause_book(shelf, date(2026, 2, 5))
    check('back to the shelf', db.shelve_book(shelf))
    book = db.get_book(shelf)
    check('wipes the reading', [book[k] for k in ('date_begun', 'date_finished', 'days_paused', 'rating',
                                                 'all_time_number', 'yearly_number', 'pauses')],
          [None, None, 0, 0, None, None, []])
    check('keeps the notes', book['notes'], 'Keep me')
    check('cannot be paused there', db.pause_book(shelf), False)
    check('nor finished', db.finish_book(shelf), False)
    db.close()


def check_pauses(folder):
    print('\nPauses')
    db = fresh(folder, 'pauses.db')
    b = db.add_book('W', 'L', 300, date(2026, 11, 1))
    check('pause', db.pause_book(b, date(2026, 11, 11)))
    book = db.get_book(b)
    check('ten days read before it', (book['status'], book['days_so_far']), ('paused', 10))
    check('pausing twice does nothing', db.pause_book(b, date(2026, 11, 12)), False)
    check('cannot resume before the pause', db.resume_book(b, date(2026, 11, 10)), False)
    check('resume', db.resume_book(b, date(2026, 11, 21)))
    check('ten days off', db.get_book(b)['paused_days'], 10)
    check('put down again the day it was picked up', db.pause_book(b, date(2026, 11, 21)))
    check('is one pause, not two', len(db.get_book(b)['pauses']), 1)
    db.resume_book(b, date(2026, 11, 21))
    db.pause_book(b, date(2026, 11, 25))
    db.resume_book(b, date(2026, 11, 25))
    check('a pause undone the same day leaves no trace', len(db.get_book(b)['pauses']), 1)
    check('finish', db.finish_book(b, date(2026, 11, 30), rating=5))
    book = db.get_book(b)
    check('30 days, 10 of them off', (book['total_days'], book['active_days'], book['pages_per_day']), (30, 20, 15))
    check('a finished book is not reading', db.get_stats()['currently_reading'], 0)

    c = db.add_book('C', 'L', 100, date(2026, 5, 1))
    db.pause_book(c, date(2026, 5, 11))
    check('cannot finish before the pause began', db.finish_book(c, date(2026, 5, 9)), False)
    check('and is still paused after that', db.get_book(c)['status'], 'paused')
    check('finishing a paused book ends the pause', db.finish_book(c, date(2026, 5, 20)))
    check('that day', db.get_book(c)['pauses'][0]['to'], date(2026, 5, 20))

    d = db.add_book('D', '', None, date(2026, 6, 1))
    db.finish_book(d, date(2026, 6, 4), rating=5, pages=80, did_not_finish=True, pages_completed=12)
    book = db.get_book(d)
    check('giving up: no rating, pages kept',
          (book['status'], book['rating'], book['pages'], book['pages_completed']), ('abandoned', 0, 80, 12))
    db.pause_book(b)
    db.delete_book(b)
    check('deleting a book deletes its pauses',
          db.conn.execute("SELECT COUNT(*) FROM pauses WHERE book_id = ?", (b,)).fetchone()[0], 0)

    today = db.add_book('Today', '', None, date.today() - timedelta(days=2))
    check('day count includes today', db.get_book(today)['days_so_far'], 3)
    db.close()


def check_months():
    print('\nPages by month')
    # Read June 21-30, off all July, back August 1-10
    split = distribute_pages_across_months(date(2026, 6, 21), date(2026, 8, 10), 200,
                                           [(date(2026, 7, 1), date(2026, 8, 1))])
    check('a paused month gets no pages', split, {(2026, 6): 100.0, (2026, 8): 100.0})
    split = distribute_pages_across_months(date(2026, 6, 1), date(2026, 6, 1), 50,
                                           [(date(2026, 5, 1), date(2026, 7, 1))])
    check('pages are never lost', sum(split.values()), 50.0)


def check_pages(folder):
    """The routes, through Flask's test client, on a database of their own."""
    print('\nThe pages')
    os.environ['LIBRAM_DB_PATH'] = os.path.join(folder, 'web.db')
    import web.app as webapp
    app = webapp.create_app()
    db = Database(os.environ['LIBRAM_DB_PATH']).connect()
    db.set_password('secret1')
    c = app.test_client()
    check('home needs a login', c.get('/').status_code, 302)
    c.post('/login', data={'password': 'secret1'})
    check('empty home', b'The shelf is bare' in c.get('/').data)

    c.post('/book/new', data={'place': 'shelf', 'title': 'Bought <b>', 'date_begun': '2026-01-01', 'rating': '5'})
    book = db.get_shelf()[0]
    check('the shelf ignores dates and ratings', (book['date_begun'], book['rating']), (None, 0))
    check('titles are escaped', b'Bought <b>' in c.get('/').data, False)
    page = c.post('/book/new', data={'place': 'finished', 'title': 'X', 'date_begun': '2026-01-01',
                                     'date_finished': '2026-01-05'}).data
    check('a finished book needs its pages', b'Pages are needed' in page)
    bid = book['id']
    for path in (f'/book/{bid}/start', f'/book/{bid}/pause', f'/book/{bid}/resume'):
        check(path.split('/')[-1], c.post(path, data={'from': 'book'}).headers['Location'], f'/book/{bid}')
    check('moves are not links', c.get(f'/book/{bid}/pause').status_code, 405)
    check('no pause left behind', (db.get_book(bid)['status'], db.get_book(bid)['pauses']), ('reading', []))

    def edit(**more):
        data = {'title': 'T', 'pages': '100', 'date_begun': '2026-03-01', 'date_finished': '2026-03-31'}
        data.update(more)
        return c.post(f'/book/{bid}/edit', data=data)
    check('overlapping pauses are refused',
          b'Pauses cannot overlap' in edit(pause_from=['2026-03-05', '2026-03-08'], pause_to=['2026-03-10', '2026-03-12']).data)
    check('a pause outside the reading is refused',
          b'cannot begin before the book did' in edit(pause_from=['2026-02-05'], pause_to=['2026-03-10']).data)
    kind = db.get_book_types_for_dropdown()[0]['id']
    edit(type_id=str(kind))
    had = db.get_book(bid)['type_id']
    edit(type_id='')
    check('a type can be put on and taken off', (had, db.get_book(bid)['type_id']), (kind, None))
    page = c.post(f'/book/{bid}/edit', data={'title': 'T', 'pages': '100', 'date_begun': '2026-03-09',
                                             'date_finished': '2026-03-01', 'isbn': '9780000000002', 'type_id': kind}).data.decode()
    check('a mistake keeps what was typed', all(x in page for x in (
        'value="2026-03-09"', 'value="2026-03-01"', 'value="9780000000002"', f'value="{kind}" checked')))
    check('good pauses are saved',
          edit(pause_from=['2026-03-20', '2026-03-05', ''], pause_to=['2026-03-25', '2026-03-10', '']).status_code, 302)
    book = db.get_book(bid)
    check('in order', [p['from'].day for p in book['pauses']], [5, 20])
    check('and counted', (book['status'], book['active_days']), ('finished', 21))

    db.add_book('Waiting', 'Someone', cover_filename='gone.jpg')
    check('the add form knows the next id', db.next_book_id(), db.get_shelf()[0]['id'] + 1)
    check('a cover file that is missing is not shown', b'gone.jpg' in c.get('/').data, False)
    for path in ('/', '/stats', f'/book/{bid}', f'/book/{bid}/edit', '/book/new', '/settings/', '/export/',
                 '/backups/', '/types', '/change-password', '/api/books-by-type', '/api/pages-per-month',
                 '/api/pages-per-day-by-month', '/api/books-by-rating', '/api/books-per-month'):
        check(f'{path} opens', c.get(path).status_code, 200)
    csv = c.post('/export/download', data={'format': 'csv', 'include_shelf': '1'}).data.decode()
    check('the CSV has the shelf and the pauses',
          'On the shelf' in csv and '2026-03-05 to 2026-03-10; 2026-03-20 to 2026-03-25' in csv)
    csv = c.post('/export/download', data={'format': 'csv', 'include_shelf': '1', 'date_from': '2026-01-01'}).data.decode()
    check('a date range leaves the shelf out', 'Waiting' in csv, False)
    for style in ('compact', 'detailed'):
        md = c.post('/export/download', data={'format': 'markdown', 'md_style': style, 'include_shelf': '1'}).data.decode()
        check(f'Markdown ({style}) has the shelf', '## On the shelf' in md and 'Waiting' in md)
    check('an old theme is refused', c.post('/settings/api/theme', json={'theme': 'slate'}).status_code, 400)
    c.post('/settings/api/theme', json={'theme': 'night'})
    check('Settings shows the theme in use', b'name="theme" value="night" checked' in c.get('/settings/').data)
    db.set_setting('backup_location', '/not/mounted')
    check('Backup keeps a folder it cannot see', b'value="/not/mounted" selected' in c.get('/backups/').data)
    c.post('/backups/settings', data={'frequency': 'weekly', 'retention': 'forever', 'location': '/not/mounted'})
    check('and so does saving another habit', db.get_setting('backup_location', ''), '/not/mounted')
    c.post('/types/add', data={'name': 'Memoir', 'color': '#F8BBD0'})
    check('a type gets its pale shade', [t['bubble_color'] for t in db.get_all_book_types() if t['name'] == 'Memoir'], ['#FEEEF3'])
    db.set_setting('theme', 'crimson-veil')
    check('and one left in the settings follows the device', b'data-theme="auto"' in c.get('/').data)
    db.close()


def test_everything():
    """All of the above, in order. (pytest runs this one.)"""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            check_upgrade(tmp)
            check_shelf(tmp)
            check_pauses(tmp)
            check_months()
            check_pages(tmp)
        finally:
            os.environ.pop('LIBRAM_DB_PATH', None)
    return bool(results) and all(results)


if __name__ == '__main__':
    test_everything()
    print('\n' + '=' * 40)
    print('ALL TESTS PASSED' if all(results) else f'{results.count(False)} TEST(S) FAILED')
    sys.exit(0 if all(results) else 1)
