from time import perf_counter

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
    ("vigencia_inicio", "2027-02-01", "em primeiro de fevereiro de dois mil e vinte e sete"),
    ("vigencia_inicio", "2027-02-01", "em 1º de fevereiro de dois mil e vinte e sete"),
    ("vigencia_inicio", "2030-12-31", "trinta e um de dezembro de dois mil e trinta, e daí"),
    ("vigencia_inicio", "2027-03-15",
     "aos quinze dias do mês de março do ano de dois mil e vinte e sete"),
    ("vigencia_inicio", "2027-03-14", "aos catorze dias do mês de março do ano de 2027"),
    ("valor_multa", "20%", "pagará vinte por cento do valor do contrato"),
    ("valor_multa", "25%", "pagará vinte e cinco por cento do valor"),
    ("valor_multa", "100%", "cem por cento do valor"),
    ("valor_multa", "20%", "20 por cento do valor"),
    ("prazo_sigilo_meses", "indeterminado", "manter sigilo por tempo indeterminado"),
    ("prazo_sigilo_meses", "indeterminado", "permanecem válidas por prazo\nindeterminado"),
    ("prazo_sigilo_meses", "indeterminado", "o dever de sigilo é perpétuo"),
    ("prazo_sigilo_meses", "indeterminado", "o dever de segredo subsistirá em caráter vitalício"),
    ("prazo_sigilo_meses", "indeterminado",
     "as obrigações de confidencialidade previstas neste termo são perpétuas"),
    ("prazo_sigilo_meses", "indeterminado", "Vigência e perpetuidade do sigilo"),
    ("prazo_sigilo_meses", "indeterminado", "o prazo de sigilo é indeterminado"),
    ("prazo_sigilo_meses", "indeterminado",
     "as obrigações de confidencialidade são indeterminadas"),
    ("vigencia_meses", "indeterminado", "o prazo do contrato será indeterminado"),
    ("prazo_sigilo_meses", "indeterminado", "o sigilo perdurará indefinidamente"),
    ("vigencia_meses", "indeterminado", "vigorará sem prazo determinado"),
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
    # Na dúvida, não confere: ler só o fim do número confirmaria um valor errado.
    pytest.param("valor_multa", "5%", "dez vírgula cinco por cento", id="so-os-decimais"),
    pytest.param("valor_multa", "5%", "vinte e cinco por cento", id="so-a-unidade"),
    pytest.param("valor_multa", "20%", "quatrocentos e vinte por cento", id="so-a-dezena"),
    pytest.param("valor_multa", "50%", "entre trinta e vinte por cento", id="somou-dois"),
    pytest.param("valor_multa", "2%", "dois e meio por cento", id="perdeu-o-meio"),
    pytest.param("vigencia_inicio", "2027-02-01", "primeiro de março de dois mil e vinte e sete",
                 id="outro-mes-por-extenso"),
    pytest.param("vigencia_inicio", "2020-02-01",
                 "primeiro de fevereiro de dois mil e vinte e sete", id="ano-cortado"),
    pytest.param("vigencia_inicio", "2027-03-02",
                 "vinte e dois de março de dois mil e vinte e sete", id="dia-cortado"),
    pytest.param("prazo_sigilo_meses", "indeterminado", "pelo prazo de 5 (cinco) anos",
                 id="tem-prazo"),
    pytest.param("prazo_sigilo_meses", "indeterminado", "mesmo após o término do contrato",
                 id="nao-diz-o-prazo"),
    pytest.param("prazo_sigilo_meses", "indeterminado", "multa em valor indeterminado",
                 id="outra-coisa-indeterminada"),
    pytest.param("prazo_sigilo_meses", "indeterminado", "multa perpétua", id="multa-perpetua"),
    pytest.param("prazo_sigilo_meses", "indeterminado",
                 "as obrigações previstas neste contrato serão perpétuas", id="outra-obrigacao"),
    pytest.param("prazo_sigilo_meses", "indeterminado",
                 "o sigilo de número indeterminado de documentos", id="quantidade-indeterminada"),
    pytest.param("prazo_sigilo_meses", "indeterminado", "penalidade vitalícia",
                 id="penalidade-vitalicia"),
    pytest.param("prazo_sigilo_meses", "indeterminado",
                 "mantido o sigilo, concede licença perpétua e irrevogável", id="licenca-perpetua"),
    pytest.param("prazo_sigilo_meses", "indeterminado",
                 "poderá armazenar indefinidamente as cópias", id="outro-verbo"),
    pytest.param("prazo_sigilo_meses", "indeterminado", "o dever de sigilo não é perpétuo",
                 id="negado"),
    pytest.param("prazo_sigilo_meses", "36", "por tempo indeterminado", id="numero-inventado"),
    pytest.param("prazo_aviso_denuncia_dias", "indeterminado", "aviso por prazo indeterminado",
                 id="so-vale-para-meses"),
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


@pytest.mark.parametrize("repetido", ["vinte e ", "dois mil e vinte e sete ", "dez e dez ",
                                      "sigilo de prazo "])
def test_trecho_hostil_nao_trava_a_conferencia(repetido):
    inicio = perf_counter()
    for campo, valor in (("valor_multa", "5%"), ("vigencia_fim", "2027-01-01"),
                         ("vigencia_meses", "7"), ("vigencia_meses", "indeterminado")):
        assert conferir_valor(campo, valor, repetido * 3000) == "diverge"
    assert perf_counter() - inicio < 5  # sem o limite de repetições, passava de um minuto


def test_data_impossivel_no_trecho_nao_quebra():
    assert conferir_valor("vigencia_fim", "2027-02-28", "até 31/02/2027") == "diverge"
