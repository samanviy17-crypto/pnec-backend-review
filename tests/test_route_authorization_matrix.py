"""Local endpoint guard checks. Fixtures never contact deployment providers."""
import ast
import inspect
import json
import os
import re
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select

from app import db
from app.models.user import VALID_ROLES, User
from app.utils.auth_decorators import ROLE_HIERARCHY

ADMIN_ONLY = {'admin.admin_accounts_page', 'admin.admin_operations_page',
              'volunteer.list_interests', 'volunteer.update_interest', 'push.send_push'}
USER_ONLY = {'auth.me', 'auth.update_profile', 'push.subscribe'}
CONDITIONAL_ADMIN = {'blog.list_posts': '?all=1', 'cms_theme.get_theme': '?state=draft',
                     'cms_theme.get_theme_css': '?state=draft', 'cms_v2.get_page': '?state=draft'}


@lru_cache
def parsed_source(path):
    return tuple(node for node in ast.walk(ast.parse(Path(path).read_text()))
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))


def policy(rule, app):
    if rule.endpoint in CONDITIONAL_ADMIN:
        return ('admin',)
    if rule.endpoint in ADMIN_ONLY or rule.endpoint.startswith('admin_publish.'):
        return ('admin',)
    if rule.endpoint == 'auth.mark_me_inactive':
        return tuple(role for role in VALID_ROLES if role != 'admin')
    if rule.endpoint in USER_ONLY:
        return VALID_ROLES
    handler = inspect.unwrap(app.view_functions[rule.endpoint])
    nodes = parsed_source(inspect.getsourcefile(handler))
    definitions = [node for node in nodes if node.name == handler.__name__]
    if not definitions:
        return ()
    fn = min(definitions, key=lambda node: abs(node.lineno - handler.__code__.co_firstlineno))
    for decorator in getattr(fn, 'decorator_list', ()):
        if isinstance(decorator, ast.Name) and decorator.id in {'requires_auth', 'login_required'}:
            return VALID_ROLES
        if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Name):
            if decorator.func.id == 'requires_role':
                return tuple(ast.literal_eval(v) for v in decorator.args)
            if decorator.func.id == 'requires_min_role':
                return ROLE_HIERARCHY[ROLE_HIERARCHY.index(ast.literal_eval(decorator.args[0])):]
    return ()


def target(rule):
    values = {'int': '987654', 'uuid': '00000000-0000-4000-8000-000000000059'}
    return re.sub(r'<(?:(\w+):)?\w+>', lambda m: values.get(m[1], 'phase-9-fixture'), rule.rule)


def persisted_state():
    return {table.name: {repr(tuple(row)) for row in db.session.execute(select(table))}
            for table in db.metadata.sorted_tables if table.name != 'security_events'}


def test_registered_endpoint_denials_and_state(app, monkeypatch):
    def provider_disabled(*args, **kwargs):
        raise AssertionError('External calls are forbidden in the local role audit')

    monkeypatch.setattr('requests.sessions.Session.request', provider_disabled)
    identities = {'guest': None}
    for role in VALID_ROLES:
        user = User(email=f'phase9-{role}@example.test', role=role, display_name=role, password_hash='fixture')
        db.session.add(user)
        db.session.flush()
        identities[role] = user.get_id()
    db.session.commit()
    rows = []
    for rule in sorted(app.url_map.iter_rules(), key=lambda rule: (rule.rule, rule.endpoint)):
        for method in sorted(rule.methods - {'HEAD', 'OPTIONS'}):
            granted = policy(rule, app)
            row = {'route': rule.rule, 'endpoint': rule.endpoint, 'method': method, 'roles': {}}
            for role, user_id in identities.items():
                if not granted:
                    row['roles'][role] = 'public or outside role-gate coverage'
                    continue
                if role in granted:
                    row['roles'][role] = 'allowed by policy; operation success requires a resource fixture'
                    continue
                client = app.test_client()
                if user_id:
                    with client.session_transaction() as session:
                        session['_user_id'] = user_id
                        session['_fresh'] = True
                before = persisted_state()
                response = client.open(target(rule) + CONDITIONAL_ADMIN.get(rule.endpoint, ''),
                                       method=method, json={})
                label = (rule.rule, method, role, response.status_code)
                if rule.endpoint in {'admin.admin_accounts_page', 'admin.admin_operations_page'}:
                    assert response.status_code == 302 and '/login' in response.headers['Location'], label
                else:
                    assert response.status_code in (401, 403), label
                assert persisted_state() == before, label
                row['roles'][role] = response.status_code
            rows.append(row)
    assert any(row['endpoint'] == 'events.create_event' and row['roles']['resident'] == 403 for row in rows)
    report = os.environ.get('PNEC_AUTH_MATRIX_REPORT')
    if report:
        Path(report).write_text(json.dumps(rows, indent=2) + '\n')
