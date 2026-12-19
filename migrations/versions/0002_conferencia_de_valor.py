"""conferencia de valor

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-18 17:47:15.474106
"""

import sqlalchemy as sa
from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None

conferencia = sa.Enum('confere', 'diverge', 'nao_verificavel', name='conferencia_valor')


def upgrade() -> None:
    # checkfirst: o tipo é criado aqui, sem depender de o add_column fazer isso.
    conferencia.create(op.get_bind(), checkfirst=True)
    op.add_column('campos_extraidos', sa.Column('conferencia', conferencia, nullable=True))


def downgrade() -> None:
    op.drop_column('campos_extraidos', 'conferencia')
    conferencia.drop(op.get_bind(), checkfirst=True)
