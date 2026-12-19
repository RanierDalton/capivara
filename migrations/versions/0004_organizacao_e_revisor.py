"""organizacao e revisor padrao

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-18 23:30:00
"""

from uuid import UUID

import sqlalchemy as sa
from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

# Copiados de capivara.db.semente: uma migração não pode mudar quando o código mudar.
ORGANIZACAO = UUID('00000000-0000-4000-8000-000000000001')
REVISOR = UUID('00000000-0000-4000-8000-000000000002')

organizacoes = sa.table('organizacoes', sa.column('id', sa.Uuid), sa.column('nome', sa.String))
usuarios = sa.table(
    'usuarios', sa.column('id', sa.Uuid), sa.column('organizacao_id', sa.Uuid),
    sa.column('nome', sa.String), sa.column('email', sa.String), sa.column('papel', sa.String),
)


def upgrade() -> None:
    op.bulk_insert(organizacoes, [{'id': ORGANIZACAO, 'nome': 'Organização padrão'}])
    op.bulk_insert(usuarios, [{
        'id': REVISOR, 'organizacao_id': ORGANIZACAO, 'nome': 'Revisor padrão',
        'email': 'revisor@capivara.invalid', 'papel': 'revisor',
    }])


def downgrade() -> None:
    op.execute(usuarios.delete().where(usuarios.c.id == REVISOR))
    op.execute(organizacoes.delete().where(organizacoes.c.id == ORGANIZACAO))
