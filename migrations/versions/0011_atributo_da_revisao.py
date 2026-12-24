"""o que foi revisado na parte, além do documento

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-24 12:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '0011'
down_revision = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('revisoes', sa.Column('atributo', sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column('revisoes', 'atributo')
