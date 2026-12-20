"""Expurgo: o contrato some, e o que sobra não identifica ninguém nem pode ser lido (D15)."""

from dataclasses import replace
from uuid import uuid4

import pytest
import sqlalchemy as sa

from capivara.crypto.envelope import FalhaDeDecifracao, desembrulhar
from capivara.db.models import Alerta, AnaliseClausula, CampoExtraido, Parte, Revisao, ScoreRisco
from capivara.servicos.expurgo import ArquivoNaoApagado, ContratoInexistente, expurgar
from capivara.servicos.pipeline import processar, receber
from tests.fakes import FakeSancoes, deps_de_teste, sancao
from tests.fixtures import gerar_ndas as ndas
from tests.test_api import cliente_de, enviar
from tests.test_pipeline import analisar, com_pessoa_fisica, contrato, ler
from tests.test_privacidade import binarios, despejo
from tests.test_revisao import revisar_tudo, scores

pytestmark = pytest.mark.integracao


@pytest.fixture
def revisado(abrir_sessao):
    """Contrato com pessoa física, analisado e revisado: todas as tabelas têm linhas."""
    deps = deps_de_teste(abrir_sessao, com_pessoa_fisica())
    cid = analisar(deps, ndas.nda_pessoa_fisica())
    with deps.abrir_sessao.begin() as s:  # a segunda parte não está neste PDF
        s.execute(sa.update(Parte).values(ancoragem="ancorado"))
    revisar_tudo(deps, cid)
    return deps, cid


def test_expurgo_apaga_arquivo_destroi_chave_e_marca_status(revisado):
    deps, cid = revisado
    chave = contrato(deps, cid).arquivo_url
    assert deps.blob.existe(chave)
    expurgar(cid, deps)
    c = contrato(deps, cid)
    assert c.status == "expurgado" and c.dek_embrulhada is None
    assert not deps.blob.existe(chave)


def test_a_chave_nao_sobra_em_nenhuma_coluna(revisado):
    deps, cid = revisado
    antiga = contrato(deps, cid).dek_embrulhada
    expurgar(cid, deps)
    restantes = binarios(deps)
    assert restantes and antiga not in restantes  # o conteúdo cifrado fica, sem chave
    for valor in restantes:
        with pytest.raises(FalhaDeDecifracao):
            desembrulhar(valor, deps.chaves)


def test_nada_que_identifique_as_partes_sobra(revisado):
    deps, cid = revisado
    partes = ler(deps, Parte, cid)
    marcas = {v for p in partes for v in (p.cnpj, p.nome_razao_social, p.cpf_mascarado,
                                          p.cpf_hash, p.parte_ref) if v}
    assert len(marcas) == 6 and all(m in despejo(deps) for m in marcas)
    expurgar(cid, deps)
    depois = despejo(deps)
    assert [m for m in marcas if m in depois] == []
    assert "SAO PAULO" not in depois  # resposta da BrasilAPI
    assert ler(deps, Alerta, cid) == []


def test_expurgo_limpa_as_sancoes(deps):
    deps = replace(deps, sancoes=FakeSancoes({"99777555000101": [sancao()]}))
    cid = analisar(deps)
    assert "Prefeitura Fictícia" in despejo(deps)
    expurgar(cid, deps)
    depois = despejo(deps)
    assert "Prefeitura Fictícia" not in depois and "99777555000101" not in depois


def test_trilha_de_auditoria_e_scores_permanecem(revisado):
    deps, cid = revisado
    antes = [(s.id, s.score_composto) for s in scores(deps, cid)]
    expurgar(cid, deps)
    assert [(s.id, s.score_composto) for s in scores(deps, cid)] == antes
    assert len(ler(deps, Revisao, cid)) == 17
    assert len(ler(deps, CampoExtraido, cid)) == 8 and len(ler(deps, AnaliseClausula, cid)) == 9


def test_expurgo_nao_toca_em_outro_contrato(deps):
    cid, outro = analisar(deps), analisar(deps)
    expurgar(cid, deps)
    c = contrato(deps, outro)
    assert c.status == "aguardando_revisao" and deps.blob.existe(c.arquivo_url)
    assert all(p.cnpj and p.parte_ref for p in ler(deps, Parte, outro))
    assert ler(deps, Alerta, outro)


def test_expurgo_e_idempotente(deps):
    cid = analisar(deps)
    expurgar(cid, deps)
    expurgar(cid, deps)
    assert contrato(deps, cid).status == "expurgado"


def test_falha_no_storage_destroi_a_chave_e_pode_ser_repetida(deps):
    class ForaDoAr:
        def delete(self, chave):
            raise ConnectionError("endereço interno do storage")

    cid = analisar(deps)
    with pytest.raises(ArquivoNaoApagado) as erro:
        expurgar(cid, replace(deps, blob=ForaDoAr()))
    assert "interno" not in str(erro.value)
    c = contrato(deps, cid)
    assert c.status == "expurgado" and c.dek_embrulhada is None
    assert deps.blob.existe(c.arquivo_url)
    expurgar(cid, deps)  # a segunda tentativa apaga o arquivo
    assert not deps.blob.existe(c.arquivo_url)


def test_contrato_expurgado_antes_da_analise_nao_e_processado(deps):
    cid = receber(ndas.nda_completo(), "NDA", deps)
    expurgar(cid, deps)
    processar(cid, deps)
    assert contrato(deps, cid).status == "expurgado" and deps.extrator.chamadas == 0


def test_expurgo_de_id_inexistente(deps):
    with pytest.raises(ContratoInexistente):
        expurgar(uuid4(), deps)


def test_rota_delete(deps):
    with cliente_de(deps) as c:
        local = enviar(c).headers["location"]
        assert c.delete(local).status_code == 204
        assert c.delete(local).status_code == 204
        corpo = c.get(local).json()
        assert corpo["status"] == "expurgado" and corpo["score"]
        # Itens com valor nulo pareceriam "não consta no contrato".
        assert [corpo[k] for k in ("partes", "campos", "clausulas", "alertas")] == [[]] * 4
        assert c.post(f"{local}/revisao", json={"itens": []}).status_code == 409
        assert c.delete(f"/contratos/{uuid4()}").status_code == 404
    assert len(ler(deps, ScoreRisco, corpo["id"])) == 1


def test_rota_avisa_quando_o_arquivo_nao_foi_apagado(deps):
    class ForaDoAr:
        def put(self, chave, dados): ...
        def get(self, chave): return b""
        def delete(self, chave): raise ConnectionError

    with cliente_de(replace(deps, blob=ForaDoAr())) as c:
        r = c.delete(enviar(c).headers["location"])
    assert r.status_code == 503 and "repita" in r.json()["detail"]
