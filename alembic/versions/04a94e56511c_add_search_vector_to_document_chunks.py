"""add search vector to document chunks

Revision ID: 04a94e56511c
Revises: fe1c3371d6b1
Create Date: 2026-12-20 07:46:09.285882

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '04a94e56511c'
down_revision: Union[str, Sequence[str], None] = 'fe1c3371d6b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # A stored generated column: PostgreSQL fills it for the existing chunks now,
    # and computes it again whenever a chunk is inserted or its content changes.
    op.add_column(
        'document_chunks',
        sa.Column(
            'search_vector',
            postgresql.TSVECTOR(),
            sa.Computed("to_tsvector('english', content)", persisted=True),
            nullable=False,
        ),
    )
    op.create_index(
        'ix_document_chunks_search_vector',
        'document_chunks',
        ['search_vector'],
        unique=False,
        postgresql_using='gin',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_document_chunks_search_vector', table_name='document_chunks')
    op.drop_column('document_chunks', 'search_vector')
