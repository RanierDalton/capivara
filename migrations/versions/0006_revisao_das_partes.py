"""revisao das partes

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-19 00:30:00
"""

import sqlalchemy as sa
from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE objeto_revisado ADD VALUE 'parte'")
    op.add_column('partes', sa.Column(
        'revisado_por_humano', sa.Boolean(), server_default=sa.text('false'), nullable=False))
    op.add_column('partes', sa.Column('revisor_id', sa.Uuid(), nullable=True))
    op.add_column('partes', sa.Column('revisado_em', sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key('fk_partes_revisor_id_usuarios', 'partes', 'usuarios', ['revisor_id'], ['id'])
    op.create_index('ix_partes_revisor_id', 'partes', ['revisor_id'])
    op.add_column('validacoes_cadastrais', sa.Column(
        'criado_em', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'),
        nullable=False))


def downgrade() -> None:
    op.drop_column('validacoes_cadastrais', 'criado_em')
    op.drop_index('ix_partes_revisor_id', table_name='partes')
    op.drop_constraint('fk_partes_revisor_id_usuarios', 'partes', type_='foreignkey')
    op.drop_column('partes', 'revisado_em')
    op.drop_column('partes', 'revisor_id')
    op.drop_column('partes', 'revisado_por_humano')
    # O Postgres não remove valor de enum, então o tipo é recriado. Falha de propósito se já
    # houver revisão de parte: descer apagaria auditoria.
    op.execute("ALTER TYPE objeto_revisado RENAME TO objeto_revisado_antigo")
    op.execute("CREATE TYPE objeto_revisado AS ENUM ('campo', 'clausula')")
    op.execute("ALTER TABLE revisoes ALTER COLUMN objeto_tipo TYPE objeto_revisado "
               "USING objeto_tipo::text::objeto_revisado")
    op.execute("DROP TYPE objeto_revisado_antigo")
