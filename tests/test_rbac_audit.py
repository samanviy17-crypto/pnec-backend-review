"""Verify account and staff permissions with the application authorization guards."""

import pytest

from app import db
from app.models.neighborhood import Neighborhood
from app.models.user import User


@pytest.mark.parametrize('role', [None, 'resident', 'coordinator', 'staff', 'admin'])
def test_announcement_and_staff_route_guards(app, client, role):
    if role:
        user = User(email=f'{role}@example.test', password_hash='fixture', display_name='Fixture', role=role)
        db.session.add(user)
        db.session.commit()
        with client.session_transaction() as session:
            session['_user_id'] = user.get_id()
    staff = 200 if role in ('staff', 'admin') else 403 if role else 401
    admin_write = 201 if role == 'admin' else 403 if role else 401
    assert client.get('/api/announcements').status_code == 200
    assert client.get('/api/announcements/all').status_code == staff
    assert client.get('/api/admin/operations/data').status_code == staff
    assert client.get('/api/admin/users').status_code == staff
    assert client.get('/api/cpt/stats').status_code == staff
    assert client.get('/api/preparedness/weekly/manage').status_code == staff
    assert client.get('/api/preferences/themes').status_code == (200 if role else 401)
    assert client.get('/api/volunteer/interests').status_code == (200 if role == 'admin' else 401)
    response = client.post('/api/announcements', json={'message': 'Fixture', 'level': 'info'})
    assert response.status_code == admin_write
    assert len(client.get('/api/announcements').json['announcements']) == (admin_write == 201)


def test_profile_cannot_change_coordinator_authorization_scope(app, client):
    first, second = Neighborhood.query.order_by(Neighborhood.id).limit(2).all()
    coordinator = User(email='coordinator@example.test', password_hash='fixture',
                       display_name='Fixture', role='coordinator', neighborhood_id=first.id)
    db.session.add(coordinator)
    db.session.commit()
    with client.session_transaction() as session:
        session['_user_id'] = coordinator.get_id()
    assert client.patch('/api/auth/profile', json={'neighborhood_id': second.id}).status_code == 403
    assert client.patch('/api/auth/profile', json={'neighborhood_id': None}).status_code == 403
    assert client.patch('/api/auth/profile', json={'role': 'admin'}).status_code == 400
    assert client.patch('/api/auth/profile', json={'neighborhood_id': first.id, 'display_name': 'Updated'}).status_code == 200
    assert client.get('/api/auth/me').json['user']['neighborhood_id'] == first.id


@pytest.mark.parametrize('role', [None, 'resident', 'coordinator', 'staff', 'admin'])
def test_announcement_update_and_delete_with_existing_target(app, client, role):
    from app.models.announcement import Announcement

    announcement = Announcement(message='Original fixture', level='info', is_active=True)
    db.session.add(announcement)
    if role:
        user = User(email=f'edit-{role}@example.test', password_hash='fixture',
                    display_name='Fixture', role=role)
        db.session.add(user)
        db.session.flush()
        with client.session_transaction() as session:
            session['_user_id'] = user.get_id()
    db.session.commit()
    announcement_id = announcement.id
    target = f'/api/announcements/{announcement_id}'
    expected = 200 if role == 'admin' else 403 if role else 401

    response = client.patch(target, json={'message': 'Updated fixture', 'is_active': False})
    assert response.status_code == expected
    current = db.session.get(Announcement, announcement_id)
    assert current.message == ('Updated fixture' if role == 'admin' else 'Original fixture')
    assert current.is_active is (role != 'admin')
    assert client.delete(target).status_code == expected
    assert (db.session.get(Announcement, announcement_id) is None) is (role == 'admin')
