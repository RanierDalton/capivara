"""páginas lidas por OCR

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-23 12:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('contratos', sa.Column('paginas_ocr', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('contratos', 'paginas_ocr')
