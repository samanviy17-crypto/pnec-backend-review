"""Account-owned palettes and role-gated CPT aggregates."""

from datetime import datetime
import re

from flask import Blueprint, jsonify, request
from flask_login import current_user
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.event import Event, PACIFIC
from app.models.saved_theme import SavedTheme
from app.utils.auth_decorators import requires_auth, requires_min_role

personalization_bp = Blueprint('personalization', __name__)
COLOR_KEYS = {'primaryColor', 'secondaryColor', 'bgColor', 'textColor', 'accentColor'}
HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}')


def _luminance(color):
    channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    linear = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4
              for value in channels]
    return sum(value * weight for value, weight in zip(linear, (.2126, .7152, .0722)))


def _readable_palette(colors):
    if not isinstance(colors, dict) or colors.keys() != COLOR_KEYS:
        return False
    if not all(isinstance(value, str) and HEX_COLOR.fullmatch(value) for value in colors.values()):
        return False

    for background in ('bgColor', 'secondaryColor'):
        for foreground in ('textColor', 'accentColor'):
            dark, light = sorted((_luminance(colors[background]), _luminance(colors[foreground])))
            if (light + .05) / (dark + .05) < 4.5:
                return False
    return True


@personalization_bp.get('/preferences/themes')
@requires_auth
def list_themes():
    themes = SavedTheme.query.filter_by(user_id=current_user.id).order_by(SavedTheme.name, SavedTheme.id)
    return jsonify(themes=[theme.to_dict() for theme in themes])


@personalization_bp.put('/preferences/themes/<uuid:theme_id>')
@requires_auth
def save_theme(theme_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.keys() != {'name', 'colors'}:
        return jsonify(error='A theme name and five colors are required.', code='THEME_FIELDS_REQUIRED'), 400
    name = data['name'].strip() if isinstance(data['name'], str) else ''
    if not 1 <= len(name) <= 60 or not _readable_palette(data['colors']):
        return jsonify(error='Use a readable palette and a name of up to 60 characters.', code='THEME_INVALID'), 400
    key = (current_user.id, str(theme_id))
    theme = db.session.get(SavedTheme, key)
    if theme is None:
        theme = SavedTheme(user_id=key[0], id=key[1])
        db.session.add(theme)
    theme.name = name
    theme.colors = data['colors']
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error='The theme changed in another request. Refresh and retry.', code='THEME_CONFLICT'), 409
    return jsonify(theme.to_dict())


@personalization_bp.delete('/preferences/themes/<uuid:theme_id>')
@requires_auth
def delete_theme(theme_id):
    SavedTheme.query.filter_by(user_id=current_user.id, id=str(theme_id)).delete()
    db.session.commit()
    return '', 204


@personalization_bp.get('/cpt/stats')
@requires_min_role('staff')
def cpt_stats():
    now = datetime.now(PACIFIC)
    wall_time = now.replace(tzinfo=None)
    outcome = case(
        (Event.status == 'cancelled', 'cancelled'),
        (Event.date > wall_time, 'upcoming'),
        (Event.end_datetime > wall_time, 'ongoing'),
        else_='completed',
    )
    counts = dict.fromkeys(('upcoming', 'ongoing', 'completed', 'cancelled'), 0)
    categories = dict.fromkeys(Event.CATEGORIES, 0)
    rows = db.session.query(Event.category, outcome, func.count(Event.id)).group_by(Event.category, outcome)
    for category, bucket, count in rows:
        counts[bucket] += count
        categories[category] = categories.get(category, 0) + count
    return jsonify(
        as_of=now.isoformat(),
        saved_themes=db.session.query(func.count(SavedTheme.id)).scalar(),
        events={'total': sum(counts.values()), **counts, 'by_category': categories},
    )
