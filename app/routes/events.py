"""Public Events reads and administrator-only writes."""

from datetime import datetime

from flask import Blueprint, current_app, jsonify, request
from flask_login import current_user
from sqlalchemy.exc import SQLAlchemyError

from app import db
from app.models.event import Event, PACIFIC
from app.services import events_service
from app.utils.auth_decorators import requires_role
from app.utils.errors import error_response

events_bp = Blueprint('events', __name__)


def event_filters():
    filters = {name: request.args.get(name) for name in ('category', 'status')}
    for name, choices in (('category', Event.CATEGORIES), ('status', Event.STATUSES)):
        if filters[name] is not None and filters[name] not in choices:
            raise ValueError(f'Invalid event {name}')
    return filters


def validation_error(error):
    return error_response('VALIDATION_FAILED', 400, {'code': 'EVENT_INVALID', 'detail': str(error)})


def database_error():
    db.session.rollback()
    current_app.logger.exception('Events database operation failed')
    return error_response('SERVER_ERROR', 500)


@events_bp.get('/events')
def get_events():
    try:
        events = events_service.get_upcoming_events(limit=50, promotion=request.args.get('promotion') == '1', **event_filters())
    except ValueError as error:
        return validation_error(error)
    except SQLAlchemyError:
        return database_error()
    return jsonify({'events': events})


@events_bp.get('/events/calendar')
def get_calendar_events():
    now = datetime.now(PACIFIC)
    try:
        year = int(request.args.get('year', now.year))
        month = int(request.args.get('month', now.month))
        events = events_service.get_events_for_month(year, month, **event_filters())
    except ValueError as error:
        return validation_error(error)
    except SQLAlchemyError:
        return database_error()
    return jsonify({'events': events, 'year': year, 'month': month})


@events_bp.get('/events/<int:event_id>')
def get_event(event_id):
    try:
        event = Event.find(event_id)
    except SQLAlchemyError:
        return database_error()
    if event is None:
        return error_response('NOT_FOUND', 404)
    return jsonify({'event': event.to_dict()})


@events_bp.post('/events')
@requires_role('admin')
def create_event():
    try:
        changes = events_service.event_changes(request.get_json(silent=True))
        event = Event(created_by=current_user.id, **changes).create()
    except ValueError as error:
        return validation_error(error)
    except SQLAlchemyError:
        return database_error()
    return jsonify({'message': 'Event created.', 'event': event.to_dict()}), 201


@events_bp.patch('/events/<int:event_id>')
@requires_role('admin')
def update_event(event_id):
    try:
        event = Event.find(event_id)
        if event is None:
            return error_response('NOT_FOUND', 404)
        changes = events_service.event_changes(request.get_json(silent=True))
        if changes.keys() == {'status'}:
            event.update_status(changes['status'])
        else:
            event.update(changes)
    except ValueError as error:
        return validation_error(error)
    except SQLAlchemyError:
        return database_error()
    return jsonify({'message': 'Event updated.', 'event': event.to_dict()})


@events_bp.delete('/events/<int:event_id>')
@requires_role('admin')
def delete_event(event_id):
    try:
        event = Event.find(event_id)
        if event is None:
            return error_response('NOT_FOUND', 404)
        event.delete()
    except SQLAlchemyError:
        return database_error()
    return jsonify({'message': 'Event deleted.'})
