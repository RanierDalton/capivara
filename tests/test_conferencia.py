import pytest

from capivara.servicos.conferencia import conferir_valor


@pytest.mark.parametrize("campo, valor, trecho", [
    ("vigencia_inicio", "2026-12-01", "início em 1º de dezembro de 2026"),
    ("vigencia_fim", "2028-11-30", "até 30/11/2028"),
    ("vigencia_fim", "2028-03-05", "até 05 de março de 2028"),
    ("vigencia_fim", "2028-03-05", "até 5.3.2028"),
    ("vigencia_meses", "24", "por 24 (vinte e quatro) meses"),
    ("vigencia_meses", "24", "por vinte e quatro meses"),
    ("vigencia_meses", "24", "pelo prazo de 2 (dois) anos"),
    ("vigencia_meses", "1", "por um mês"),
    ("prazo_sigilo_meses", "120", "pelo prazo de dez anos"),
    ("prazo_aviso_denuncia_dias", "60", "antecedência de 60 (sessenta)\ndias"),
    ("prazo_aviso_denuncia_dias", "120", "antecedência de cento e vinte dias"),
    ("prazo_aviso_denuncia_dias", "30", "antecedência de 1 (um) mês"),
    ("valor_multa", "50000.00", "multa de R$ 50.000,00 (cinquenta mil reais)"),
    ("valor_multa", "50000", "multa de R$50.000"),
    ("valor_multa", "1500.50", "multa de R$ 1.500,50"),
    ("valor_multa", "10%", "multa de 10% (dez por cento)"),
    ("valor_multa", "2.5%", "multa de 2,5 % do valor"),
])
def test_confere(campo, valor, trecho):
    assert conferir_valor(campo, valor, trecho) == "confere"


@pytest.mark.parametrize("campo, valor, trecho", [
    pytest.param("valor_multa", "5000.00", "multa de R$ 50.000,00", id="zero-a-menos"),
    pytest.param("valor_multa", "50000.00", "multa a ser arbitrada", id="sem-valor-no-trecho"),
    pytest.param("valor_multa", "10.00", "multa de 10%", id="percentual-virou-reais"),
    pytest.param("valor_multa", "50 mil", "multa de R$ 50.000,00", id="formato-errado"),
    pytest.param("valor_multa", "NaN", "multa de R$ 50.000,00", id="nan"),
    pytest.param("vigencia_meses", "12", "por 24 (vinte e quatro) meses", id="outro-numero"),
    pytest.param("vigencia_meses", "60", "denúncia com 60 (sessenta) dias", id="outra-unidade"),
    pytest.param("vigencia_meses", "2", "pelo prazo de 2 anos", id="nao-converteu"),
    pytest.param("vigencia_meses", "4", "por 24 meses", id="numero-cortado"),
    pytest.param("vigencia_inicio", "2026-01-12", "início em 1º de dezembro de 2026", id="dia-mes"),
    pytest.param("vigencia_inicio", "2026-12-01", "a contar da assinatura", id="data-inventada"),
    pytest.param("vigencia_inicio", "01/12/2026", "início em 01/12/2026", id="data-fora-do-iso"),
    pytest.param("vigencia_meses", "24", None, id="sem-trecho"),
])
def test_diverge(campo, valor, trecho):
    assert conferir_valor(campo, valor, trecho) == "diverge"


@pytest.mark.parametrize("campo, valor, trecho", [
    ("vigencia_inicio", None, None),
    ("multa_tem_teto", "true", "limitada a esse valor"),
    ("renovacao_automatica", "false", "sem renovação automática"),
])
def test_nao_verificavel(campo, valor, trecho):
    assert conferir_valor(campo, valor, trecho) == "nao_verificavel"


def test_booleano_fora_do_formato_diverge():
    assert conferir_valor("multa_tem_teto", "talvez", "limitada a esse valor") == "diverge"


def test_data_impossivel_no_trecho_nao_quebra():
    assert conferir_valor("vigencia_fim", "2027-02-28", "até 31/02/2027") == "diverge"
