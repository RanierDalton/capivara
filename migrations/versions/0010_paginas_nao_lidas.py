"""páginas digitalizadas sem OCR

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-24 12:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('contratos', sa.Column('paginas_nao_lidas', postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column('contratos', 'paginas_nao_lidas')
