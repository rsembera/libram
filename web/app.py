"""
Libram Flask Application
Main application factory and configuration.
"""

from __future__ import annotations

import os
import secrets
import time
from datetime import datetime
from pathlib import Path
from flask import Flask, g, request, session, jsonify, send_from_directory
from flask.sessions import SecureCookieSessionInterface

from core.database import Database

# App root is parent of 'web' directory
APP_ROOT = Path(__file__).parent.parent


def _get_or_create_secret_key() -> str:
    """Get secret key from file, or generate and store a new one."""
    key_path = APP_ROOT / 'data' / '.secret_key'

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
    
    # Configuration
    app.secret_key = os.environ.get('LIBRAM_SECRET_KEY') or _get_or_create_secret_key()
    app.session_interface = LibramSessionInterface()
    app.config['SESSION_COOKIE_NAME'] = 'libram_session'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    # Cap upload size (cover images, background images)
    app.config['MAX_CONTENT_LENGTH'] = 10 * 1024 * 1024  # 10 MB
    
    # Database path
    app.config['DATABASE_PATH'] = os.environ.get(
        'LIBRAM_DB_PATH',
        str(APP_ROOT / 'data' / 'libram.db')
    )
    
    # Register template filters
    @app.template_filter('timestamp_to_date')
    def timestamp_to_date(timestamp):
        """Convert Unix timestamp to formatted date string."""
        if not timestamp:
            return ''
        try:
            dt = datetime.fromtimestamp(timestamp)
            return dt.strftime('%b %d, %Y')
        except (ValueError, TypeError, OSError):
            return ''
    
    @app.template_filter('timestamp_to_short_date')
    def timestamp_to_short_date(timestamp):
        """Convert Unix timestamp to short date (Jan 15)."""
        if not timestamp:
            return ''
        try:
            dt = datetime.fromtimestamp(timestamp)
            return dt.strftime('%b %d')
        except (ValueError, TypeError, OSError):
            return ''
    
    @app.template_filter('rating_star')
    def rating_star(rating):
        """Convert rating number to star display."""
        rating_map = {
            0: ('☆', 'none'),      # No rating
            1: ('★', 'black'),     # Black
            2: ('★', 'bronze'),    # Bronze
            3: ('★', 'silver'),    # Silver
            4: ('★', 'gold'),      # Gold
            5: ('★', 'green'),     # Green
        }
        star, css_class = rating_map.get(rating, ('☆', 'none'))
        return f'<span class="rating-star rating-{css_class}">{star}</span>'
    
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
    
    # Heartbeat update for desktop mode (on any request)
    @app.before_request
    def update_desktop_heartbeat():
        """Update heartbeat timestamp on any request for desktop mode."""
        heartbeat_func = app.config.get('HEARTBEAT_CALLBACK')
        if heartbeat_func:
            heartbeat_func()
    
    # Context processor to inject theme settings into all templates
    theme_defaults = {
        'theme': 'ink',
        'background_style': '',
        'font_style': 'lexend',
        'font_size': 's',
        'border_style': 'accent',
        'rating_5_color': '',
        'rating_1_color': '',
        'rating_5_name': 'Green',
        'rating_1_name': 'Black',
    }
    
    @app.context_processor
    def inject_theme_settings():
        """Inject theme, background_style, font_style, font_size, border_style, and rating colors into all templates."""
        try:
            return get_db().get_settings(theme_defaults)
        except Exception:
            return dict(theme_defaults)
    
    # Register blueprints
    from web.blueprints.auth import auth_bp
    from web.blueprints.books import books_bp
    from web.blueprints.settings import settings_bp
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
    covers_dir = str(APP_ROOT / 'covers')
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
