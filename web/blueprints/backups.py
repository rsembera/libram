"""
Libram Backups Blueprint
Database and cover image backup/restore functionality.
"""

from __future__ import annotations

import os
from flask import Blueprint, render_template, request, current_app, jsonify, g

from core import backup
from core.database import Database

backups_bp = Blueprint('backups', __name__)

# Frequency and retention options for UI
FREQUENCY_OPTIONS = [
    ('startup', 'Every session'),
    ('daily', 'Daily'),
    ('weekly', 'Weekly'),
    ('manual', 'By hand'),
]

RETENTION_OPTIONS = [
    ('1_month', '1 month'),
    ('6_months', '6 months'),
    ('1_year', '1 year'),
    ('forever', 'Forever'),
]


@backups_bp.route('/')
def backups_page():
    """Display backups page with list of available backups."""
    db = current_app.get_db()
    
    # If the manifest is missing but backup zips exist (new machine, lost
    # file), rebuild it so those backups can be restored. No-op otherwise.
    try:
        backup.recover_manifest([backup.get_backup_dir(db)])
    except Exception:
        pass
    
    # Get restore points (unified view of all backups)
    restore_points = backup.get_restore_points()
    
    # Get backup status
    status = backup.get_backup_status()
    
    # Get current settings
    auto_frequency = db.get_setting('backup_frequency', 'daily')
    retention = db.get_setting('backup_retention', '6_months')
    backup_location = db.get_setting('backup_location', '')
    
    # Detect available cloud folders
    cloud_folders = backup.detect_cloud_folders()
    
    return render_template('backups.html', 
                          restore_points=restore_points,
                          status=status,
                          backup_error=backup.get_backup_error(),
                          auto_frequency=auto_frequency,
                          retention=retention,
                          backup_location=backup_location,
                          cloud_folders=cloud_folders,
                          frequency_options=FREQUENCY_OPTIONS,
                          retention_options=RETENTION_OPTIONS)


@backups_bp.route('/create', methods=['POST'])
def create_backup():
    """Create a manual backup."""
    db = current_app.get_db()
    backup_dir = backup.get_backup_dir(db)
    
    try:
        fingerprint = backup.db_fingerprint()
        result = backup.create_backup(backup_dir, db)
        if result is None:
            # Even with no changes, record the check so auto-backup
            # logic stays in sync with the current database
            backup.record_backup_state(fingerprint)
            return jsonify({
                'status': 'ok', 
                'message': 'No changes since last backup',
                'no_changes': True
            })
        # Record state so logout's auto-backup check doesn't see this
        # freshly backed-up data as "changed" and run a redundant pass
        backup.record_backup_state(fingerprint)
        # Retention rides on a new backup, here as in the automatic path.
        _apply_retention(db)
        return jsonify({
            'status': 'ok', 
            'filename': result['filename'],
            'type': result['type'],
            'size': backup.format_size(result['backup_size'])
        })
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@backups_bp.route('/settings', methods=['POST'])
def save_settings():
    """Save auto-backup settings."""
    db = current_app.get_db()
    
    frequency = request.form.get('frequency', 'daily')
    retention = request.form.get('retention', '6_months')
    location = request.form.get('location', '')
    
    # Validate frequency and retention
    valid_frequencies = [opt[0] for opt in FREQUENCY_OPTIONS]
    valid_retentions = [opt[0] for opt in RETENTION_OPTIONS]
    
    if frequency in valid_frequencies:
        db.set_setting('backup_frequency', frequency)
    if retention in valid_retentions:
        db.set_setting('backup_retention', retention)
    
    # Validate and save location
    if location == 'default' or location == '':
        db.set_setting('backup_location', '')
    else:
        cloud_folders = backup.detect_cloud_folders()
        valid_paths = [cf['path'] for cf in cloud_folders]
        if location in valid_paths:
            try:
                os.makedirs(location, exist_ok=True)
                db.set_setting('backup_location', location)
            except Exception as e:
                return jsonify({'status': 'error', 'message': f'Cannot create folder: {e}'}), 400
    
    # Saving a setting deletes nothing (November 29, 2026). This used to run
    # the cleanup straight away, which made the retention dropdown
    # destructive: one slip onto "1 Month" removed every older chain on the
    # spot. The new setting takes effect when the next backup is made.
    
    return jsonify({'status': 'ok'})




@backups_bp.route('/restore/<restore_point_id>', methods=['POST'])
def restore_backup(restore_point_id):
    """Restore from a backup immediately."""
    try:
        # Close the current database connection so we can replace the file
        db = g.pop('db', None)
        if db is not None:
            db.close()
        
        # Perform the restore
        result = backup.restore_immediate(restore_point_id)
        
        # The database file was replaced: let the next connection re-check
        # its schema (an older backup may predate a table or index)
        Database.reset_schema_cache()
                
        return jsonify({
            'status': 'ok',
            'message': 'Backup restored successfully. The page will reload.',
            'restored_from': result['restored_from']
        })
    except ValueError as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


def _apply_retention(db):
    """Delete backups older than the retention setting. Call this only
    straight after a new backup has been made.

    Old backups are removed when a new one replaces them, never on their
    own: not at logout, not when the setting is saved. A cleanup that fails
    does not undo or fail the backup that was just taken.
    """
    try:
        retention = db.get_setting('backup_retention', '6_months')
        if retention != 'forever':
            custom_loc = db.get_setting('backup_location', '')
            backup.cleanup_old_backups(retention, custom_loc if custom_loc else None)
    except Exception as e:
        # The backup stands; the old ones stay until the next one.
        backup.record_backup_error(f'The backup was made, but old ones could not be cleared away: {e}')


def check_auto_backup(app):
    """
    Check if auto-backup is due and create one if needed.
    Called from logout route AFTER db.checkpoint().

    Retention cleanup is NOT run here (November 29, 2026). It used to run at
    every logout whether or not a backup was made; now it runs only after a
    new backup, inside check_and_run_auto_backup and after Backup Now.
    """
    db = app.get_db()
    
    # Run auto-backup check
    try:
        backup.check_and_run_auto_backup(db)
    except Exception as e:
        # Nobody is there to see it: kept, and shown at the next login
        backup.record_backup_error(f'The automatic backup was not made: {e}')
