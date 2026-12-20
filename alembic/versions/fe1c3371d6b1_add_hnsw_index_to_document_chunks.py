"""add hnsw index to document chunks

Revision ID: fe1c3371d6b1
Revises: 8b848817c8ca
Create Date: 2026-12-20 07:39:16.169049

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fe1c3371d6b1'
down_revision: Union[str, Sequence[str], None] = '8b848817c8ca'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # HNSW links every vector to a few close neighbours, in several layers. A
    # search follows those links towards the question instead of reading every row.
    op.create_index(
        'ix_document_chunks_embedding_hnsw',
        'document_chunks',
        ['embedding'],
        unique=False,
        postgresql_using='hnsw',
        postgresql_with={
            # m: how many neighbours each vector is linked to. More links find the
            # closest chunks more reliably, but the index gets bigger. 16 is
            # pgvector's default.
            'm': 16,
            # ef_construction: how many candidates are compared when a vector is
            # added, to choose its links. More gives better links, but building
            # the index and every upload get slower. 64 is pgvector's default.
            'ef_construction': 64,
        },
        # The index must measure the same distance as the search: cosine (<=>).
        postgresql_ops={'embedding': 'vector_cosine_ops'},
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_document_chunks_embedding_hnsw', table_name='document_chunks')
