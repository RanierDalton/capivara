"""marca do arquivo

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-20 23:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Contratos antigos ficam sem marca: o PDF está cifrado, e reconhecê-los exigiria abrir cada um.
    op.add_column('contratos', sa.Column('marca_arquivo', sa.String(), nullable=True))
    op.create_index(
        'uq_contratos_marca_arquivo', 'contratos', ['organizacao_id', 'marca_arquivo'], unique=True,
        postgresql_where=sa.text("marca_arquivo IS NOT NULL AND status <> 'erro'"))


def downgrade() -> None:
    op.drop_index('uq_contratos_marca_arquivo', table_name='contratos')
    op.drop_column('contratos', 'marca_arquivo')
