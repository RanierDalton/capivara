"""sancoes

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-20 21:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'sancoes',
        sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
        sa.Column('parte_id', sa.Uuid(), nullable=False),
        sa.Column('cnpj', sa.String(), nullable=True),
        sa.Column('data_consulta', sa.DateTime(timezone=True), nullable=False),
        sa.Column('registros', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('falha', sa.String(), nullable=True),
        sa.Column('criado_em', sa.DateTime(timezone=True),
                  server_default=sa.text('clock_timestamp()'), nullable=False),
        sa.ForeignKeyConstraint(['parte_id'], ['partes.id'], name='fk_sancoes_parte_id_partes'),
        sa.PrimaryKeyConstraint('id', name='pk_sancoes'),
    )
    op.create_index('ix_sancoes_parte_id', 'sancoes', ['parte_id'])


def downgrade() -> None:
    op.drop_table('sancoes')
