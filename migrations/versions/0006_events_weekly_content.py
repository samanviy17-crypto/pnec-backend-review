"""Add event promotion and weekly publishing fields without replacing rows."""
from alembic import op
import sqlalchemy as sa

revision = '0006_events_weekly_content'
down_revision = '0005_saved_themes'
branch_labels = None
depends_on = None


def upgrade():
    for table, columns in (
        ('events', [sa.Column('featured', sa.Boolean(), nullable=False, server_default=sa.false())]),
        ('weekly_tips', [
            # Existing rows have no verified publication decision.
            sa.Column('published', sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column('translations', sa.JSON(), nullable=True),
            sa.Column('source_url', sa.String(500), nullable=True),
        ]),
    ):
        existing = {column['name'] for column in sa.inspect(op.get_bind()).get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)


def downgrade():
    raise RuntimeError('Keep the additive columns to preserve promotion and publishing data.')
