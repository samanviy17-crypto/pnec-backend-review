from datetime import datetime, timedelta
from uuid import uuid4

from app import db
from app.models.event import Event, PACIFIC
from app.models.user import User

COLORS = dict(primaryColor='#173562', secondaryColor='#eef9ff', bgColor='#ffffff',
              textColor='#142130', accentColor='#174b75')


def signed_in(app, role):
    user = User(email=f'{role}-{uuid4()}@example.test', password_hash='fixture',
                display_name='Fixture', role=role)
    db.session.add(user)
    db.session.commit()
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = user.get_id()
    return client, user


def test_theme_owner_and_cross_session_persistence(app, client):
    path = f'/api/preferences/themes/{uuid4()}'
    assert client.get('/api/preferences/themes').status_code == 401
    assert client.put(path, json={}).status_code == 401
    first, owner = signed_in(app, 'resident')
    second, _ = signed_in(app, 'resident')
    assert first.put(path, json={'name': 'Lake', 'colors': COLORS}).status_code == 200
    assert second.get('/api/preferences/themes').json['themes'] == []
    assert second.delete(path).status_code == 204
    new_browser = app.test_client()
    with new_browser.session_transaction() as session:
        session['_user_id'] = owner.get_id()
    assert new_browser.get('/api/preferences/themes').json['themes'][0]['name'] == 'Lake'
    assert first.put(path, json={'name': 'Update', 'colors': COLORS, 'user_id': 1}).status_code == 400
    assert first.put(path, json={'name': 'Update', 'colors': dict(COLORS, textColor='#ffffff')}).status_code == 400
    assert new_browser.put(path, json={'name': 'Updated', 'colors': COLORS}).status_code == 200
    assert first.get('/api/preferences/themes').json['themes'][0]['name'] == 'Updated'
    assert new_browser.delete(path).status_code == 204
    assert first.get('/api/preferences/themes').json['themes'] == []


def test_cpt_statistics_use_saved_rows_and_enforce_staff_scope(app, client):
    resident, _ = signed_in(app, 'resident')
    coordinator, _ = signed_in(app, 'coordinator')
    staff, _ = signed_in(app, 'staff')
    administrator, _ = signed_in(app, 'admin')
    for unauthorized, status in ((client, 401), (resident, 403), (coordinator, 403)):
        assert unauthorized.get('/api/cpt/stats').status_code == status
    assert resident.put(f'/api/preferences/themes/{uuid4()}', json={'name': 'Lake', 'colors': COLORS}).status_code == 200
    now = datetime.now(PACIFIC).replace(tzinfo=None)
    db.session.add_all([
        Event(title='Past', date=now-timedelta(days=1), category='drill'),
        Event(title='Upcoming', date=now+timedelta(days=1), category='training'),
        Event(title='In progress', date=now-timedelta(hours=1), end_datetime=now+timedelta(hours=1)),
        Event(title='Cancelled', date=now+timedelta(days=1), category='training', status='cancelled'),
    ])
    db.session.commit()
    for authorized in (staff, administrator):
        response = authorized.get('/api/cpt/stats')
        assert response.status_code == 200
        assert response.json['saved_themes'] == 1
        assert response.json['events'] == {
            'total': 4, 'upcoming': 1, 'ongoing': 1, 'completed': 1, 'cancelled': 1,
            'by_category': {'community': 1, 'training': 2, 'meeting': 0, 'drill': 1, 'other': 0},
        }
