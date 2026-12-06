import pytest
from flask_migrate import upgrade
from sqlalchemy import text

from app import create_app, db
from app.config import Config
from app.release import REVISION


@pytest.mark.parametrize('start', ['0002_events_calendar', '0003_events_calendar'])
def test_existing_lineage_converges_without_losing_rows(monkeypatch, tmp_path, start):
    monkeypatch.setattr(Config, 'SQLALCHEMY_DATABASE_URI', f'sqlite:///{tmp_path / "lineage.db"}')
    app = create_app(initialize_database=False)
    with app.app_context():
        upgrade(revision=start)
        db.session.execute(text("""
            INSERT INTO events (id,title,date,created_at,updated_at,category,status)
            VALUES (42,'Fixture','2026-06-01','2026-01-01','2026-02-01','community','scheduled')
        """))
        if start == '0003_events_calendar':
            db.session.execute(text("""
                INSERT INTO announcements (id,message,level,is_active,created_at,updated_at)
                VALUES (7,'Fixture notice','info',1,'2026-01-01','2026-02-01')
            """))
        db.session.commit()
        upgrade()
        upgrade()
        assert db.session.execute(text('SELECT id,title,updated_at FROM events')).one() == (42, 'Fixture', '2026-02-01')
        assert db.session.execute(text('PRAGMA foreign_key_check')).all() == []
        assert app.test_client().get('/api/ready').json['schema_revision'] == REVISION
        expected = [{'id': 7}] if start == '0003_events_calendar' else []
        assert db.session.execute(text('SELECT id FROM announcements')).mappings().all() == expected
