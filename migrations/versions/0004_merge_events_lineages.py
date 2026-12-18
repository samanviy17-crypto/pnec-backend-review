"""Converge the review and production Events revisions without rebuilding tables."""

revision = '0004_merge_events_lineages'
down_revision = ('0002_events_calendar', '0003_events_calendar')
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    raise RuntimeError('Keep both historical lineages applied.')
