"""ordem das partes no contrato

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-18 23:40:00
"""

import sqlalchemy as sa
from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # NOT NULL sem valor padrão: nenhuma versão anterior gravou partes.
    op.add_column('partes', sa.Column('ordem', sa.Integer(), nullable=False))


def downgrade() -> None:
    op.drop_column('partes', 'ordem')
