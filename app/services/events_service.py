"""Event querying and API payload normalization."""

from datetime import datetime

from app.models.event import Event, PACIFIC


def event_changes(data):
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object')

    changes = {}
    for name in ('title', 'description', 'location', 'image_url', 'category', 'status'):
        if name in data:
            value = data[name]
            # Explicit null must not trigger the model's creation defaults.
            if name in ('category', 'status') and value is None:
                raise ValueError(f'Invalid event {name}')
            changes[name] = value.strip() if isinstance(value, str) else value

    if 'featured' in data:
        if type(data['featured']) is not bool:
            raise ValueError('featured must be a boolean')
        changes['featured'] = data['featured']

    # Older API clients send date, including date-only values.
    if 'start_datetime' in data or 'date' in data:
        changes['date'] = parse_datetime(data.get('start_datetime', data.get('date')), 'start_datetime')
    if 'end_datetime' in data:
        end = data['end_datetime']
        changes['end_datetime'] = None if end is None else parse_datetime(end, 'end_datetime')
    return changes


def parse_datetime(value, field):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(PACIFIC).replace(tzinfo=None)
        if Event.calendar_instant(parsed) is None:
            raise ValueError('Nonexistent Pacific wall time')
        return parsed
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f'{field} must be an ISO 8601 date or datetime') from exc


def get_upcoming_events(*, limit, category=None, status=None, promotion=False):
    now = datetime.now(PACIFIC).replace(tzinfo=None)
    if promotion:
        events = Event.query.filter(Event.status == 'scheduled', Event.date >= now)
        if category:
            events = events.filter_by(category=category)
        return [event.to_dict() for event in events.order_by(Event.featured.desc(), Event.date, Event.id).limit(limit)]
    return [event.to_dict() for event in Event.all_by(
        category=category, status=status, start=now, limit=limit)]


def get_events_for_month(year, month, category=None, status=None):
    start = datetime(year, month, 1)
    if month == 12:
        end = datetime(year + 1, 1, 1) if year < 9999 else None
    else:
        end = datetime(year, month + 1, 1)
    return [event.to_dict() for event in Event.all_by(
        category=category, status=status, start=start, end=end)]
