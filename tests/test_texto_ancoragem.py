import pytest

from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.texto import PdfInvalido, SemCamadaDeTexto, extrair_texto, normalizar
from tests.fixtures import gerar_ndas as ndas

VIGENCIA = "O prazo de vigência é de 12 (doze) meses."


# --- o que precisa ancorar ---


@pytest.mark.parametrize("trecho, gabarito", [
    pytest.param("prazo de vigência é de 12 (doze) meses", VIGENCIA, id="literal"),
    pytest.param("prazo de vigência é de 12 meses", "O prazo  de\nvigência é\t de 12 meses.",
                 id="espaco-e-quebra"),
    pytest.param("VIGENCIA", "vigência", id="acento-e-caixa"),
    pytest.param("informação confidencial", "informação confiden-\ncial", id="hifen-de-quebra"),
    pytest.param("decreto-lei nº 5.452", "decreto-\nlei nº 5.452", id="hifen-real-na-quebra"),
    pytest.param('a "Parte Receptora"', "a “Parte Receptora”", id="aspas-curvas"),
    pytest.param("prazo - 12 meses", "prazo – 12 meses", id="travessao"),
    pytest.param("confidencial e oficial", "conﬁdencial e oﬁcial", id="ligadura"),
    pytest.param("multa de R$ 5.000", "multa de R$ 5.000. Nova cláusula", id="ponto-final"),
    pytest.param("(doze) meses.", VIGENCIA, id="pontuacao-na-borda"),
])
def test_ancora(trecho, gabarito):
    assert verificar_ancoragem(trecho, gabarito) == "ancorado"


# --- o que não pode ancorar ---


@pytest.mark.parametrize("trecho, gabarito", [
    pytest.param("o contrato dura um ano", VIGENCIA, id="parafrase"),
    pytest.param("multa de R$ 90.000,00 por infração", VIGENCIA, id="inventado"),
    pytest.param("prazo de 12 meses", VIGENCIA, id="palavras-omitidas"),
    pytest.param("2 (doze) meses", VIGENCIA, id="numero-cortado-no-inicio"),
    pytest.param("multa de R$ 5", "multa de R$ 50.000,00", id="numero-cortado-no-fim"),
    pytest.param("multa de R$ 5.000", "multa de R$ 5.000.000,00", id="milhar-cortado"),
    pytest.param("000,00 (cinquenta mil", "R$ 50.000,00 (cinquenta mil reais)",
                 id="milhar-cortado-no-inicio"),
    pytest.param("12", VIGENCIA, id="curto-demais"),
    pytest.param("", VIGENCIA, id="vazio"),
    pytest.param(" \n ", VIGENCIA, id="so-espaco"),
])
def test_nao_ancora(trecho, gabarito):
    assert verificar_ancoragem(trecho, gabarito) == "nao_ancorado"


def test_trecho_e_texto_e_nao_expressao_regular():
    assert verificar_ancoragem("prazo.*meses", VIGENCIA) == "nao_ancorado"


def test_normalizar_e_idempotente():
    uma = normalizar("  Cláusula 3ª –\n VIGÊNCIA confiden-\ncial ")
    assert normalizar(uma) == uma


# --- PDFs ---


@pytest.mark.parametrize("gerador, clausulas", [
    (ndas.nda_completo, ndas.CLAUSULAS),
    (ndas.nda_ambiguo, ndas.CLAUSULAS | ndas.AMBIGUAS),
    (ndas.nda_pessoa_fisica, ndas.CLAUSULAS),
    (ndas.nda_vigencia_sem_data_base, {"vigencia": ndas.VIGENCIA_SEM_DATA_BASE}),
])
def test_clausulas_do_nda_sintetico_ancoram(gerador, clausulas):
    texto = extrair_texto(gerador())
    for tipo, clausula in clausulas.items():
        assert verificar_ancoragem(clausula, texto) == "ancorado", tipo


def test_partes_ancoram():
    assert verificar_ancoragem(ndas.PARTES_PJ, extrair_texto(ndas.nda_completo())) == "ancorado"
    assert verificar_ancoragem(ndas.PARTES_PF, extrair_texto(ndas.nda_pessoa_fisica())) == "ancorado"


def test_clausula_removida_nao_ancora():
    texto = extrair_texto(ndas.nda_sem_multa())
    assert verificar_ancoragem(ndas.CLAUSULAS["penalidade"], texto) == "nao_ancorado"


def test_valor_adulterado_nao_ancora():  # pronto-quando #5 do spec
    texto = extrair_texto(ndas.nda_completo())
    adulterado = ndas.CLAUSULAS["penalidade"].replace("50.000,00", "5.000,00")
    assert verificar_ancoragem(adulterado, texto) == "nao_ancorado"


def test_geradores_sao_reproduziveis():
    assert ndas.nda_completo() == ndas.nda_completo()


def test_pdf_escaneado_levanta():
    with pytest.raises(SemCamadaDeTexto):
        extrair_texto(ndas.pdf_escaneado_sem_texto())


@pytest.mark.parametrize("dados", [b"", b"MZ\x90\x00", ndas.nda_completo()[:300]],
                         ids=["vazio", "executavel", "truncado"])
def test_arquivo_que_nao_e_pdf_legivel_levanta(dados):
    with pytest.raises(PdfInvalido):
        extrair_texto(dados)
