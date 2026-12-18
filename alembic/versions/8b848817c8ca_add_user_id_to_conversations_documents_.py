"""add user_id to conversations documents notes

Revision ID: 8b848817c8ca
Revises: ac4a45049480
Create Date: 2026-12-18 15:52:56.785310

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8b848817c8ca'
down_revision: Union[str, Sequence[str], None] = 'ac4a45049480'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The tables that get an owner.
TABLES = ["conversations", "documents", "notes"]


def upgrade() -> None:
    """Upgrade schema.

    Written by hand: a NOT NULL column cannot be added to a table that already has
    rows, so the existing rows get an owner first.
    """
    for table in TABLES:
        # 1. Nullable for now, because the existing rows have no owner yet.
        op.add_column(table, sa.Column('user_id', sa.Uuid(), nullable=True))
        # 2. Existing rows belong to the oldest user.
        op.execute(
            f"UPDATE {table} SET user_id = (SELECT id FROM users ORDER BY created_at LIMIT 1)"
        )
        # 3. With no users, step 2 sets nothing, and a row without an owner cannot stay.
        op.execute(f"DELETE FROM {table} WHERE user_id IS NULL")
        # 4. From now on every row needs an owner.
        op.alter_column(table, 'user_id', nullable=False)
        op.create_index(op.f(f'ix_{table}_user_id'), table, ['user_id'], unique=False)
        op.create_foreign_key(
            f'{table}_user_id_fkey', table, 'users', ['user_id'], ['id'], ondelete='CASCADE'
        )


def downgrade() -> None:
    """Downgrade schema. The rows stay, without their owner."""
    for table in TABLES:
        op.drop_index(op.f(f'ix_{table}_user_id'), table_name=table)
        # Dropping the column also drops its foreign key.
        op.drop_column(table, 'user_id')
