"""
Libram Settings Blueprint
Application configuration and preferences.
"""

from __future__ import annotations

import re
from flask import Blueprint, render_template, request, current_app, jsonify

settings_bp = Blueprint('settings', __name__)

# Valid values for settings that accept a fixed set of options
VALID_THEMES = {'auto', 'day', 'night'}  # auto follows the device
# The colours to choose from: the name, and the band's colour (which phones
# put round the page). The rest of each is in themes.css.
COLOURS = {
    'sage': ('Sage', '#123F35'),
    'sky': ('Sky', '#173564'),
    'lavender': ('Lavender', '#372C60'),
    'rose': ('Rose', '#562334'),
    'peach': ('Peach', '#522A14'),
    'mist': ('Mist', '#303740'),
}
VALID_FONTS = {'lexend', 'libre-baskerville', 'lora', 'source-sans', 'literata'}
VALID_FONT_SIZES = {'s', 'm', 'l'}
VALID_TIMEOUTS = {'15', '30', '60', '120', '0'}


@settings_bp.route('/')
def settings_page():
    """Display settings page."""
    db = current_app.get_db()
    
    # Load current settings
    settings = {
        'font_style': db.get_setting('font_style', 'lexend'),
        'font_size': db.get_setting('font_size', 's'),
        'session_timeout': db.get_setting('session_timeout', '30'),
        'rating_5_color': db.get_setting('rating_5_color', '#10B981'),
        'rating_1_color': db.get_setting('rating_1_color', '#1F2937'),
        'rating_5_name': db.get_setting('rating_5_name', 'Green'),
        'rating_1_name': db.get_setting('rating_1_name', 'Black'),
        'show_astrology': db.get_setting('show_astrology', '1'),
    }
    
    return render_template('settings.html', settings=settings)


@settings_bp.route('/api/theme', methods=['POST'])
def save_theme():
    """Save theme preference."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    theme = data.get('theme', 'auto')
    if theme not in VALID_THEMES:
        return jsonify({'status': 'error', 'message': 'Invalid theme'}), 400
    db.set_setting('theme', theme)
    
    return jsonify({'status': 'ok'})


@settings_bp.route('/api/colour', methods=['POST'])
def save_colour():
    """Save the colour scheme."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    colour = data.get('colour')
    if colour not in COLOURS:
        return jsonify({'status': 'error', 'message': 'Invalid colour'}), 400
    db.set_setting('colour', colour)
    
    return jsonify({'status': 'ok'})


@settings_bp.route('/api/font', methods=['POST'])
def save_font():
    """Save font preference."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    style = data.get('style', 'lexend')
    if style not in VALID_FONTS:
        return jsonify({'status': 'error', 'message': 'Invalid font'}), 400
    db.set_setting('font_style', style)
    
    return jsonify({'status': 'ok'})


@settings_bp.route('/api/font-size', methods=['POST'])
def save_font_size():
    """Save font size preference."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    size = data.get('size', 's')
    if size not in VALID_FONT_SIZES:
        return jsonify({'status': 'error', 'message': 'Invalid font size'}), 400
    db.set_setting('font_size', size)
    
    return jsonify({'status': 'ok'})


@settings_bp.route('/api/show-astrology', methods=['POST'])
def save_show_astrology():
    """Save show astrology preference."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    show = '1' if data.get('show', True) else '0'
    db.set_setting('show_astrology', show)
    
    return jsonify({'status': 'ok'})


@settings_bp.route('/api/rating-color', methods=['POST'])
def save_rating_color():
    """Save rating color preference."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    rating = data.get('rating')
    color = data.get('color', '')
    name = data.get('name', '')
    
    # Validate hex color format
    if not re.match(r'^#[0-9A-Fa-f]{6}$', color or ''):
        return jsonify({'status': 'error', 'message': 'Invalid color'}), 400
    
    # Sanitize name (alphanumeric + spaces, max 20 chars)
    name = re.sub(r'[^a-zA-Z0-9 ]', '', name or '')[:20]
    
    if rating == 5:
        db.set_setting('rating_5_color', color)
        db.set_setting('rating_5_name', name)
    elif rating == 1:
        db.set_setting('rating_1_color', color)
        db.set_setting('rating_1_name', name)
    
    return jsonify({'status': 'ok'})


@settings_bp.route('/api/timeout', methods=['POST'])
def save_timeout():
    """Save session timeout preference."""
    db = current_app.get_db()
    data = request.get_json(silent=True) or {}
    
    timeout = str(data.get('timeout', 30))
    if timeout not in VALID_TIMEOUTS:
        return jsonify({'status': 'error', 'message': 'Invalid timeout'}), 400
    db.set_setting('session_timeout', timeout)
    
    return jsonify({'status': 'ok'})
