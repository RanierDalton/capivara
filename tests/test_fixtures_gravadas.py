"""O código em volta do modelo, rodado sobre respostas reais gravadas. Sem rede e sem custo."""

import warnings
from datetime import date

import pytest

from capivara.llm.esquema import ExtracaoNDA
from capivara.servicos.alertas import derivar_alertas
from capivara.servicos.score import calcular, carregar_config
from tests.avaliacao import CASOS, problemas, versao_do_pedido
from tests.fixtures.extracoes import PASTA, gravacao


def extracao(nome: str) -> ExtracaoNDA:
    return ExtracaoNDA.model_validate(gravacao(nome)["resposta"])


def test_todo_caso_tem_resposta_gravada():
    assert {f.stem for f in PASTA.glob("*.json")} == set(CASOS)


@pytest.mark.parametrize("nome", CASOS)
def test_resposta_gravada_bate_com_o_gabarito(nome):
    assert problemas(nome, extracao(nome)) == []


def test_gabarito_percebe_resposta_errada():
    # Sem isto, uma avaliação que nunca reclama passaria por acerto total.
    dados = gravacao("nda_completo")["resposta"]
    por_campo = {c["campo"]: c for c in dados["campos"]}
    por_campo["valor_multa"]["valor"] = "5000.00"
    por_campo["vigencia_fim"]["trecho_fonte"] = "término em 30 de novembro de 2028, frase inventada"
    dados["partes"][0]["documento"] = "00000000000191"
    dados["clausulas"][0]["presente"] = "ausente"
    achados = " | ".join(problemas("nda_completo", ExtracaoNDA.model_validate(dados)))
    for esperado in ("valor_multa: '5000.00'", "valor_multa: diverge",
                     "vigencia_fim: trecho não ancorado", "documentos:", "definicao_confidencial:"):
        assert esperado in achados


@pytest.mark.parametrize(("nome", "risco", "regras"), [
    ("nda_completo", 0, set()),
    ("nda_pessoa_fisica", 0, set()),
    ("nda_sem_multa", 15, {"clausula_ausente"}),
    # definição 10 + vigência 10 + multa sem teto 20
    ("nda_ambiguo", 40, {"clausula_ambigua", "multa_sem_teto"}),
])
def test_score_contratual_sobre_respostas_reais(nome, risco, regras):
    e = extracao(nome)
    score = calcular([], e.clausulas, e.campos, carregar_config("config/score_nda.yaml"))
    assert score.risco_contratual == risco and {p.regra for p in score.breakdown} == regras


@pytest.mark.parametrize("nome", CASOS)
def test_so_ha_alerta_quando_ha_data(nome):
    alertas = derivar_alertas(extracao(nome).campos, revisados=False, hoje=date(2026, 12, 19))
    assert bool(alertas) == (CASOS[nome].campos["vigencia_fim"] is not None)


def test_gravacoes_sao_do_prompt_atual():
    velhas = [n for n in CASOS if gravacao(n)["versao_do_pedido"] != versao_do_pedido()]
    if velhas:  # aviso, e não falha: regravar custa dinheiro
        warnings.warn(f"prompt ou esquema mudou; regrave: {velhas}", stacklevel=1)
