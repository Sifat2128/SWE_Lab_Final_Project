"""sync_remaining_models_and_constraints

Revision ID: 855a6d7b9940
Revises: cc53c52f7a4a
Create Date: 2026-12-03 08:42:53.899165

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '855a6d7b9940'
down_revision: Union[str, Sequence[str], None] = 'cc53c52f7a4a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute('ALTER TABLE "user" DROP CONSTRAINT IF EXISTS user_password_key')
    op.add_column(
        'user',
        sa.Column(
            'is_verified',
            sa.Boolean(),
            server_default=sa.text('false'),
            nullable=False,
        ),
    )
    op.create_unique_constraint('uq_user_id_name', 'user', ['id', 'name'])

    op.add_column('staff', sa.Column('name', sa.String(), nullable=True))
    op.execute('UPDATE staff s SET name = u.name FROM "user" u WHERE u.id = s.user_id')
    op.alter_column('staff', 'name', nullable=False)
    op.execute('ALTER TABLE staff DROP CONSTRAINT IF EXISTS staff_user_id_fkey')
    op.create_foreign_key(
        'staff_user_id_name_fkey',
        'staff',
        'user',
        ['user_id', 'name'],
        ['id', 'name'],
        onupdate='CASCADE',
        ondelete='CASCADE',
    )

    op.create_table(
        'admin',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column(
            'created_at',
            sa.TIMESTAMP(),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['user_id', 'name'],
            ['user.id', 'user.name'],
            name='admin_user_id_name_fkey',
            onupdate='CASCADE',
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('id'),
    )

    op.create_table(
        'comments',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('content', sa.String(), nullable=False),
        sa.Column(
            'created_at',
            sa.TIMESTAMP(),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['issue_id'], ['issue.id'], name='comments_issue_id_fkey'),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], name='comments_user_id_fkey'),
        sa.PrimaryKeyConstraint('id'),
    )

    op.create_table(
        'votes',
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column(
            'created_at',
            sa.TIMESTAMP(),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['issue_id'], ['issue.id'], name='votes_issue_id_fkey'),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], name='votes_user_id_fkey'),
        sa.PrimaryKeyConstraint('user_id', 'issue_id'),
    )

    op.create_table(
        'audit_log',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('issue_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column(
            'time',
            sa.TIMESTAMP(),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['issue_id'], ['issue.id'], name='audit_log_issue_id_fkey'),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], name='audit_log_user_id_fkey'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('audit_log')
    op.drop_table('votes')
    op.drop_table('comments')
    op.drop_table('admin')

    op.execute('ALTER TABLE staff DROP CONSTRAINT IF EXISTS staff_user_id_name_fkey')
    op.create_foreign_key(
        'staff_user_id_fkey',
        'staff',
        'user',
        ['user_id'],
        ['id'],
    )
    op.drop_column('staff', 'name')

    op.drop_constraint('uq_user_id_name', 'user', type_='unique')
    op.drop_column('user', 'is_verified')

    existing_uqs = {
        uq['name'] for uq in sa.inspect(op.get_bind()).get_unique_constraints('user')
    }
    if 'user_password_key' not in existing_uqs:
        op.create_unique_constraint('user_password_key', 'user', ['password'])
