"""Phase 3: printing upload metadata columns.

Additive, nullable columns on ``printing_requests`` for the uploaded
document (stored UUID filename, sanitised original name, content type
and size). Existing rows keep NULLs, meaning "no file attached", which
matches requests created through the original JSON endpoint.

Book covers need no schema change: ``books.cover_url`` already exists
and now also holds local ``/media/covers/<uuid>.<ext>`` paths.

Revision ID: 0003_printing_files
Revises: 0002_auth_tokens
Create Date: 2026-12-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003_printing_files'
down_revision: Union[str, None] = '0002_auth_tokens'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table('printing_requests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('file_stored_name', sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column('file_name', sa.String(length=300), nullable=True))
        batch_op.add_column(sa.Column('file_content_type', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('file_size', sa.BigInteger(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table('printing_requests', schema=None) as batch_op:
        batch_op.drop_column('file_size')
        batch_op.drop_column('file_content_type')
        batch_op.drop_column('file_name')
        batch_op.drop_column('file_stored_name')
