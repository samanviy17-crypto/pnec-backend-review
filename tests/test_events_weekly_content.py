import pytest
from datetime import datetime, timedelta
from uuid import uuid4

from flask_migrate import upgrade
from sqlalchemy import text

from app import create_app, db
from app.config import Config
from app.models.event import PACIFIC
from app.models.user import User


def account(app, role):
    user = User(email=f'{uuid4()}@example.test', password_hash='fixture', display_name='Fixture', role=role)
    db.session.add(user)
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = user.get_id()
    return client


def test_home_promotion_filters_and_orders(client, admin_client):
    now = datetime.now(PACIFIC).replace(tzinfo=None)
    for name, day, featured, state in [
        ('First', 1, False, 'scheduled'), ('Featured', 3, True, 'scheduled'),
        ('Cancelled', 2, True, 'cancelled'), ('Expired', -1, True, 'scheduled'),
    ]:
        response = admin_client.post('/api/events', json={
            'title': name, 'start_datetime': (now + timedelta(days=day)).isoformat(),
            'featured': featured, 'status': state,
        })
        assert response.status_code == 201
    events = client.get('/api/events?promotion=1').json['events']
    assert [event['title'] for event in events] == ['Featured', 'First']
    id = events[0]['id']
    assert client.get(f'/api/events/{id}').json['event']['featured'] is True
    assert admin_client.patch(f'/api/events/{id}', json={'featured':'false'}).status_code == 400
    assert admin_client.patch(f'/api/events/{id}', json={'featured':False}).status_code == 200
    assert [event['title'] for event in client.get('/api/events?promotion=1').json['events']] == ['First', 'Featured']


@pytest.mark.parametrize('publisher_role', ('staff', 'admin'))
def test_tip_staff_draft_schedule_translation_and_edit(app, client, monkeypatch, publisher_role):
    monkeypatch.setattr('app.services.risk_service.get_risk_assessment', lambda: None)
    staff, resident = account(app, publisher_role), account(app, 'resident')
    manage = '/api/preparedness/weekly/manage'
    feed = '/api/preparedness/weekly'
    today = datetime.now(PACIFIC).date()
    monday = today - timedelta(days=today.weekday())
    data = {'title':'Fixture', 'body':'Emergency contacts', 'week_start':monday.isoformat(),
            'threat':'general', 'published':False, 'source_url':'https://www.ready.gov/plan',
            'translations':{'ar':{'title':'خطة', 'body':'راجع خطة الطوارئ'}}}
    assert client.get(manage).status_code == 401
    assert resident.get(manage).status_code == 403
    assert resident.post(feed, json=data).status_code == 403
    # An omitted flag leaves the new tip and its translations private.
    data.pop('published')
    row = staff.post(feed, json=data)
    assert row.json['published'] is False
    for language in ('en','es','hi','ko','ar','zh'):
        assert client.get(feed + '?lang=' + language).json['tips'] == []
    assert row.status_code == 201
    path = manage + '/' + str(row.json['id'])
    assert client.get(feed).json['tips'] == []
    assert resident.patch(path, json={'published': True}).status_code == 403
    assert staff.patch(path, json={'published':True, 'week_start':(monday + timedelta(days=7)).isoformat()}).status_code == 200
    assert client.get(feed).json['tips'] == []
    assert staff.patch(path, json={'week_start':monday.isoformat()}).status_code == 200
    assert client.get(feed + '?lang=ar').json['tips'][0]['language'] == 'ar'
    assert client.get(feed + '?lang=ko').json['tips'][0]['title'] == 'Fixture'
    assert staff.patch(path, json={'body':'Updated contacts'}).status_code == 200
    assert staff.get(manage).json['tips'][0]['body'] == 'Updated contacts'
    assert staff.patch(path, json={'source_url':'javascript:alert(1)'}).status_code == 400
    # Withdrawal removes the tip from this week's public feed while retaining the editorial record.
    assert staff.patch(path, json={'published': False}).status_code == 200
    withdrawn = next(tip for tip in staff.get(manage).json['tips'] if tip['id'] == row.json['id'])
    assert withdrawn['published'] is False
    assert withdrawn['body'] == 'Updated contacts'
    assert withdrawn['translations'] == data['translations']
    assert all(tip['title'] != 'Fixture' for tip in client.get(feed).json['tips'])



def test_upgrade_preserves_legacy_tip(monkeypatch, tmp_path):
    monkeypatch.setattr(Config, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "legacy.db"}')
    app = create_app(initialize_database=False)
    with app.app_context():
        upgrade(revision='0005_saved_themes')
        db.session.execute(text("""
            INSERT INTO weekly_tips(id,title,body,threat,week_start)
            VALUES (15,'Original','Saved text','general','2026-01-05')
        """))
        db.session.commit()
        upgrade()
        assert db.session.execute(text('SELECT id,title,body,published FROM weekly_tips')).one() == (
            15, 'Original', 'Saved text', 0)


def test_calendar_export_instants_cover_pacific_daylight_transitions(admin_client):
    events = '/api/events'
    rejected = admin_client.post(events, json={
        'title': 'Nonexistent time', 'start_datetime': '2026-03-08T02:30:00',
    })
    assert rejected.status_code == 400
    response = admin_client.post(events, json={
        'title': 'Spring transition', 'start_datetime': '2026-03-08T01:45:00',
        'end_datetime': '2026-03-08T03:15:00',
    })
    assert response.status_code == 201
    assert response.json['event']['start_utc'] == '2026-03-08T09:45:00+00:00'
    assert response.json['event']['end_utc'] == '2026-03-08T10:15:00+00:00'
    repeated = admin_client.post(events, json={
        'title': 'Earlier repeated time', 'start_datetime': '2026-11-01T01:30:00',
    })
    assert repeated.json['event']['start_utc'] == '2026-11-01T08:30:00+00:00'
