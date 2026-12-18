"""Rehearse Issue #59 using new synthetic SQLite files only."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from uuid import UUID

from flask_migrate import upgrade
from sqlalchemy import text

# Never inherit a URL, provider secret, or configuration from a running site.
for name in ('DATABASE_URL', 'DB_ENDPOINT', 'DB_USERNAME', 'DB_PASSWORD', 'ADMIN_PASSWORD', 'REDIS_URL'):
    os.environ.pop(name, None)
os.environ.update(FLASK_ENV='development', MAIL_DELIVERY='disabled', PNEC_REVIEW_EPHEMERAL='true')

from app import create_app, db
from app.config import Config
from app.release import REVISION

MIGRATIONS = str(Path(__file__).resolve().parents[1] / 'migrations')


def app_for(path):
    Config.SQLALCHEMY_DATABASE_URI = 'sqlite:///' + str(path)
    Config.UPLOAD_FOLDER = str(path.parent / 'uploads')
    Config.SECURITY_STATE_PATH = str(path.parent / 'security-state.json')
    return create_app(initialize_database=False)


def migrate(path, revision='head', seed=False):
    app = app_for(path)
    with app.app_context():
        assert db.engine.url.drivername == 'sqlite' and db.engine.url.database == str(path)
        upgrade(revision=revision, directory=MIGRATIONS)
        if seed:
            statements = [
                "INSERT INTO users (id,email,password_hash,display_name,role,is_active,created_at) VALUES (41,'fixture@example.test','fixture','Fixture','resident',1,'2026-01-01')",
                "INSERT INTO events (id,title,date,created_at,updated_at,created_by) VALUES (42,'Fixture event','2026-12-20','2026-01-01','2026-01-02',41)",
                "INSERT INTO media_posts (id,title,media_url,media_type,event_id,created_at) VALUES (43,'Fixture photo','/fixture','image',42,'2026-01-01')",
                "INSERT INTO users (id,email,password_hash,display_name,role,is_active,created_at) VALUES (46,'staff-fixture@example.test','fixture','Staff fixture','staff',1,'2026-01-01')",
                "INSERT INTO household_preparedness (user_id,items,household_size,meeting_point,evacuation_plan,quiz_answers,updated_at) VALUES (41,'{\"water\": true}',2,'Fixture park','','{}','2026-01-02')",
                "INSERT INTO weekly_tips (id,title,body,threat,week_start) VALUES (44,'Fixture tip','Review your household plan.','general','2026-12-07')",
            ]
            if revision == '0003_events_calendar':
                statements.append("INSERT INTO announcements (id,message,level,is_active,created_by,created_at,updated_at) VALUES (45,'Fixture notice','info',1,41,'2026-01-01','2026-01-02')")
            for statement in statements:
                db.session.execute(text(statement))
            db.session.commit()
        db.session.remove()
        db.engine.dispose()
    return app


def snapshot(path, basis=None):
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as connection:
        assert connection.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
        assert connection.execute('PRAGMA foreign_key_check').fetchall() == []
        revision = connection.execute('SELECT version_num FROM alembic_version').fetchone()[0]
        records = {}
        tables = connection.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
        for table, in tables:
            if table == 'alembic_version' or basis is not None and table not in basis:
                continue
            columns = basis[table]['columns'] if basis is not None else [
                row[1] for row in connection.execute(f'PRAGMA table_info("{table}")')
            ]
            projection = ','.join(f'"{name}"' for name in columns)
            rows = connection.execute(f'SELECT {projection} FROM "{table}"').fetchall()
            records[table] = {'columns': columns, 'rows': sorted(rows, key=repr)}
        if basis is not None:
            assert records == basis, 'An existing table, row, or relationship changed.'
        return revision, records


def backup(source, target):
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as reader, closing(sqlite3.connect(target)) as writer:
        reader.backup(writer)


def verify_legacy_app(path, legacy, revision):
    code = """
import sys
from app import create_app
from app.config import Config
Config.SQLALCHEMY_DATABASE_URI = 'sqlite:///' + sys.argv[1]
Config.UPLOAD_FOLDER = sys.argv[1] + '-uploads'
client = create_app(initialize_database=False).test_client()
assert client.get('/api/ready').json['schema_revision'] == sys.argv[2]
assert client.get('/api/events/42').json['event']['title'] == 'Fixture event'
if sys.argv[2] == '0003_events_calendar':
    assert client.get('/api/announcements').json['announcements'][0]['message'] == 'Fixture notice'
"""
    subprocess.run([sys.executable, '-c', code, str(path), revision], cwd=legacy, check=True)


def verify_candidate_backup(app, current, snapshot_path):
    from app.models.user import User

    def client_for(application, user_id):
        with application.app_context():
            user = db.session.get(User, user_id)
            identity = user.get_id()
        client = application.test_client()
        with client.session_transaction() as session:
            session['_user_id'] = identity
        return client

    theme_id = str(UUID(int=41))
    resident = client_for(app, 41)
    staff = client_for(app, 46)
    assert resident.get('/api/preparedness').json['items'] == {'water': True}
    assert resident.get('/api/cpt/stats').status_code == 403
    assert staff.get('/api/cpt/stats').status_code == 200
    theme = {'name': 'Synthetic restored palette', 'colors': {
        'primaryColor': '#175d39', 'secondaryColor': '#ecf8ef', 'bgColor': '#ffffff',
        'textColor': '#15231b', 'accentColor': '#15472f',
    }}
    assert resident.put(f'/api/preferences/themes/{theme_id}', json=theme).status_code == 403
    token = resident.get('/api/auth/csrf').json['csrf_token']
    headers = {'X-CSRF-Token': token}
    assert resident.put(f'/api/preferences/themes/{theme_id}', json=theme, headers=headers).status_code == 200
    assert resident.patch('/api/preparedness', json={'items': {'water': False}}, headers=headers).status_code == 200
    head, originals = snapshot(current)
    backup(current, snapshot_path)
    assert snapshot(snapshot_path, originals)[0] == head
    restored = app_for(snapshot_path)
    assert restored.test_client().get('/api/ready').status_code == 200
    restored_resident = client_for(restored, 41)
    assert restored_resident.get('/api/preparedness').json['items'] == {'water': False}
    assert restored_resident.get('/api/preferences/themes').json['themes'][0]['id'] == theme_id
    assert client_for(restored, 46).get('/api/preferences/themes').json['themes'] == []
    assert client_for(restored, 46).get('/api/cpt/stats').json['saved_themes'] == 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True)
    parser.add_argument('--legacy-backend', type=Path, required=True)
    parser.add_argument('--review-backend', type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix='sqlite-rehearsal-', dir=args.output_dir.resolve()))
    result = {'sqlite_version': sqlite3.sqlite_version, 'target': REVISION, 'scenarios': []}
    fresh = scratch / 'fresh.db'
    app = migrate(fresh)
    assert app.test_client().get('/api/ready').status_code == 200
    assert app.test_client().get('/api/events').json['events'] == []
    result['scenarios'].append({'start': 'empty', 'target': snapshot(fresh)[0], 'verified': 'ready and empty calendar'})
    for revision in ('0003_events_calendar', '0002_events_calendar'):
        origin, candidate, restored = (scratch / f'{revision}-{kind}.db' for kind in ('backup', 'candidate', 'restored'))
        migrate(origin, revision, seed=True)
        prior, originals = snapshot(origin)
        backup(origin, candidate)
        app = migrate(candidate)
        migrate(candidate)
        target, _ = snapshot(candidate, originals)
        assert app.test_client().get('/api/ready').json['schema_revision'] == REVISION
        assert app.test_client().get('/api/events/42').json['event']['featured'] is False
        with closing(sqlite3.connect(candidate)) as connection:
            assert connection.execute('SELECT published FROM weekly_tips WHERE id=44').fetchone() == (0,)
        verify_candidate_backup(app, candidate, scratch / f'{revision}-candidate-restore.db')
        backup(origin, restored)
        assert snapshot(restored, originals)[0] == prior
        assert app_for(restored).test_client().get('/api/ready').status_code == 503
        previous = args.legacy_backend if prior == '0003_events_calendar' else args.review_backend
        verify_legacy_app(restored, previous.resolve(), prior)
        result['scenarios'].append({
            'start': prior, 'target': target, 'compared_tables': len(originals),
            'original_rows_preserved': sum(len(table['rows']) for table in originals.values()),
            'rollback': 'restored pre-upgrade backup and verified schema, rows, and foreign keys',
            'previous_application_verified': True,
            'candidate_snapshot_verified': 'restored resident checklist, owned theme, staff metrics and scope',
        })
    print(json.dumps(result, indent=2))
    (args.output_dir / 'sqlite-rehearsal.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    main()
