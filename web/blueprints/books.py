"""
Libram Books Blueprint
Main book CRUD operations and views.
"""

from __future__ import annotations

import os
from datetime import date
from typing import Optional
from flask import Blueprint, render_template, request, redirect, url_for, current_app, jsonify, session
from core import backup, paths
from core.fortunes import get_fortune
from core.astrology import get_astrology_line
from core.thumbnails import delete_thumbnail

books_bp = Blueprint('books', __name__)

COVERS_DIR = str(paths.COVERS_DIR)


def _delete_cover_file(filename: Optional[str]) -> None:
    """Delete a cover file if it exists."""
    if not filename:
        return
    # Security: prevent path traversal
    if '..' in filename or '/' in filename:
        return
    filepath = os.path.join(COVERS_DIR, filename)
    if os.path.exists(filepath):
        try:
            os.remove(filepath)
        except Exception:
            pass
    delete_thumbnail(COVERS_DIR, filename)


def _pages_read(book: dict) -> int:
    """Pages that count toward totals: all of a finished book, as far as you
    got in an abandoned one, nothing while a book is still open."""
    if book['did_not_finish']:
        return book['pages_completed'] or 0
    return (book['pages'] or 0) if book['date_finished'] else 0


@books_bp.route('/')
def index():
    """Home: what is being read now, the shelf, and the timeline by year."""
    db = current_app.get_db()
    started = db.get_all_books()
    
    # The book picked up most recently comes first (and gets the creature)
    def picked_up(book: dict) -> date:
        resumed = [p['to'] for p in book['pauses'] if p['to']]
        return max([book['date_begun_date'], *resumed])
    
    reading = sorted((b for b in started if b['status'] == 'reading'), key=picked_up, reverse=True)
    paused = sorted((b for b in started if b['status'] == 'paused'),
                    key=lambda b: b['pauses'][-1]['from'], reverse=True)
    
    # Year groups, newest first. The newest year that has books is the one
    # shown open: going by the calendar would show nothing at all from
    # January 1 until the first book of the year.
    years: dict[int, list[dict]] = {}
    for book in started:
        years.setdefault(book['year'], []).append(book)
    year_groups = [
        {'year': year, 'books': books, 'pages': sum(_pages_read(b) for b in books)}
        for year, books in sorted(years.items(), reverse=True)
    ]
    
    return render_template('home.html',
                          reading=reading,
                          paused=paused,
                          shelf=db.get_shelf(),
                          year_groups=year_groups,
                          today=date.today(),
                          fortune=session.get('fortune') or get_fortune(),
                          astrology=get_astrology_line(),
                          backup_error=backup.get_backup_error(),
                          show_astrology=db.get_setting('show_astrology', '1') != '0',
                          # Only pre-fills the search box; home.js does the filtering
                          search=request.args.get('search', '').strip(),
                          **_rating_names())


@books_bp.route('/stats')
def stats():
    """Totals and charts."""
    db = current_app.get_db()
    return render_template('stats.html', stats=db.get_stats(), current_year=date.today().year)


@books_bp.route('/book/new', methods=['GET', 'POST'])
def add_book():
    """Add a book: to the shelf, as one being read, or as one already read."""
    db = current_app.get_db()
    place = request.values.get('place', 'shelf')
    if place not in ('shelf', 'reading', 'finished'):
        place = 'shelf'
    
    if request.method == 'POST':
        data, pauses, errors = _parse_book_form(place)
        
        if errors:
            return render_template('book_form.html',
                                  mode='add',
                                  place=place,
                                  errors=errors,
                                  book=_book_for_form(data, pauses),
                                  **_get_form_context())
        
        book_id = db.add_book(**data)
        if pauses:
            db.set_pauses(book_id, pauses)
        return redirect(url_for('books.index'))
    
    # GET - show empty form
    return render_template('book_form.html',
                          mode='add',
                          place=place,
                          book=None,
                          **_get_form_context())


@books_bp.route('/book/<int:book_id>')
def view_book(book_id):
    """One book: its cover, where it stands, and the notes."""
    book = current_app.get_db().get_book(book_id)
    if not book:
        return redirect(url_for('books.index'))
    return render_template('book.html', book=book, today=date.today(), **_rating_names())


@books_bp.route('/book/<int:book_id>/edit', methods=['GET', 'POST'])
def edit_book(book_id):
    """Edit an existing book."""
    db = current_app.get_db()
    book = db.get_book(book_id)
    
    if not book:
        return redirect(url_for('books.index'))
    
    place = 'shelf' if book['status'] == 'shelf' else 'started'
    
    if request.method == 'POST':
        # Check for delete action
        if request.form.get('action') == 'delete':
            db.delete_book(book_id)
            _delete_cover_file(book.get('cover_filename'))
            return redirect(url_for('books.index'))
        
        data, pauses, errors = _parse_book_form(place)
        
        if errors:
            return render_template('book_form.html',
                                  mode='edit',
                                  place=place,
                                  errors=errors,
                                  book=_book_for_form(data, pauses),
                                  book_id=book_id,
                                  **_get_form_context())
        
        db.update_book(book_id, **data)
        if place != 'shelf':
            db.set_pauses(book_id, pauses)
        
        # Delete the old cover if it was replaced or removed. The "old cover"
        # is whatever the database had, not a value sent back by the form.
        old_cover = book.get('cover_filename')
        if old_cover and old_cover != data['cover_filename']:
            _delete_cover_file(old_cover)
        
        return redirect(url_for('books.view_book', book_id=book_id))
    
    # GET - show form with existing data
    return render_template('book_form.html',
                          mode='edit',
                          place=place,
                          book=book,
                          book_id=book_id,
                          **_get_form_context())


# =============================================================================
# MOVING A BOOK ALONG
# Buttons on the home page and the book page. Each goes back to the page it
# was pressed on. A move that no longer makes sense (pressed twice, or from a
# page left open) changes nothing and lands on the page as it now stands.
# =============================================================================

def _back(book_id: int):
    if request.form.get('from') == 'book':
        return redirect(url_for('books.view_book', book_id=book_id))
    return redirect(url_for('books.index'))


@books_bp.route('/book/<int:book_id>/start', methods=['POST'])
def start_book(book_id):
    current_app.get_db().start_book(book_id)
    return _back(book_id)


@books_bp.route('/book/<int:book_id>/pause', methods=['POST'])
def pause_book(book_id):
    current_app.get_db().pause_book(book_id)
    return _back(book_id)


@books_bp.route('/book/<int:book_id>/resume', methods=['POST'])
def resume_book(book_id):
    current_app.get_db().resume_book(book_id)
    return _back(book_id)


@books_bp.route('/book/<int:book_id>/shelve', methods=['POST'])
def shelve_book(book_id):
    current_app.get_db().shelve_book(book_id)
    return _back(book_id)


@books_bp.route('/book/<int:book_id>/finish', methods=['POST'])
def finish_book(book_id):
    did_not_finish = request.form.get('did_not_finish') == '1'
    current_app.get_db().finish_book(
        book_id,
        on=_parse_date(request.form.get('on')),
        rating=min(_to_int(request.form.get('rating')) or 0, 5),
        pages=_to_int(request.form.get('pages')),
        did_not_finish=did_not_finish,
        pages_completed=_to_int(request.form.get('pages_completed')),
    )
    return _back(book_id)


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def _to_int(value: Optional[str]) -> Optional[int]:
    """A whole number from a form field, or None if it is blank or anything else."""
    value = (value or '').strip()
    return int(value) if value.isdecimal() else None


def _parse_date(value: Optional[str]) -> Optional[date]:
    """A date from a form field (YYYY-MM-DD), or None."""
    try:
        return date.fromisoformat((value or '').strip())
    except ValueError:
        return None


def _parse_book_form(place: str) -> tuple[dict, list[tuple[date, Optional[date]]], list[str]]:
    """
    Parse and validate the add/edit book form.
    
    `place` is where the book is or is going: 'shelf', 'reading' or 'finished'
    (adding), 'shelf' or 'started' (editing). Fields that mean nothing there
    are ignored, whatever the browser sent.
    
    Returns (data, pauses, errors). `data` holds keyword arguments for
    Database.add_book() / update_book(); `pauses` is a list of (from, to)
    dates; `errors` is a list of messages (empty when the form is valid).
    """
    form = request.form
    
    data = {
        'title': form.get('title', '').strip(),
        'subtitle': form.get('subtitle', '').strip(),
        'author': form.get('author', '').strip(),
        'pages': _to_int(form.get('pages')),
        'notes': form.get('notes', '').strip(),
        'type_id': _to_int(form.get('type_id')),
        'isbn': form.get('isbn', '').strip().replace('-', '').replace(' ', '') or None,
        'cover_filename': form.get('cover_filename', '').strip() or None,
    }
    errors = []
    if not data['title']:
        errors.append('Title is required')
    if data['pages'] == 0 or (data['pages'] is None and form.get('pages', '').strip()):
        errors.append('Pages must be a positive number')
    
    if place == 'shelf':
        return data, [], errors
    
    did_not_finish = place != 'reading' and form.get('did_not_finish') == '1'
    finished = None if place == 'reading' else _parse_date(form.get('date_finished'))
    if did_not_finish and not finished:
        finished = date.today()
    begun = _parse_date(form.get('date_begun'))
    data.update({
        'date_begun': begun,
        'date_finished': finished,
        'days_paused': _to_int(form.get('days_paused')) or 0,
        'rating': 0 if did_not_finish else min(_to_int(form.get('rating')) or 0, 5),
        'did_not_finish': did_not_finish,
        # Only keep pages_completed if DNF is checked
        'pages_completed': _to_int(form.get('pages_completed')) if did_not_finish else None,
    })
    
    if not begun:
        errors.append('Date begun is required')
    if place == 'finished' and not finished:
        errors.append('Date finished is required for a book you have read')
    if begun and finished and finished < begun:
        errors.append('Date finished cannot be before date begun')
    if finished and not data['pages'] and 'Pages must be a positive number' not in errors:
        errors.append('Pages are needed once a book is finished')
    
    pauses, pause_errors = _parse_pauses(begun, finished)
    return data, pauses, errors + pause_errors


def _parse_pauses(begun: Optional[date], finished: Optional[date]
                  ) -> tuple[list[tuple[date, Optional[date]]], list[str]]:
    """The pause rows of the book form: (from, to) pairs in order, and any errors."""
    pauses = []
    errors = []
    for off_text, on_text in zip(request.form.getlist('pause_from'), request.form.getlist('pause_to')):
        off, on = _parse_date(off_text), _parse_date(on_text)
        if not off and not on:
            continue
        if not off:
            errors.append('A pause needs the day it began')
            continue
        if on and on < off:
            errors.append('A pause cannot end before it began')
        if begun and off < begun:
            errors.append('A pause cannot begin before the book did')
        if finished and max(off, on or off) > finished:
            errors.append('A pause cannot run past the day the book was finished')
        # Finishing a book ends a pause that was still going on
        pauses.append((off, on or finished))
    
    # A pause that ends the day it began is no pause
    pauses = sorted((p for p in pauses if p[0] != p[1]), key=lambda p: p[0])
    for (_, on), (off, _) in zip(pauses, pauses[1:]):
        if on is None or off < on:
            errors.append('Pauses cannot overlap')
            break
    return pauses, list(dict.fromkeys(errors))


def _book_for_form(data: dict, pauses: list) -> dict:
    """
    Shape parsed form data like a database book, for re-showing the form
    after a validation error with everything the user entered still in place
    (dates, rating, type and cover included).
    """
    book = dict(data)
    book['date_begun_date'] = data.get('date_begun')
    book['date_finished_date'] = data.get('date_finished')
    book['pauses'] = [{'from': off, 'to': on} for off, on in pauses]
    if not book['pages']:
        book['pages'] = request.form.get('pages', '').strip()
    return book


def _rating_names() -> dict:
    """What the five ratings are called: {'rating_names': {5: 'Green', ...}}."""
    db = current_app.get_db()
    return {'rating_names': {
        5: db.get_setting('rating_5_name', 'Green'),
        4: 'Gold',
        3: 'Silver',
        2: 'Bronze',
        1: db.get_setting('rating_1_name', 'Black'),
    }}


def _get_form_context() -> dict:
    """Get common context for book forms including book types and rating names."""
    db = current_app.get_db()
    return {
        'book_types': db.get_book_types_for_dropdown(),
        'next_id': db.next_book_id(),
        'today': date.today(),
        **_rating_names()
    }


@books_bp.route('/api/books-per-month')
def books_per_month():
    """API endpoint returning books finished per month for chart."""
    db = current_app.get_db()
    data = db.get_books_per_month(12)
    return jsonify(data)

@books_bp.route('/api/pages-per-day-by-month')
def pages_per_day_by_month():
    """API endpoint returning average pages per day by month for chart."""
    db = current_app.get_db()
    data = db.get_avg_pages_per_day_by_month(12)
    return jsonify(data)

@books_bp.route('/api/books-by-type')
def books_by_type():
    """API endpoint returning book counts by type for chart."""
    db = current_app.get_db()
    data = db.get_books_by_type_stats(6)
    return jsonify(data)

@books_bp.route('/api/pages-per-month')
def pages_per_month():
    """API endpoint returning pages per month (proportional attribution) for chart."""
    db = current_app.get_db()
    data = db.get_pages_per_month(12)
    return jsonify(data)

@books_bp.route('/api/books-by-rating')
def books_by_rating():
    """API endpoint returning all-time book counts by rating for chart."""
    db = current_app.get_db()
    data = db.get_books_by_rating_stats()
    rating_names = _rating_names()['rating_names']
    for entry in data:
        entry['name'] = rating_names[entry['rating']]
    return jsonify(data)
