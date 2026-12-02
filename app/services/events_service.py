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
            changes[name] = value.strip() if isinstance(value, str) else value

    if 'category' in changes and changes['category'] not in Event.CATEGORIES:
        raise ValueError('Invalid event category')
    if 'status' in changes and changes['status'] not in Event.STATUSES:
        raise ValueError('Invalid event status')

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
        return parsed
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f'{field} must be an ISO 8601 date or datetime') from exc


def get_upcoming_events(limit=20, category=None, status=None):
    now = datetime.now(PACIFIC).replace(tzinfo=None)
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
