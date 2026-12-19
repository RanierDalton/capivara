"""data limite e origem do prazo nos alertas

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-18 19:30:00
"""

import sqlalchemy as sa
from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

origem = sa.Enum('contrato', 'padrao', name='origem_prazo_aviso')


def upgrade() -> None:
    origem.create(op.get_bind(), checkfirst=True)
    # NOT NULL sem valor padrão: nenhuma versão anterior gravou alertas.
    op.add_column('alertas', sa.Column('data_limite', sa.Date(), nullable=False))
    op.add_column('alertas', sa.Column('origem_prazo_aviso', origem, nullable=True))


def downgrade() -> None:
    op.drop_column('alertas', 'origem_prazo_aviso')
    op.drop_column('alertas', 'data_limite')
    origem.drop(op.get_bind(), checkfirst=True)
