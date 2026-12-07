"""Community events and their database operations."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import synonym

from app import db


PACIFIC = ZoneInfo('America/Los_Angeles')


class Event(db.Model):
    __tablename__ = 'events'

    CATEGORIES = ('community', 'training', 'meeting', 'drill', 'other')
    STATUSES = ('scheduled', 'cancelled')

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text)
    # Preserve the existing database column and callers using Event.date.
    date = db.Column(db.DateTime, nullable=False)
    start_datetime = synonym('date')
    end_datetime = db.Column(db.DateTime)
    location = db.Column(db.String(200))
    image_url = db.Column(db.String(500))
    category = db.Column(db.String(32), nullable=False, default='community', server_default='community')
    status = db.Column(db.String(16), nullable=False, default='scheduled', server_default='scheduled')
    featured = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    creator = db.relationship('User', back_populates='events_created', foreign_keys=[created_by])

    @classmethod
    def find(cls, event_id):
        return db.session.get(cls, event_id)

    @classmethod
    def all_by(cls, *, category=None, status=None, start=None, end=None, limit=None):
        query = cls.query
        if category is not None:
            query = query.filter_by(category=category)
        if status is not None:
            query = query.filter_by(status=status)
        if start is not None:
            query = query.filter((cls.date >= start) | (cls.end_datetime > start))
        if end is not None:
            query = query.filter(cls.date < end)
        query = query.order_by(cls.date, cls.id)
        return query.limit(limit).all()

    def validate(self):
        if not isinstance(self.title, str) or not self.title.strip() or len(self.title) > 200:
            raise ValueError('title must contain 1 to 200 characters')
        if not isinstance(self.date, datetime):
            raise ValueError('start_datetime is required')
        if self.end_datetime is not None and (
            not isinstance(self.end_datetime, datetime) or self.end_datetime <= self.date
        ):
            raise ValueError('end_datetime must be after start_datetime')
        if self.category not in self.CATEGORIES:
            raise ValueError('Invalid event category')
        if self.status not in self.STATUSES:
            raise ValueError('Invalid event status')
        for name, limit in (('description', 10000), ('location', 200), ('image_url', 500)):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or len(value) > limit):
                raise ValueError(f'{name} must contain at most {limit} characters')

    def create(self):
        self.category = 'community' if self.category is None else self.category
        self.status = 'scheduled' if self.status is None else self.status
        try:
            self.validate()
            db.session.add(self)
            db.session.commit()
        except (SQLAlchemyError, ValueError):
            db.session.rollback()
            raise
        return self

    def update(self, changes):
        try:
            for name, value in changes.items():
                setattr(self, name, value)
            self.validate()
            db.session.commit()
        except (SQLAlchemyError, ValueError):
            db.session.rollback()
            raise
        return self

    def update_status(self, status):
        if status not in self.STATUSES:
            raise ValueError('Invalid event status')
        return self.update({'status': status})

    def delete(self):
        from app.models.media import MediaPost

        try:
            # Keep the gallery items and remove their optional link.
            MediaPost.query.filter_by(event_id=self.id).update({'event_id': None})
            db.session.delete(self)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            raise

    @staticmethod
    def calendar_instant(value):
        # The earlier occurrence is the historical default for repeated Pacific hours.
        aware = value.replace(tzinfo=PACIFIC)
        instant = aware.astimezone(timezone.utc)
        if instant.astimezone(PACIFIC).replace(tzinfo=None) != value:
            return None
        return instant.isoformat()

    def to_dict(self):
        start = self.date.isoformat()
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'date': start,
            'start_datetime': start,
            'end_datetime': self.end_datetime.isoformat() if self.end_datetime else None,
            'timezone': PACIFIC.key,
            'start_utc': self.calendar_instant(self.date),
            'end_utc': self.calendar_instant(self.end_datetime) if self.end_datetime else None,
            'location': self.location,
            'image_url': self.image_url,
            'category': self.category,
            'status': self.status,
            'featured': self.featured,
            'created_by': self.created_by,
            'created_at': self.created_at.isoformat(),
            'updated_at': (self.updated_at or self.created_at).isoformat(),
        }

    def __repr__(self):
        return f'<Event {self.id}: {self.title}>'
