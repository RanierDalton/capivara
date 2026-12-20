import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy.exc import IntegrityError

from capivara.db.base import Base
from capivara.db.models import Contrato, Organizacao, Parte, ScoreRisco
from tests.conftest import config_alembic

pytestmark = pytest.mark.integracao

TABELAS = {
    "organizacoes", "usuarios", "contratos", "partes", "campos_extraidos",
    "validacoes_cadastrais", "analises_clausulas", "scores_risco", "alertas", "revisoes",
    "sancoes",
}

# Marcadas com cadeado no §10 do spec: só podem existir como bytes cifrados.
COLUNAS_CIFRADAS = {
    "contratos": {"texto_gabarito", "payload_llm", "dek_embrulhada"},
    "partes": {"nome_cifrado", "trecho_fonte"},
    "campos_extraidos": {"valor_extraido", "valor_corrigido", "trecho_fonte"},
    "analises_clausulas": {"risco_detectado", "trecho_fonte"},
    "revisoes": {"valor_antes", "valor_depois"},
}


def colunas(engine, tabela):
    return {c["name"]: c for c in sa.inspect(engine).get_columns(tabela)}


@pytest.fixture
def contrato(sessao):
    org = Organizacao(nome="Org", cnpj="12345678000195")
    sessao.add(org)
    sessao.flush()
    c = Contrato(organizacao_id=org.id, tipo="NDA")
    sessao.add(c)
    sessao.flush()
    return c


def test_migracao_cria_as_onze_tabelas(engine_migrado):
    nomes = set(sa.inspect(engine_migrado).get_table_names()) - {"alembic_version"}
    assert nomes == TABELAS


def test_tabelas_diferidas_nao_existem(engine_migrado):
    nomes = set(sa.inspect(engine_migrado).get_table_names())
    assert not nomes & {"consentimentos", "processos_judiciais"}


def test_migracao_e_modelos_nao_divergem(engine_migrado):
    with engine_migrado.connect() as con:
        assert compare_metadata(MigrationContext.configure(con), Base.metadata) == []


def test_scores_risco_tem_contrato_id_e_versionamento(engine_migrado):
    cols = colunas(engine_migrado, "scores_risco")
    assert {"parte_id", "contrato_id", "versao_modelo_score", "hash_config_score"} <= cols.keys()
    assert cols["parte_id"]["nullable"] and not cols["contrato_id"]["nullable"]


def test_partes_nao_tem_coluna_de_cpf_em_claro(engine_migrado):
    cols = colunas(engine_migrado, "partes")
    assert "cpf" not in cols and {"cpf_mascarado", "cpf_hash", "parte_ref"} <= cols.keys()


@pytest.mark.parametrize("tabela", COLUNAS_CIFRADAS)
def test_colunas_sensiveis_sao_bytes(engine_migrado, tabela):
    cols = colunas(engine_migrado, tabela)
    for nome in COLUNAS_CIFRADAS[tabela]:
        assert isinstance(cols[nome]["type"], sa.LargeBinary), f"{tabela}.{nome}"


def test_contrato_nasce_recebido_com_id_do_banco(contrato):
    assert contrato.id is not None
    assert contrato.status == "recebido"


def test_status_desconhecido_e_recusado_pelo_banco(sessao, contrato):
    with pytest.raises(sa.exc.DBAPIError):
        sessao.execute(sa.text("UPDATE contratos SET status = 'inventado'"))


def test_banco_recusa_nome_de_pessoa_fisica_em_claro(sessao, contrato):
    sessao.add(Parte(
        contrato_id=contrato.id, ordem=0, tipo_pessoa="PF", nome_razao_social="Fulana"
    ))
    with pytest.raises(IntegrityError, match="nome_pf_cifrado"):
        sessao.flush()


def test_banco_aceita_pj_em_claro_e_pf_cifrada(sessao, contrato):
    sessao.add_all([
        Parte(contrato_id=contrato.id, ordem=0, tipo_pessoa="PJ", nome_razao_social="Acme Ltda"),
        Parte(contrato_id=contrato.id, ordem=1, tipo_pessoa="PF", nome_cifrado=b"\x00\x01"),
    ])
    sessao.flush()


def test_scores_da_mesma_transacao_tem_ordem(sessao, contrato):
    # now() do Postgres congela no inicio da transacao; o score corrente ficaria ambiguo.
    scores = []
    for _ in range(2):
        s = ScoreRisco(
            contrato_id=contrato.id, score_contratual=0, score_composto=0, faixa="baixo",
            breakdown={}, versao_modelo_score="fase0.1", hash_config_score="x",
        )
        sessao.add(s)
        sessao.flush()
        scores.append(s)
    assert scores[0].data_calculo < scores[1].data_calculo


def test_downgrade_limpa_tudo(engine_descartavel):
    command.downgrade(config_alembic(engine_descartavel), "base")
    assert set(sa.inspect(engine_descartavel).get_table_names()) <= {"alembic_version"}
    assert sa.inspect(engine_descartavel).get_enums() == []
    command.upgrade(config_alembic(engine_descartavel), "head")  # e volta a subir


def test_campos_extraidos_guardam_a_conferencia(engine_migrado):
    assert "conferencia" in colunas(engine_migrado, "campos_extraidos")
