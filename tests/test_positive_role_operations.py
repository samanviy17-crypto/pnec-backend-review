"""Verify permitted account operations against isolated, real database rows."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app import db
from app.models.neighborhood import Neighborhood
from app.models.operations import (HazardReport, HouseholdPreparedness, ResidentCheckIn,
                                   SupplyDrive, SupplyPledge, TaskSignup, VolunteerTask)
from app.models.saved_theme import SavedTheme
from app.models.user import VALID_ROLES, User
from app.services.preparedness_service import QUIZ

PALETTE = dict(primaryColor='#173562', secondaryColor='#eef9ff', bgColor='#ffffff',
               textColor='#142130', accentColor='#174b75')


@pytest.fixture
def identities(app):
    result = {}
    first, second = Neighborhood.query.order_by(Neighborhood.id).limit(2).all()
    for role in VALID_ROLES:
        account = User(email=f'verify-{role}@example.test', role=role, password_hash='fixture',
                       display_name=role, neighborhood_id=(second if role == 'staff' else first).id)
        db.session.add(account)
        db.session.flush()
        browser = app.test_client()
        with browser.session_transaction() as session:
            session['_user_id'] = account.get_id()
            session['_fresh'] = True
        result[role] = browser, account.id
    db.session.commit()
    return result


@pytest.mark.parametrize('role', VALID_ROLES)
def test_account_profile_and_deactivation(app, identities, role):
    browser, user_id = identities[role]
    friends = set(User.query.filter_by(is_active=True).with_entities(User.id))
    response = browser.get('/api/auth/me')
    assert response.status_code == 200 and response.json['user']['id'] == user_id
    response = browser.patch('/api/auth/profile', json={'display_name': 'Edited Phase 9B account'})
    assert response.status_code == 200 and response.json['user']['display_name'] == 'Edited Phase 9B account'
    user = db.session.get(User, user_id)
    assert user.display_name == 'Edited Phase 9B account' and user.role == role

    response = browser.patch('/api/auth/me/inactive')
    assert response.status_code == (403 if role == 'admin' else 200)
    assert user.is_active is (role == 'admin')
    assert set(User.query.filter_by(is_active=True).with_entities(User.id)) == (
        friends if role == 'admin' else friends - {(user_id,)})
    if role != 'admin':
        assert browser.get('/api/auth/me').status_code == 401


@pytest.mark.parametrize('role', VALID_ROLES)
def test_theme_mutations_are_account_scoped(app, identities, role):
    browser, user_id = identities[role]
    neighbor, other_id = identities['resident' if role != 'resident' else 'admin']
    theme_id = str(uuid4())
    path = f'/api/preferences/themes/{theme_id}'
    assert neighbor.put(path, json={'name': 'Other account', 'colors': PALETTE}).status_code == 200
    for name in ('First save', 'Second save'):
        response = browser.put(path, json={'name': name, 'colors': PALETTE})
        assert response.status_code == 200
        assert db.session.get(SavedTheme, (user_id, theme_id)).name == name
        assert db.session.get(SavedTheme, (other_id, theme_id)).name == 'Other account'
    response = browser.get('/api/preferences/themes')
    assert response.status_code == 200
    assert [theme['name'] for theme in response.json['themes']] == ['Second save']
    assert browser.delete(path).status_code == 204
    assert db.session.get(SavedTheme, (user_id, theme_id)) is None
    assert db.session.get(SavedTheme, (other_id, theme_id)).name == 'Other account'


@pytest.mark.parametrize('role', VALID_ROLES)
def test_household_plan_and_quiz_are_account_scoped(app, identities, role):
    browser, user_id = identities[role]
    neighbor, other_id = identities['resident' if role != 'resident' else 'admin']
    assert neighbor.patch('/api/preparedness', json={'meeting_point': 'Other meeting point'}).status_code == 200
    response = browser.patch('/api/preparedness', json={
        'meeting_point': 'Synthetic meeting point', 'items': {'water': True}})
    assert response.status_code == 200 and response.json['items'] == {'water': True}
    answers = {key: True for key, _, _ in QUIZ}
    response = browser.post('/api/preparedness/quiz', json={'answers': answers})
    assert response.status_code == 200 and response.json['score'] == 100
    response = browser.get('/api/preparedness')
    assert response.status_code == 200
    assert response.json['quiz_answers'] == answers
    assert HouseholdPreparedness.query.filter_by(user_id=user_id).one().meeting_point == 'Synthetic meeting point'
    assert HouseholdPreparedness.query.filter_by(user_id=other_id).one().meeting_point == 'Other meeting point'


def test_administrator_changes_only_the_selected_account(app, identities):
    browser, _ = identities['admin']
    _, target = identities['resident']
    _, other = identities['coordinator']
    staff, _ = identities['staff']
    for operator in (browser, staff):
        response = operator.get('/api/admin/users')
        assert response.status_code == 200 and target in {user['id'] for user in response.json['users']}
    for path, marker in (('/api/admin/accounts', b'Backend Accounts'), ('/api/admin/operations', b'Operations')):
        response = browser.get(path)
        assert response.status_code == 200 and marker in response.data
    response = browser.patch(f'/api/admin/users/{target}/role', json={'role': 'coordinator'})
    assert response.status_code == 200 and db.session.get(User, target).role == 'coordinator'
    response = browser.patch(f'/api/admin/users/{target}/deactivate')
    assert response.status_code == 200 and not db.session.get(User, target).is_active
    assert db.session.get(User, other).is_active and db.session.get(User, other).role == 'coordinator'


def shift_payload(neighborhood_id):
    return {'title': 'Synthetic shift', 'capacity': 5,
            'starts_at': (datetime.now(timezone.utc) + timedelta(days=1)).isoformat(),
            'neighborhood_id': neighborhood_id}


@pytest.mark.parametrize('role', ('coordinator', 'staff', 'admin'))
def test_task_management_and_hazard_updates(app, identities, role):
    browser, user_id = identities[role]
    resident, resident_id = identities['resident']
    neighborhood = db.session.get(User, user_id).neighborhood_id
    task = browser.post('/api/volunteer/tasks', json=shift_payload(neighborhood))
    assert task.status_code == 201
    task_id = task.json['id']
    assert db.session.get(VolunteerTask, task_id).created_by == user_id
    close = browser.patch(f'/api/volunteer/tasks/{task_id}', json={'closed': True})
    assert close.status_code == 200 and db.session.get(VolunteerTask, task_id).closed
    report = resident.post('/api/hazards', json={
        'neighborhood_id': neighborhood, 'category': 'route', 'location': 'Fixture route',
        'description': 'Synthetic description'})
    assert report.status_code == 201
    report_id = report.json['id']
    update = browser.patch(f'/api/hazards/{report_id}', json={'status': 'resolved'})
    assert update.status_code == 200 and db.session.get(HazardReport, report_id).status == 'resolved'
    assert db.session.get(HazardReport, report_id).user_id == resident_id
    if role == 'coordinator':
        other_neighborhood = db.session.get(User, identities['staff'][1]).neighborhood_id
        other_task = identities['admin'][0].post('/api/volunteer/tasks', json=shift_payload(other_neighborhood))
        other_id = other_task.json['id']
        assert browser.patch(f'/api/volunteer/tasks/{other_id}', json={'closed': True}).status_code == 403
        assert not db.session.get(VolunteerTask, other_id).closed


@pytest.mark.parametrize('role', VALID_ROLES)
def test_checkins_hazard_visibility_and_owned_signups(app, identities, role):
    browser, user_id = identities[role]
    admin, _ = identities['admin']
    neighbor, other_id = identities['staff' if role != 'staff' else 'resident']
    neighborhood = db.session.get(User, user_id).neighborhood_id
    other_neighborhood = db.session.get(User, other_id).neighborhood_id
    assert other_neighborhood != neighborhood
    assert neighbor.put('/api/check-ins', json={'status': 'safe'}).status_code == 200
    assert browser.put('/api/check-ins', json={'status': 'need_help', 'neighborhood_id': other_neighborhood}).status_code == 200
    assert db.session.get(ResidentCheckIn, user_id).neighborhood_id == neighborhood
    visible_ids = {user_id, other_id} if role in ('admin', 'staff') else {user_id}
    checkins = browser.get('/api/check-ins')
    assert checkins.status_code == 200
    assert {row['user_id'] for row in checkins.json['check_ins']} == visible_ids
    assert browser.delete('/api/check-ins').status_code == 200
    assert db.session.get(ResidentCheckIn, user_id) is None
    assert db.session.get(ResidentCheckIn, other_id).status == 'safe'

    def report(session, area):
        response = session.post('/api/hazards', json={
            'neighborhood_id': area, 'category': 'route', 'location': 'Fixture location',
            'description': 'Synthetic hazard'})
        assert response.status_code == 201
        return response.json['id']

    ours = report(browser, neighborhood)
    theirs = report(neighbor, other_neighborhood)
    assert db.session.get(HazardReport, ours).user_id == user_id
    hazards = browser.get('/api/hazards')
    assert hazards.status_code == 200
    assert {row['id'] for row in hazards.json['hazards']} == (
        {ours, theirs} if role in ('admin', 'staff') else {ours})

    response = admin.post('/api/volunteer/tasks', json=shift_payload(neighborhood))
    assert response.status_code == 201
    task_id = response.json['id']
    path = f'/api/volunteer/tasks/{task_id}/signup'
    assert neighbor.post(path).status_code == 200
    assert browser.post(path).status_code == 200
    assert db.session.get(TaskSignup, (task_id, user_id)) is not None
    assert browser.delete(path).status_code == 200
    assert db.session.get(TaskSignup, (task_id, user_id)) is None
    assert db.session.get(TaskSignup, (task_id, other_id)) is not None
    assert db.session.get(VolunteerTask, task_id).claimed_count == 1


@pytest.mark.parametrize('role', VALID_ROLES)
def test_pledge_visibility_and_receipt_permissions(app, identities, role):
    browser, user_id = identities[role]
    admin, _ = identities['admin']
    neighbor, _ = identities['resident' if role != 'resident' else 'admin']
    manager = browser if role in ('staff', 'admin') else admin
    drive = manager.post('/api/supply-drives', json={'title': 'Fixture drive', 'unit': 'kits', 'goal': 5})
    assert drive.status_code == 201
    drive_id = drive.json['id']
    path = f'/api/supply-drives/{drive_id}/pledges'
    response = browser.post(path, json={'quantity': 2})
    assert response.status_code == 201
    own = response.json['id']
    response = neighbor.post(path, json={'quantity': 1})
    assert response.status_code == 201
    other = response.json['id']
    assert db.session.get(SupplyPledge, own).user_id == user_id
    response = browser.get(path)
    assert response.status_code == 200
    assert {row['id'] for row in response.json['pledges']} == (
        {own, other} if role in ('staff', 'admin') else {own})
    response = manager.patch(f'/api/supply-pledges/{other}/receive')
    assert response.status_code == 200
    assert db.session.get(SupplyPledge, other).fulfilled
    assert not db.session.get(SupplyPledge, own).fulfilled
    assert response.json['received'] == 1
    response = manager.patch(f'/api/supply-drives/{drive_id}', json={'closed': True})
    assert response.status_code == 200 and db.session.get(SupplyDrive, drive_id).closed


def test_cms_page_revisions_restore_only_the_requested_page(app, identities):
    from app.models.page_template import PageTemplate

    browser, user_id = identities['admin']
    page = '/api/cms/page/synthetic-9b'
    other = '/api/cms/page/synthetic-9b-copy'
    assert browser.post(f'{page}/create').status_code == 201
    change = browser.patch(f'{page}/draft', json={'patches': [{'op': 'add', 'type': 'hero'}]})
    assert change.status_code == 200 and len(change.json['template']['order']) == 1
    assert browser.post(f'{page}/duplicate', json={'target_slug': 'synthetic-9b-copy'}).status_code == 201

    response = browser.get(f'{page}?state=draft')
    assert response.status_code == 200 and response.json['template'] == change.json['template']
    exported = browser.get(f'{page}/export')
    assert exported.status_code == 200 and exported.json['draft'] == change.json['template']
    assert browser.get(f'{other}/export').json['draft'] == exported.json['draft']
    response = browser.get('/api/cms/audit?page=synthetic-9b')
    assert response.status_code == 200
    assert any(event.get('page_slug') == 'synthetic-9b' and event['updated_by'] == user_id
               for event in response.json['events'])
    response = browser.patch(f'{page}/seo', json={'updates': {'title': 'Synthetic SEO title'}})
    assert response.status_code == 200
    assert browser.get(f'{page}/seo').json['title'] == 'Synthetic SEO title'
    assert browser.get(f'{other}/seo').json.get('title') != 'Synthetic SEO title'

    revisions = browser.get(f'{page}/revisions')
    assert revisions.status_code == 200
    revision = revisions.json['revisions'][0]
    assert revision['created_by_name'] == 'admin'
    rev_id = revision['id']
    assert browser.post(f'{other}/revert/{rev_id}').status_code == 404
    response = browser.post(f'{page}/revert/{rev_id}')
    assert response.status_code == 200
    assert PageTemplate.query.filter_by(page_slug='synthetic-9b', state='draft').one().get_template()['order'] == []
    assert PageTemplate.query.filter_by(page_slug='synthetic-9b-copy', state='draft').one().get_template() == exported.json['draft']
    response = browser.post(f'{page}/import', json={'template': exported.json['draft']})
    assert response.status_code == 200
    assert PageTemplate.query.filter_by(page_slug='synthetic-9b', state='draft').one().get_template()['order'] == exported.json['draft']['order']


@pytest.mark.parametrize('role', ('staff', 'admin'))
def test_answer_queue_claims_and_updates_the_correct_question(app, identities, role):
    from app.models.faq import UserQuestion

    browser, user_id = identities[role]
    question, other = [
        UserQuestion(display_name='Synthetic Submitter', email='submitter@example.test', question_text=text)
        for text in ('Synthetic question', 'Other question')
    ]
    db.session.add_all([question, other])
    db.session.commit()
    response = browser.get('/api/questions?status=open')
    assert response.status_code == 200
    assert {row['id'] for row in response.json['questions']} == {question.id, other.id}
    assert browser.patch(f'/api/questions/{question.id}/claim').status_code == 200
    assert question.claimed_by_staff_id == user_id
    response = browser.patch(f'/api/questions/{question.id}/answer', json={'answer_text': 'Synthetic answer'})
    assert response.status_code == 200
    assert question.status == 'answered' and question.answer_text == 'Synthetic answer'
    assert other.status == 'open' and other.answer_text is None


@pytest.mark.parametrize('role', ('coordinator', 'staff', 'admin'))
def test_authorized_upload_persists_media_and_uses_disposable_folder(app, identities, tmp_path, role):
    from io import BytesIO
    from pathlib import Path
    from app.models.media import MediaPost

    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    browser, user_id = identities[role]
    contents = b'Synthetic media file'
    response = browser.post('/api/media', data={'title': 'Synthetic upload',
                                               'file': (BytesIO(contents), 'fixture.jpeg')})
    assert response.status_code == 201
    post = db.session.get(MediaPost, response.json['post']['id'])
    assert post.uploaded_by == user_id and post.title == 'Synthetic upload'
    assert (tmp_path / Path(post.media_url).name).read_bytes() == contents


def test_admin_override_and_site_configuration_writes_are_scoped(app, identities, tmp_path):
    from io import BytesIO
    from app.models.media import MediaPost
    from app.models.page_override import PageOverride
    from app.models.site_config import SiteConfig

    admin, user_id = identities['admin']
    base = '/api/overrides/synthetic'
    other = '/api/overrides/synthetic-other'
    for path in (base, other):
        response = admin.post(path, json={'element_id': 'hero', 'content': 'Synthetic content'})
        assert response.status_code == 200
    response = admin.post(f'{base}/bulk', json={'overrides': {'hero': 'Edited', 'footer': 'Fixture footer'}})
    assert response.status_code == 200
    response = admin.get('/api/overrides/all')
    assert response.status_code == 200
    assert {row['content'] for row in response.json['pages']['synthetic']} == {'Edited', 'Fixture footer'}
    assert admin.delete(f'{base}/hero').status_code == 200
    assert PageOverride.query.filter_by(page_slug='synthetic', element_id='hero').one_or_none() is None
    response = admin.delete(f'{base}/all')
    assert response.status_code == 200 and response.json['removed'] == 1
    assert PageOverride.query.filter_by(page_slug='synthetic-other').one().content == 'Synthetic content'

    first = SiteConfig(key='synthetic-a', value='A', label='A')
    second = SiteConfig(key='synthetic-b', value='B', label='B')
    db.session.add_all([first, second])
    db.session.commit()
    assert admin.patch('/api/site-config/synthetic-a', json={'value': 'New A'}).status_code == 200
    assert first.value == 'New A' and first.updated_by == user_id
    response = admin.patch('/api/site-config/bulk', json={'updates': {'synthetic-b': 'New B'}})
    assert response.status_code == 200 and response.json['updated_keys'] == ['synthetic-b']
    assert second.value == 'New B' and first.value == 'New A'
    assert admin.delete('/api/site-config/synthetic-a').status_code == 200
    assert SiteConfig.query.filter_by(key='synthetic-a').one_or_none() is None
    assert SiteConfig.query.filter_by(key='synthetic-b').one().value == 'New B'

    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    response = admin.post('/api/site-config/upload-image', data={'title': 'Fixture image',
                         'file': (BytesIO(b'Synthetic image'), 'fixture.jpeg')})
    assert response.status_code == 200
    post = MediaPost.query.filter_by(media_url=response.json['url']).one()
    assert post.uploaded_by == user_id and post.title == 'Fixture image'


def test_administrator_security_events_and_lockout_lifecycle(app, identities, tmp_path):
    from app.models.security_event import SecurityEvent
    from app.utils.security import is_account_locked, record_login_failure

    app.config.update(RATE_LIMIT_STORAGE='file', SECURITY_STATE_PATH=str(tmp_path / 'limits.json'))
    admin, _ = identities['admin']
    previous = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=200)
    obsolete = SecurityEvent(kind='synthetic_obsolete', severity='info', created_at=previous)
    recent = SecurityEvent(kind='synthetic_recent', severity='warning')
    db.session.add_all([obsolete, recent])
    db.session.commit()
    obsolete_id = obsolete.id
    events = admin.get('/api/security/events?kind=synthetic_recent')
    assert events.status_code == 200 and [item['id'] for item in events.json['events']] == [recent.id]
    summary = admin.get('/api/security/summary')
    assert summary.status_code == 200 and ['synthetic_recent', 1] in summary.json['last_7d']['top_kinds']
    for email in ('synthetic@example.test', 'other@example.test'):
        for _ in range(5):
            record_login_failure(email)
    lockouts = admin.get('/api/security/lockouts')
    assert lockouts.status_code == 200
    assert {item['email'] for item in lockouts.json['lockouts']} == {'synthetic@example.test', 'other@example.test'}
    response = admin.post('/api/security/unlock', json={'email': 'synthetic@example.test'})
    assert response.status_code == 200
    assert not is_account_locked('synthetic@example.test')[0] and is_account_locked('other@example.test')[0]
    response = admin.post('/api/security/events/prune', json={'retention_days': 90})
    assert response.status_code == 200 and response.json['pruned'] == 1
    assert db.session.get(SecurityEvent, obsolete_id) is None
    assert db.session.get(SecurityEvent, recent.id) is not None


def test_blog_draft_crud_visibility_and_unrelated_record(app, identities):
    from app.models.blog import BlogPost

    browser, _ = identities['admin']
    response = browser.post('/api/blog', json={'title': 'Synthetic baseline post', 'content': 'Synthetic draft'})
    assert response.status_code == 201
    post_id, slug = response.json['post']['id'], response.json['post']['slug']
    other = BlogPost(title='Synthetic published post', slug='synthetic-published', content='Fixture', published=True)
    db.session.add(other)
    db.session.commit()
    response = browser.get('/api/blog?all=1')
    assert response.status_code == 200 and {p['id'] for p in response.json['posts']} == {post_id, other.id}
    response = browser.get(f'/api/blog/{slug}')
    assert response.status_code == 200 and response.json['post']['content'] == 'Synthetic draft'
    for unauthorized in (app.test_client(), *(identities[role][0] for role in VALID_ROLES if role != 'admin')):
        assert unauthorized.get(f'/api/blog/{slug}').status_code == 404
        assert unauthorized.get(f'/api/blog/{other.slug}').status_code == 200
    response = browser.patch(f'/api/blog/{post_id}', json={'content': 'Edited synthetic draft'})
    assert response.status_code == 200 and db.session.get(BlogPost, post_id).content == 'Edited synthetic draft'
    assert browser.delete(f'/api/blog/{post_id}').status_code == 200
    assert db.session.get(BlogPost, post_id) is None
    assert other.content == 'Fixture'


@pytest.mark.parametrize('role', ('staff', 'admin'))
def test_staff_reads_populated_operational_and_feedback_aggregates(app, identities, role):
    from app.models.faq import FaqFeedback, FaqItem

    browser, _ = identities[role]
    _, resident_id = identities['resident']
    resident = db.session.get(User, resident_id)
    area = Neighborhood(number=9999, name='Synthetic operations area', zone='A')
    db.session.add(area)
    db.session.flush()
    resident.neighborhood_id = area.id
    db.session.get(User, identities['coordinator'][1]).neighborhood_id = area.id
    item = FaqItem.query.first()
    db.session.add(FaqFeedback(item_id=item.id, voter_key='user:' + str(resident_id), helpful=False))
    db.session.commit()
    response = browser.get('/api/faq/feedback')
    assert response.status_code == 200 and response.json['feedback'][0]['votes'] == 1
    assert response.json['feedback'][0]['not_helpful'] == 1
    response = browser.get('/api/admin/operations/data')
    assert response.status_code == 200
    neighborhood = next(row for row in response.json['recommendations'] if row['id'] == resident.neighborhood_id)
    assert neighborhood['resident_count'] == 2 and neighborhood['volunteer_count'] == 1


def test_administrator_reads_persisted_draft_theme(app, identities):
    browser, _ = identities['admin']
    response = browser.patch('/api/cms/theme/draft', json={'updates': {'color_primary': '#111111'}})
    assert response.status_code == 200
    response = browser.get('/api/cms/theme?state=draft')
    assert response.status_code == 200 and response.json['tokens']['color_primary'] == '#111111'
    assert browser.get('/api/cms/theme').json['tokens']['color_primary'] != '#111111'
    css = browser.get('/api/cms/theme.css?state=draft')
    assert css.status_code == 200 and b'--cms-color-primary: #111111' in css.data
    assert css.cache_control.private and css.cache_control.no_store


def test_private_volunteer_details_and_targeted_updates(app, identities):
    from app.models.volunteer_interest import VolunteerInterest

    browser, _ = identities['admin']
    records = [VolunteerInterest(name='Synthetic volunteer', email=f'{i}@example.test', role='cert_volunteer')
               for i in range(2)]
    db.session.add_all(records)
    db.session.commit()
    first, second = records
    response = browser.get('/api/volunteer/interests', query_string={'q': first.email})
    assert response.status_code == 200 and [item['id'] for item in response.json['items']] == [first.id]
    response = browser.patch(f'/api/volunteer/interests/{first.id}',
                             json={'status': 'contacted', 'note': 'Synthetic follow-up'})
    assert response.status_code == 200
    assert first.status == 'contacted' and 'Synthetic follow-up' in first.admin_notes
    assert second.status == 'new' and second.admin_notes is None


@pytest.mark.parametrize('role', ('staff', 'admin'))
def test_staff_announcement_list_includes_inactive_rows(app, identities, role):
    from app.models.announcement import Announcement

    browser, _ = identities[role]
    rows = [Announcement(message=f'Synthetic announcement {i}', level='info', is_active=bool(i))
            for i in range(2)]
    db.session.add_all(rows)
    db.session.commit()
    response = browser.get('/api/announcements/all')
    assert response.status_code == 200
    assert {item['id'] for item in response.json['announcements']} == {row.id for row in rows}
    public = app.test_client().get('/api/announcements')
    assert public.status_code == 200 and [item['id'] for item in public.json['announcements']] == [rows[1].id]
