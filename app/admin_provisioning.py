"""Explicit operator-only access changes for the SQLite production release."""
import json
import re
import warnings
from contextlib import contextmanager
from getpass import GetPassWarning

import click
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.security import generate_password_hash

from app import db
from app.models.security_event import SecurityEvent, SEVERITY_ALERT
from app.models.user import User

PROVISIONED = 'admin_provisioned'
ROLLED_BACK = 'admin_provision_rolled_back'


@contextmanager
def guarded_write(revision):
    try:
        if db.engine.dialect.name != 'sqlite':
            raise click.ClickException('This maintenance command requires SQLite.')
        db.session.execute(text('PRAGMA busy_timeout=5000'))
        db.session.execute(text('PRAGMA foreign_keys=ON'))
        db.session.execute(text('BEGIN IMMEDIATE'))
        revisions = db.session.execute(text('SELECT version_num FROM alembic_version')).scalars().all()
        if revisions != [revision]:
            raise click.ClickException('Unexpected database revision.')
        if db.session.execute(text(
            "SELECT 1 FROM sqlite_schema WHERE type='trigger' "
            "AND lower(tbl_name) IN ('users', 'security_events') LIMIT 1"
        )).first():
            raise click.ClickException('Unexpected account or audit triggers.')
        yield
        db.session.commit()
    except SQLAlchemyError:
        raise click.ClickException('Database operation failed. Verify account and audit state before retrying.') from None
    finally:
        db.session.rollback()


def account_reference(user_id):
    return json.dumps({'target_user_id': user_id})


def audit_entry(kind, change_ref, user_id=None):
    query = select(SecurityEvent.id).filter_by(kind=kind, detail=change_ref)
    if user_id is not None:
        query = query.filter_by(extra_json=account_reference(user_id))
    return db.session.scalar(query.limit(1))


def record(kind, change_ref, user_id):
    # The operator's identity belongs in the referenced private change record.
    db.session.add(SecurityEvent(
        kind=kind, detail=change_ref, extra_json=account_reference(user_id),
        severity=SEVERITY_ALERT,
    ))


def change_reference(ctx, param, value):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', value):
        raise click.BadParameter('Use a private change reference of 1–64 letters, digits, dots, dashes or underscores.')
    return value


def register_admin_commands(app, revision):
    @app.cli.command('provision-admin')
    @click.option('--email', required=True)
    @click.option('--display-name', required=True)
    @click.option('--change-ref', required=True, callback=change_reference)
    def provision_admin(email, display_name, change_ref):
        """Create one additional administrator and record the approved change."""
        email = email.strip().lower()
        display_name = display_name.strip()
        if len(email) > 254 or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]{2,}', email):
            raise click.ClickException('Invalid email address.')
        if not 1 <= len(display_name) <= 100:
            raise click.ClickException('Display name must contain 1–100 characters.')

        click.confirm('Create an administrator on the configured database?', abort=True)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', GetPassWarning)
                password = click.prompt('New administrator password', hide_input=True, confirmation_prompt=True)
        except GetPassWarning:
            raise click.ClickException('A private interactive terminal is required.') from None
        if (not 16 <= len(password) <= 128 or len(set(password.lower())) < 10
                or 'password' in password.lower()
                or not all(re.search(group, password) for group in (r'[A-Z]', r'[a-z]', r'[0-9]', r'[^A-Za-z0-9\s]'))):
            raise click.ClickException('Use a generated 16–128 character password with mixed case, numbers and symbols.')
        password_hash = generate_password_hash(password, method='pbkdf2:sha256')

        with guarded_write(revision):
            if db.session.scalar(select(User.id).where(func.lower(User.email) == email)):
                raise click.ClickException('An account with that email already exists.')
            if audit_entry(PROVISIONED, change_ref):
                raise click.ClickException('This provisioning reference has already been used.')
            user = User(email=email, password_hash=password_hash, display_name=display_name,
                        role='admin', is_active=True)
            db.session.add(user)
            db.session.flush()
            user_id = user.id
            record(PROVISIONED, change_ref, user_id)
        click.echo(f'Administrator created. Account ID: {user_id}.')

    @app.cli.command('rollback-admin-provision')
    @click.option('--user-id', required=True, type=click.IntRange(min=1))
    @click.option('--change-ref', required=True, callback=change_reference)
    def rollback_admin_provision(user_id, change_ref):
        """Demote only the account created by the matching provisioning record."""
        click.confirm('Remove administrator privileges for this provisioned account?', abort=True)
        with guarded_write(revision):
            if not audit_entry(PROVISIONED, change_ref, user_id):
                raise click.ClickException('No matching administrator provisioning record.')
            if audit_entry(ROLLED_BACK, change_ref, user_id):
                raise click.ClickException('This provisioning was already rolled back.')
            user = db.session.get(User, user_id)
            if not user or user.role != 'admin' or not user.is_active:
                raise click.ClickException('Account is no longer in its expected active administrator state.')
            other_admin = db.session.scalar(select(User.id).where(
                User.id != user_id, User.role == 'admin', User.is_active.is_(True)
            ).limit(1))
            if not other_admin:
                raise click.ClickException('Rollback would leave no active administrator.')
            user.role = 'resident'
            record(ROLLED_BACK, change_ref, user_id)
        click.echo(f'Administrator privileges removed. Account ID: {user_id}.')
