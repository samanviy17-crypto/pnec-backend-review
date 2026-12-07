"""Add account-owned theme palettes."""

from alembic import op
import sqlalchemy as sa

revision = '0005_saved_themes'
down_revision = '0004_merge_events_lineages'
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table('saved_themes'):
        columns = {column['name']: column for column in inspector.get_columns('saved_themes')}
        expected = {'user_id': sa.Integer(), 'id': sa.String(36), 'name': sa.String(60), 'colors': sa.JSON()}
        if columns.keys() != expected.keys() or any(
            column['nullable'] or not isinstance(column['type'], type(expected[name]))
            or getattr(column['type'], 'length', None) != getattr(expected[name], 'length', None)
            for name, column in columns.items()
        ):
            raise RuntimeError('Existing saved theme columns differ from the expected schema.')
        primary_key = inspector.get_pk_constraint('saved_themes')['constrained_columns']
        keys = inspector.get_foreign_keys('saved_themes')
        if primary_key != ['user_id', 'id'] or len(keys) != 1 or not (
            keys[0]['constrained_columns'] == ['user_id'] and keys[0]['referred_table'] == 'users'
            and keys[0]['referred_columns'] == ['id'] and keys[0].get('options', {}).get('ondelete') == 'CASCADE'
        ):
            raise RuntimeError('Existing saved theme ownership constraints differ from the expected schema.')
        return

    op.create_table(
        'saved_themes',
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('name', sa.String(60), nullable=False),
        sa.Column('colors', sa.JSON(), nullable=False),
    )


def downgrade():
    raise RuntimeError('Downgrading would discard saved resident themes.')
