"""Extend the existing events table without rebuilding it."""

from alembic import op
import sqlalchemy as sa

revision = '0003_events_calendar'
down_revision = '0002_announcements'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    existing = {column['name'] for column in sa.inspect(bind).get_columns('events')}
    for column in (
        sa.Column('end_datetime', sa.DateTime()),
        sa.Column('category', sa.String(32), nullable=False, server_default='community'),
        sa.Column('status', sa.String(16), nullable=False, server_default='scheduled'),
        sa.Column('updated_at', sa.DateTime()),
    ):
        if column.name not in existing:
            op.add_column('events', column)
    op.execute(sa.text('UPDATE events SET updated_at = created_at WHERE updated_at IS NULL'))


def downgrade():
    raise RuntimeError('Reverting the Events schema would discard event metadata. Keep the additive columns.')
