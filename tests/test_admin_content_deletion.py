"""Exercise legacy administration deletes using disposable rows."""
import pytest

from app import db
from app.models.faq import FaqCategory, FaqFeedback, FaqItem
from app.models.media import MediaPost
from tests.test_positive_role_operations import identities  # noqa: F401


@pytest.mark.parametrize('role, expected', [
    ('guest', 401), ('resident', 403), ('coordinator', 403), ('staff', 403), ('admin', 204),
])
def test_legacy_content_deletion_is_scoped(app, identities, tmp_path, role, expected):
    browser = app.test_client() if role == 'guest' else identities[role][0]
    category = FaqCategory.query.first()
    items = [FaqItem(category_id=category.id, question=f'Fixture question {i}', answer='Synthetic')
             for i in range(2)]
    asset = tmp_path / 'test.png'
    asset.write_bytes(b'Fixture')
    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    # Both entries refer to the same file, as older assets may be shared.
    media = [MediaPost(title=f'Fixture media {i}', media_url='/static/uploads/test.png', media_type='image')
             for i in range(2)]
    db.session.add_all(items + media)
    db.session.flush()
    ids = [record.id for record in items + media]
    db.session.add_all([FaqFeedback(item_id=item.id, voter_key='fixture', helpful=True) for item in items])
    db.session.commit()
    faq, other_faq, post, other_post = ids
    read = browser.get('/api/faq')
    assert read.status_code == (200 if role == 'admin' else expected)
    if role == 'admin':
        assert {faq, other_faq} <= {row['id'] for row in read.json['faqs']}
    assert browser.delete(f'/api/faq/{faq}').status_code == expected
    assert browser.delete(f'/api/media/{post}').status_code == expected
    assert (db.session.get(FaqItem, faq) is None) == (role == 'admin')
    assert (db.session.get(FaqFeedback, (faq, 'fixture')) is None) == (role == 'admin')
    assert (db.session.get(MediaPost, post) is None) == (role == 'admin')
    assert db.session.get(FaqFeedback, (other_faq, 'fixture')) is not None
    assert db.session.get(FaqCategory, category.id) is not None
    assert db.session.get(MediaPost, other_post) is not None
    assert asset.read_bytes() == b'Fixture'
    gallery = browser.get('/api/media')
    assert gallery.status_code == 200
    returned = {entry['id'] for entry in gallery.json['posts']}
    assert other_post in returned and (post in returned) == (role != 'admin')
    if role == 'admin':
        for path, code in [(f'/api/faq/{faq}', 'FAQ_ENTRY_NOT_FOUND'),
                           (f'/api/media/{post}', 'MEDIA_POST_NOT_FOUND')]:
            response = browser.delete(path)
            assert response.status_code == 404 and response.json['code'] == code
