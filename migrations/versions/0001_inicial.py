"""inicial

Revision ID: 0001
Revises:
Create Date: 2026-12-18 17:34:15.006365
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('organizacoes',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('nome', sa.String(), nullable=False),
    sa.Column('cnpj', sa.String(), nullable=True),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_organizacoes'))
    )
    op.create_table('contratos',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('organizacao_id', sa.Uuid(), nullable=False),
    sa.Column('tipo', sa.String(), nullable=False),
    sa.Column('arquivo_url', sa.String(), nullable=True),
    sa.Column('data_upload', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('status', sa.Enum('recebido', 'processando', 'aguardando_revisao', 'concluido', 'erro', 'expurgado', name='status_contrato'), server_default='recebido', nullable=False),
    sa.Column('erro_motivo', sa.String(), nullable=True),
    sa.Column('retencao_ate', sa.Date(), nullable=True),
    sa.Column('dek_embrulhada', sa.LargeBinary(), nullable=True),
    sa.Column('texto_gabarito', sa.LargeBinary(), nullable=True),
    sa.Column('payload_llm', sa.LargeBinary(), nullable=True),
    sa.ForeignKeyConstraint(['organizacao_id'], ['organizacoes.id'], name=op.f('fk_contratos_organizacao_id_organizacoes')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contratos'))
    )
    op.create_index(op.f('ix_contratos_organizacao_id'), 'contratos', ['organizacao_id'], unique=False)
    op.create_table('usuarios',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('organizacao_id', sa.Uuid(), nullable=False),
    sa.Column('nome', sa.String(), nullable=False),
    sa.Column('email', sa.String(), nullable=False),
    sa.Column('papel', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['organizacao_id'], ['organizacoes.id'], name=op.f('fk_usuarios_organizacao_id_organizacoes')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_usuarios')),
    sa.UniqueConstraint('email', name=op.f('uq_usuarios_email'))
    )
    op.create_index(op.f('ix_usuarios_organizacao_id'), 'usuarios', ['organizacao_id'], unique=False)
    op.create_table('alertas',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('contrato_id', sa.Uuid(), nullable=False),
    sa.Column('tipo', sa.Enum('vigencia_fim', 'janela_denuncia', name='tipo_alerta'), nullable=False),
    sa.Column('data_alvo', sa.Date(), nullable=False),
    sa.Column('status', sa.Enum('provisorio', 'ativo', name='status_alerta'), nullable=False),
    sa.Column('canal', sa.String(), server_default='nenhum', nullable=False),
    sa.ForeignKeyConstraint(['contrato_id'], ['contratos.id'], name=op.f('fk_alertas_contrato_id_contratos')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_alertas'))
    )
    op.create_index(op.f('ix_alertas_contrato_id'), 'alertas', ['contrato_id'], unique=False)
    op.create_table('analises_clausulas',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('contrato_id', sa.Uuid(), nullable=False),
    sa.Column('clausula_tipo', sa.String(), nullable=False),
    sa.Column('presente', sa.Enum('presente', 'ausente', 'ambigua', name='presenca_clausula'), nullable=False),
    sa.Column('presente_corrigido', sa.Enum('presente', 'ausente', 'ambigua', name='presenca_clausula'), nullable=True),
    sa.Column('risco_detectado', sa.LargeBinary(), nullable=True),
    sa.Column('trecho_fonte', sa.LargeBinary(), nullable=True),
    sa.Column('pagina', sa.Integer(), nullable=True),
    sa.Column('ancoragem', sa.Enum('ancorado', 'nao_ancorado', name='ancoragem'), nullable=True),
    sa.Column('revisado_por_humano', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('revisor_id', sa.Uuid(), nullable=True),
    sa.Column('revisado_em', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['contrato_id'], ['contratos.id'], name=op.f('fk_analises_clausulas_contrato_id_contratos')),
    sa.ForeignKeyConstraint(['revisor_id'], ['usuarios.id'], name=op.f('fk_analises_clausulas_revisor_id_usuarios')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_analises_clausulas'))
    )
    op.create_index(op.f('ix_analises_clausulas_contrato_id'), 'analises_clausulas', ['contrato_id'], unique=False)
    op.create_index(op.f('ix_analises_clausulas_revisor_id'), 'analises_clausulas', ['revisor_id'], unique=False)
    op.create_table('campos_extraidos',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('contrato_id', sa.Uuid(), nullable=False),
    sa.Column('campo', sa.String(), nullable=False),
    sa.Column('valor_extraido', sa.LargeBinary(), nullable=True),
    sa.Column('valor_corrigido', sa.LargeBinary(), nullable=True),
    sa.Column('trecho_fonte', sa.LargeBinary(), nullable=True),
    sa.Column('pagina', sa.Integer(), nullable=True),
    sa.Column('ancoragem', sa.Enum('ancorado', 'nao_ancorado', name='ancoragem'), nullable=True),
    sa.Column('revisado_por_humano', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('revisor_id', sa.Uuid(), nullable=True),
    sa.Column('revisado_em', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['contrato_id'], ['contratos.id'], name=op.f('fk_campos_extraidos_contrato_id_contratos')),
    sa.ForeignKeyConstraint(['revisor_id'], ['usuarios.id'], name=op.f('fk_campos_extraidos_revisor_id_usuarios')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_campos_extraidos'))
    )
    op.create_index(op.f('ix_campos_extraidos_contrato_id'), 'campos_extraidos', ['contrato_id'], unique=False)
    op.create_index(op.f('ix_campos_extraidos_revisor_id'), 'campos_extraidos', ['revisor_id'], unique=False)
    op.create_table('partes',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('contrato_id', sa.Uuid(), nullable=False),
    sa.Column('tipo_pessoa', sa.Enum('PJ', 'PF', name='tipo_pessoa'), nullable=False),
    sa.Column('nome_razao_social', sa.String(), nullable=True),
    sa.Column('nome_cifrado', sa.LargeBinary(), nullable=True),
    sa.Column('papel_contrato', sa.String(), nullable=True),
    sa.Column('cnpj', sa.String(), nullable=True),
    sa.Column('cpf_mascarado', sa.String(), nullable=True),
    sa.Column('cpf_hash', sa.String(), nullable=True),
    sa.Column('parte_ref', sa.String(), nullable=True),
    sa.Column('trecho_fonte', sa.LargeBinary(), nullable=True),
    sa.Column('pagina', sa.Integer(), nullable=True),
    sa.Column('ancoragem', sa.Enum('ancorado', 'nao_ancorado', name='ancoragem'), nullable=True),
    sa.CheckConstraint("tipo_pessoa = 'PJ' OR nome_razao_social IS NULL", name=op.f('ck_partes_nome_pf_cifrado')),
    sa.ForeignKeyConstraint(['contrato_id'], ['contratos.id'], name=op.f('fk_partes_contrato_id_contratos')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_partes'))
    )
    op.create_index(op.f('ix_partes_contrato_id'), 'partes', ['contrato_id'], unique=False)
    op.create_index(op.f('ix_partes_parte_ref'), 'partes', ['parte_ref'], unique=False)
    op.create_table('revisoes',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('contrato_id', sa.Uuid(), nullable=False),
    sa.Column('usuario_id', sa.Uuid(), nullable=False),
    sa.Column('objeto_tipo', sa.Enum('campo', 'clausula', name='objeto_revisado'), nullable=False),
    sa.Column('objeto_id', sa.Uuid(), nullable=False),
    sa.Column('valor_antes', sa.LargeBinary(), nullable=True),
    sa.Column('valor_depois', sa.LargeBinary(), nullable=True),
    sa.Column('criado_em', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'), nullable=False),
    sa.ForeignKeyConstraint(['contrato_id'], ['contratos.id'], name=op.f('fk_revisoes_contrato_id_contratos')),
    sa.ForeignKeyConstraint(['usuario_id'], ['usuarios.id'], name=op.f('fk_revisoes_usuario_id_usuarios')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_revisoes'))
    )
    op.create_index(op.f('ix_revisoes_contrato_id'), 'revisoes', ['contrato_id'], unique=False)
    op.create_index(op.f('ix_revisoes_usuario_id'), 'revisoes', ['usuario_id'], unique=False)
    op.create_table('scores_risco',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('contrato_id', sa.Uuid(), nullable=False),
    sa.Column('parte_id', sa.Uuid(), nullable=True),
    sa.Column('score_cadastral', sa.Double(), nullable=True),
    sa.Column('score_judicial', sa.Double(), nullable=True),
    sa.Column('score_sancoes', sa.Double(), nullable=True),
    sa.Column('score_contratual', sa.Double(), nullable=False),
    sa.Column('score_composto', sa.Double(), nullable=False),
    sa.Column('faixa', sa.Enum('baixo', 'medio', 'alto', 'critico', name='faixa_risco'), nullable=False),
    sa.Column('breakdown', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('data_calculo', sa.DateTime(timezone=True), server_default=sa.text('clock_timestamp()'), nullable=False),
    sa.Column('valido_ate', sa.DateTime(timezone=True), nullable=True),
    sa.Column('versao_modelo_score', sa.String(), nullable=False),
    sa.Column('hash_config_score', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['contrato_id'], ['contratos.id'], name=op.f('fk_scores_risco_contrato_id_contratos')),
    sa.ForeignKeyConstraint(['parte_id'], ['partes.id'], name=op.f('fk_scores_risco_parte_id_partes')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_scores_risco'))
    )
    op.create_index(op.f('ix_scores_risco_contrato_id'), 'scores_risco', ['contrato_id'], unique=False)
    op.create_index(op.f('ix_scores_risco_parte_id'), 'scores_risco', ['parte_id'], unique=False)
    op.create_table('validacoes_cadastrais',
    sa.Column('id', sa.Uuid(), server_default=sa.text('gen_random_uuid()'), nullable=False),
    sa.Column('parte_id', sa.Uuid(), nullable=False),
    sa.Column('fonte', sa.Enum('brasilapi', 'algoritmo_local', name='fonte_validacao'), nullable=False),
    sa.Column('situacao', sa.Enum('ativa', 'irregular', 'invalida', 'indeterminada', name='situacao_cadastral'), nullable=False),
    sa.Column('data_consulta', sa.DateTime(timezone=True), nullable=False),
    sa.Column('resultado_bruto', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.ForeignKeyConstraint(['parte_id'], ['partes.id'], name=op.f('fk_validacoes_cadastrais_parte_id_partes')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_validacoes_cadastrais'))
    )
    op.create_index(op.f('ix_validacoes_cadastrais_parte_id'), 'validacoes_cadastrais', ['parte_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_validacoes_cadastrais_parte_id'), table_name='validacoes_cadastrais')
    op.drop_table('validacoes_cadastrais')
    op.drop_index(op.f('ix_scores_risco_parte_id'), table_name='scores_risco')
    op.drop_index(op.f('ix_scores_risco_contrato_id'), table_name='scores_risco')
    op.drop_table('scores_risco')
    op.drop_index(op.f('ix_revisoes_usuario_id'), table_name='revisoes')
    op.drop_index(op.f('ix_revisoes_contrato_id'), table_name='revisoes')
    op.drop_table('revisoes')
    op.drop_index(op.f('ix_partes_parte_ref'), table_name='partes')
    op.drop_index(op.f('ix_partes_contrato_id'), table_name='partes')
    op.drop_table('partes')
    op.drop_index(op.f('ix_campos_extraidos_revisor_id'), table_name='campos_extraidos')
    op.drop_index(op.f('ix_campos_extraidos_contrato_id'), table_name='campos_extraidos')
    op.drop_table('campos_extraidos')
    op.drop_index(op.f('ix_analises_clausulas_revisor_id'), table_name='analises_clausulas')
    op.drop_index(op.f('ix_analises_clausulas_contrato_id'), table_name='analises_clausulas')
    op.drop_table('analises_clausulas')
    op.drop_index(op.f('ix_alertas_contrato_id'), table_name='alertas')
    op.drop_table('alertas')
    op.drop_index(op.f('ix_usuarios_organizacao_id'), table_name='usuarios')
    op.drop_table('usuarios')
    op.drop_index(op.f('ix_contratos_organizacao_id'), table_name='contratos')
    op.drop_table('contratos')
    op.drop_table('organizacoes')
    # O autogenerate não remove os tipos enum; sem isto, um novo upgrade falharia.
    for tipo in (
        'status_contrato', 'tipo_pessoa', 'ancoragem', 'presenca_clausula', 'fonte_validacao',
        'situacao_cadastral', 'faixa_risco', 'tipo_alerta', 'status_alerta', 'objeto_revisado',
    ):
        op.execute(f'DROP TYPE {tipo}')
