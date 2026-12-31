"""
Libram Flask Application
Main application factory and configuration.
"""

from __future__ import annotations

import os
import secrets
import time
from pathlib import Path
from flask import Flask, g, request, session, jsonify, send_from_directory
from flask.sessions import SecureCookieSessionInterface

from core import backup, paths
from core.database import Database


# Cloth bindings. All dark enough for the pale gold lettering.
CLOTH_COLOURS = ('#7A3B4E', '#3E4F6B', '#8A4B22', '#2F6470', '#4A4A52', '#3F6B4A',
                 '#6A4C7D', '#355C7D', '#5B3A3A', '#7E5310', '#2B6660')

EMBLEMS = (
    # the sigil from Libram's own cover
    'M12 4v17M12 5C20 1 21 12 12 12M6 18.5a6 4 0 1 0 12 0a6 4 0 1 0 -12 0',
    # an eye
    'M2 12C6 5.5 18 5.5 22 12C18 18.5 6 18.5 2 12ZM12 8.5a3.5 3.5 0 1 0 .01 0',
    # a star
    'M12 2C12.6 9 15 11.4 22 12C15 12.6 12.6 15 12 22C11.4 15 9 12.6 2 12C9 11.4 11.4 9 12 2Z',
    # the moon
    'M16 3A9.5 9.5 0 1 0 21 16A8 8 0 0 1 16 3Z',
    # the sun
    'M12 7a5 5 0 1 0 .01 0M12 1v3M12 20v3M1 12h3M20 12h3',
    # a spiral
    'M12 12c0-2 3-2 3 .5c0 3.5-6 3.5-6-.5c0-5 9-5 9 .8c0 6.5-12 6.5-12-.8c0-4 2.5-7 6-7.5',
    # waves
    'M2 8c3-4 5 4 8 0s5 4 8 0s3 0 4 0M2 14c3-4 5 4 8 0s5 4 8 0s3 0 4 0',
    # a mountain under a star
    'M2 20L9 7L13 14L16 9L22 20ZM16 3a1.6 1.6 0 1 0 .01 0',
)


def _get_or_create_secret_key() -> str:
    """Get secret key from file, or generate and store a new one."""
    key_path = paths.DATA_DIR / '.secret_key'

    if key_path.exists():
        return key_path.read_text().strip()

    # Generate a new key
    os.makedirs(key_path.parent, exist_ok=True)
    key = secrets.token_hex(32)
    key_path.write_text(key)
    # Restrict permissions (owner read/write only)
    key_path.chmod(0o600)
    return key


class LibramSessionInterface(SecureCookieSessionInterface):
    """
    Standard Flask cookie sessions, except that a response can opt out of
    carrying the session cookie by setting `g.skip_session_cookie = True`.

    Every authenticated response normally gets a fresh session cookie (the
    last-activity time changes) plus `Vary: Cookie`. On a response meant to
    be cached by the browser, that combination defeats the cache: the cookie
    is different on the next request, so the cached copy never matches.
    Cover images opt out. The request itself is still checked for a valid
    session before anything is served.
    """
    
    def save_session(self, app, session, response):
        if g.get('skip_session_cookie'):
            return
        super().save_session(app, session, response)


def create_app() -> Flask:
    """Create and configure the Flask application."""
    
    app = Flask(__name__,
                static_folder='static',
                template_folder='templates')
    
    # A restore cut off by a crash is undone first, before anything is opened
    backup.recover_interrupted_restore()
    
    # Configuration
    app.secret_key = os.environ.get('LIBRAM_SECRET_KEY') or _get_or_create_secret_key()
    app.session_interface = LibramSessionInterface()
    app.config['SESSION_COOKIE_NAME'] = 'libram_session'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    # Cap upload size (cover images, background images)
    app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024  # 10 MB
    
    # Database path
    app.config['DATABASE_PATH'] = str(paths.db_path())
    
    # Register template filters
    @app.template_filter('short_date')
    def short_date(day, near=None):
        """A date as 'Jan 5', with the year unless it is the same as `near`'s."""
        if not day:
            return ''
        text = f'{day:%b} {day.day}'
        return text if near and near.year == day.year else f'{text}, {day.year}'
    
    # Books without cover art get a cloth binding stamped with an emblem,
    # picked by id so a book always looks the same
    @app.template_global('cloth')
    def cloth(book_id):
        """The colour of a cloth cover."""
        return CLOTH_COLOURS[(book_id or 0) % len(CLOTH_COLOURS)]
    
    @app.template_global('emblem')
    def emblem(book_id):
        """The outline stamped on a cloth cover (24 x 24)."""
        return EMBLEMS[(book_id or 0) % len(EMBLEMS)]
    
    @app.template_global('has_cover')
    def has_cover(book):
        """Whether a book has cover art, and the file is really there."""
        name = book.get('cover_filename')
        return bool(name) and (paths.COVERS_DIR / Path(name).name).is_file()
    
    @app.template_global('longest_word')
    def longest_word(title):
        """Letters in a title's longest word. The stylesheet shrinks a big
        title until that word fits its space, so words are not broken."""
        return max((len(word) for word in (title or '').split()), default=1)
    
    # Database connection management
    def get_db():
        """Get database connection for current request."""
        if 'db' not in g:
            g.db = Database(app.config['DATABASE_PATH'])
            g.db.connect()
        return g.db
    
    @app.teardown_appcontext
    def close_db(exception):
        """Close database connection at end of request."""
        db = g.pop('db', None)
        if db is not None:
            db.close()
    
    # Make get_db available to blueprints
    app.get_db = get_db
    
    # Nothing is saved while a restore is replacing things
    @app.before_request
    def let_a_restore_finish():
        if request.method == 'POST' and request.endpoint != 'backups.restore_backup':
            backup.wait_for_restore()
    
    # Heartbeat update for desktop mode (on any request)
    @app.before_request
    def update_desktop_heartbeat():
        """Update heartbeat timestamp on any request for desktop mode."""
        heartbeat_func = app.config.get('HEARTBEAT_CALLBACK')
        if heartbeat_func:
            heartbeat_func()
    
    from web.blueprints.settings import COLOURS, settings_bp
    
    # Context processor to inject theme settings into all templates
    theme_defaults = {
        'theme': 'auto',
        'colour': 'sage',
        'font_style': 'lexend',
        'font_size': 's',
        'rating_5_color': '',
        'rating_1_color': '',
        'rating_5_name': 'Green',
        'rating_1_name': 'Black',
    }
    
    @app.context_processor
    def inject_theme_settings():
        """Inject theme, font_style, font_size, and rating colors into all templates."""
        try:
            settings = get_db().get_settings(theme_defaults)
        except Exception:
            return dict(theme_defaults, colours=COLOURS)
        # A theme from before there were only day and night follows the device
        if settings['theme'] not in ('day', 'night'):
            settings['theme'] = 'auto'
        if settings['colour'] not in COLOURS:
            settings['colour'] = 'sage'
        return dict(settings, colours=COLOURS)
    
    # Register blueprints
    from web.blueprints.auth import auth_bp
    from web.blueprints.books import books_bp
    from web.blueprints.backups import backups_bp
    from web.blueprints.types import types_bp
    from web.blueprints.exports import exports_bp
    from web.blueprints.covers import covers_bp
    
    app.register_blueprint(auth_bp)
    app.register_blueprint(books_bp)
    app.register_blueprint(settings_bp, url_prefix='/settings')
    app.register_blueprint(backups_bp, url_prefix='/backups')
    app.register_blueprint(types_bp)
    app.register_blueprint(exports_bp)
    app.register_blueprint(covers_bp)
    
    # Generate thumbnails for any covers that don't have them yet
    from core.thumbnails import generate_missing_thumbnails
    covers_dir = str(paths.COVERS_DIR)
    generate_missing_thumbnails(covers_dir)
    
    # Remove app-generated covers no longer referenced by any book
    # (left behind when a cover is uploaded but the form is abandoned)
    from web.blueprints.covers import cleanup_orphaned_covers
    cleanup_orphaned_covers(app.config['DATABASE_PATH'])
    
    # Icons at the site root. Browsers ask for these paths on their own,
    # whatever the page's <link> tags say (iOS in particular, for bookmarks
    # and Add to Home Screen), and they ask without the session cookie, so
    # the login check lets this endpoint through (see auth.check_session).
    @app.route('/favicon.ico')
    @app.route('/apple-touch-icon.png')
    @app.route('/apple-touch-icon-precomposed.png')
    def root_icon():
        name = 'favicon.ico' if request.path == '/favicon.ico' else 'apple-touch-icon.png'
        return send_from_directory(Path(app.static_folder) / 'img', name, max_age=86400)
    
    # Keep-alive for the timeout system: "Stay Logged In", and typing or
    # clicking on a page that makes no requests of its own (e.g. writing
    # long notes on the book form).
    @app.route('/api/keep-alive', methods=['POST'])
    def keep_alive():
        """Count as activity. The session check that runs before every
        request has already refreshed last_activity by the time we get here
        (or redirected to the login page if the session had expired)."""
        return jsonify({'logged_in': True})
    
    # Session status API for timeout warning system
    @app.route('/api/session-status')
    def session_status():
        """Return session timeout status for frontend warning system."""
        if not session.get('logged_in'):
            return jsonify({'logged_in': False})
        
        db = get_db()
        try:
            timeout_minutes = int(db.get_setting('session_timeout', '30'))
        except (ValueError, TypeError):
            timeout_minutes = 30
        
        # If timeout is 0 ("Never"), no warning needed
        if timeout_minutes == 0:
            return jsonify({
                'logged_in': True,
                'timeout_minutes': 0,
                'seconds_remaining': None,
                'warning_needed': False
            })
        
        last_activity = session.get('last_activity', time.time())
        elapsed = time.time() - last_activity
        timeout_seconds = timeout_minutes * 60
        seconds_remaining = max(0, timeout_seconds - elapsed)
        
        # Warning threshold: 60 seconds before timeout
        warning_threshold = 60
        
        return jsonify({
            'logged_in': True,
            'timeout_minutes': timeout_minutes,
            'seconds_remaining': int(seconds_remaining),
            'warning_needed': seconds_remaining <= warning_threshold and seconds_remaining > 0
        })
    
    return app
