"""Event persistence, migration, API validation, and admin authorization."""

from datetime import datetime

import pytest
from flask_migrate import upgrade
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import create_app, db
from app.config import Config
from app.models.event import Event
from app.models.media import MediaPost
from app.models.user import User


EVENT = {
    'title': 'Synthetic calendar test',
    'start_datetime': '2090-01-31T23:00',
    'end_datetime': '2090-02-01T01:00',
    'category': 'drill',
}


def test_crud_status_and_filters(admin_client):
    response = admin_client.post('/api/events', json={**EVENT, 'created_by': -1})
    assert response.status_code == 201
    event = response.json['event']
    assert event['created_by'] == User.query.filter_by(role='admin').one().id
    assert event['status'] == 'scheduled'
    event_id = event['id']
    path = f'/api/events/{event_id}'
    db.session.remove()
    assert Event.find(event_id).title == EVENT['title']
    assert [item.id for item in Event.all_by(category='drill', status='scheduled')] == [event_id]
    assert admin_client.get(path).json['event'] == event
    assert admin_client.get('/api/events?category=meeting').json == {'events': []}
    assert admin_client.get('/api/events?category=drill&status=scheduled').json == {'events': [event]}
    assert admin_client.get('/api/events/calendar?month=2&year=2090&category=drill').json['events'] == [event]

    assert admin_client.patch(path, json={'title': 'Changed', 'end_datetime': '2090-01-01'}).status_code == 400
    assert admin_client.patch(path, json={'status': 'invented'}).status_code == 400
    assert admin_client.patch(path, json={'title': 'Changed', 'status': 'invented'}).status_code == 400
    with pytest.raises(ValueError):
        Event.find(event_id).update_status('invented')
    db.session.remove()
    assert admin_client.get(path).json['event'] == event

    assert admin_client.patch(path, json={'title': 'Edited'}).json['event']['title'] == 'Edited'
    assert admin_client.patch(path, json={'status': 'cancelled'}).status_code == 200
    db.session.remove()
    assert Event.find(event_id).status == 'cancelled'
    assert Event.find(event_id).updated_at > Event.find(event_id).created_at
    assert admin_client.get('/api/events?status=scheduled').json == {'events': []}
    assert admin_client.get('/api/events?status=cancelled').json['events'][0]['id'] == event_id

    post = MediaPost(title='Synthetic attachment', media_url='/synthetic', event_id=event_id)
    db.session.add(post)
    db.session.commit()
    assert admin_client.delete(path).status_code == 200
    db.session.remove()
    assert Event.find(event_id) is None
    assert MediaPost.query.one().event_id is None
    assert admin_client.get(path).status_code == 404
    assert admin_client.delete(path).status_code == 404


@pytest.mark.parametrize('role, expected', [(None, 401), ('resident', 403), ('coordinator', 403), ('staff', 403)])
def test_event_writes_require_admin(client, role, expected):
    if role:
        user = User(email=f'{role}@example.test', password_hash='test', display_name='Synthetic', role=role)
        db.session.add(user)
        db.session.commit()
        with client.session_transaction() as session:
            session['_user_id'] = user.get_id()
    assert client.get('/api/events').status_code == 200
    assert client.post('/api/events', json=EVENT).status_code == expected
    assert client.patch('/api/events/1', json={'status': 'cancelled'}).status_code == expected
    assert client.delete('/api/events/1').status_code == expected


def test_bad_payloads_and_legacy_date(admin_client):
    for data in ([], {}, {**EVENT, 'title': '  '}, {**EVENT, 'category': None},
                 {**EVENT, 'location': []}, {**EVENT, 'status': []}, {**EVENT, 'status': None}):
        assert admin_client.post('/api/events', json=data).status_code == 400
    assert Event.all_by() == []
    for query in ('month=13', 'year=0', 'month=abc', 'category=invalid', 'status=invalid'):
        assert admin_client.get('/api/events/calendar?' + query).status_code == 400
    response = admin_client.post('/api/events', json={'title': 'Synthetic legacy', 'date': '2090-12-01'})
    assert response.status_code == 201
    assert response.json['event']['start_datetime'] == '2090-12-01T00:00:00'
    offset = admin_client.post('/api/events', json={'title': 'Synthetic offset', 'date': '2090-12-01T07:00:00Z'})
    assert offset.json['event']['start_datetime'] == '2090-11-30T23:00:00'


def test_write_failure_rolls_back_insert_and_delete(admin_client, monkeypatch):
    def fail_commit():
        db.session.flush()
        raise SQLAlchemyError('simulated transaction failure')

    with monkeypatch.context() as patch:
        patch.setattr(db.session, 'commit', fail_commit)
        assert admin_client.post('/api/events', json=EVENT).status_code == 500
    assert Event.all_by() == []
    event = Event(title='Synthetic rollback', date=datetime(2090, 1, 1)).create()
    post = MediaPost(title='Synthetic attachment', media_url='/synthetic', event_id=event.id)
    db.session.add(post)
    db.session.commit()
    with monkeypatch.context() as patch:
        patch.setattr(db.session, 'commit', fail_commit)
        assert admin_client.delete(f'/api/events/{event.id}').status_code == 500
    db.session.remove()
    assert Event.query.one().title == 'Synthetic rollback'
    assert MediaPost.query.one().event_id == Event.query.one().id


def test_production_migration_preserves_announcements_and_event_relationships(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "events.db"}')
    app = create_app(initialize_database=False)
    with app.app_context():
        upgrade(revision='0002_announcements')
        db.session.execute(text("INSERT INTO users (id, email, password_hash, display_name, role, "
                                "is_active, created_at) VALUES (1, 'legacy@example.test', 'test', 'Synthetic', "
                                "'admin', 1, '2026-01-01 00:00:00')"))
        db.session.execute(text("INSERT INTO events (id, title, date, created_by, created_at) "
                                "VALUES (42, 'Synthetic legacy', '2026-05-01 18:00:00', 1, '2026-01-02 00:00:00')"))
        db.session.execute(text("INSERT INTO media_posts (title, media_url, media_type, event_id, created_at) "
                                "VALUES ('Synthetic photo', '/synthetic', 'image', 42, '2026-05-01 19:00:00')"))
        db.session.execute(text("INSERT INTO announcements (id,message,level,is_active,created_by,created_at,updated_at) "
                                "VALUES (12,'Synthetic announcement','info',1,1,'2026-05-01 19:00:00','2026-05-01 19:00:00')"))
        db.session.commit()
        upgrade()
        upgrade()
        assert db.session.execute(text('SELECT id, message, created_by FROM announcements')).one() == (
            12, 'Synthetic announcement', 1)
        event = Event.find(42)
        assert event.creator.email == 'legacy@example.test'
        assert event.date == datetime(2026, 5, 1, 18)
        assert event.updated_at == event.created_at
        assert event.end_datetime is None
        assert (event.category, event.status) == ('community', 'scheduled')
        assert MediaPost.query.one().event_id == 42
        assert app.test_client().get('/api/ready').json['schema_revision'] == '0003_events_calendar'
