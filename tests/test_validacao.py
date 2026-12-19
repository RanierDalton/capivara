"""Validação cadastral. O corte é no HTTP (respx); nenhum teste daqui usa a rede."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest

from capivara.adapters.brasilapi import (
    URL_BASE, BrasilApi, CadastroIndisponivel, RespostaCep, RespostaCnpj,
)
from capivara.llm.esquema import ParteExtraida
from capivara.servicos.validacao import (
    cnpj_valido, cpf_valido, normalizar_documento, razoes_equivalentes, validar_parte,
)
from tests.fakes import FakeCadastral

CNPJ = "11222333000181"
AGORA = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def parte(**troca) -> ParteExtraida:
    return ParteExtraida(**{
        "tipo_pessoa": "PJ", "nome_razao_social": "ACME TECNOLOGIA LTDA", "documento": CNPJ,
        "papel_contrato": "reveladora", "cep": "01310100", "trecho_fonte": "t", "pagina": 1,
    } | troca)


def cadastro(**troca) -> RespostaCnpj:
    return RespostaCnpj(**{
        "situacao": "ativa", "descricao_situacao": "ATIVA", "razao_social": "ACME TECNOLOGIA LTDA",
        "cep": "01310100", "municipio": "SAO PAULO", "uf": "SP", "consultado_em": AGORA,
    } | troca)


# --- dígito verificador ---


def test_normaliza_pontuacao_e_caixa():
    assert normalizar_documento("12.345.678/0001-95") == "12345678000195"
    assert normalizar_documento(" 12.abc.345/01de-35 ") == "12ABC34501DE35"


@pytest.mark.parametrize("cnpj, valido", [
    ("11.222.333/0001-81", True),
    ("00.000.000/0001-91", True),
    ("11.222.333/0001-82", False),
    ("12.ABC.345/01DE-35", True),  # exemplo oficial do formato alfanumérico
    ("12.ABC.345/01DE-36", False),
    ("12ABC34501DEA5", False),  # os dois dígitos finais são sempre números
    ("00000000000000", False),  # o cálculo fecha, mas não é um CNPJ
    ("1122233300018", False),
    ("", False),
])
def test_cnpj(cnpj, valido):
    assert cnpj_valido(cnpj) is valido


@pytest.mark.parametrize("cpf, valido", [
    ("123.456.789-09", True),
    ("987.654.321-00", True),
    ("123.456.789-01", False),
    ("111.111.111-11", False),
    ("1234567890", False),
    ("1234567890A", False),
])
def test_cpf(cpf, valido):
    assert cpf_valido(cpf) is valido


# --- razão social ---


@pytest.mark.parametrize("a, b", [
    ("Beta Serviços S.A.", "BETA SERVICOS S/A"),
    ("Beta Serviços S.A.", "BETA SERVICOS SOCIEDADE ANONIMA"),
    ("Acme Tecnologia Limitada", "ACME TECNOLOGIA LTDA."),
    ("Silva & Souza Ltda", "SILVA E SOUZA LTDA"),
    ("Acme Tecnologia Ltda - ME", "ACME TECNOLOGIA LTDA"),
    ("Companhia Alfa", "CIA ALFA"),
    ("Porto-Seguro Ltda", "PORTO SEGURO LTDA"),
])
def test_razoes_que_so_diferem_na_grafia_sao_equivalentes(a, b):
    assert razoes_equivalentes(a, b)


@pytest.mark.parametrize("a, b", [
    ("ACME TECNOLOGIA LTDA", "ACME TECNOLOGIA E SERVICOS LTDA"),
    ("ACME TECNOLOGIA LTDA", "ACME TECNOLOGIA SA"),
    ("ACME TECNOLOGIA LTDA", "ACME TECNOLOGIA LTDA EM RECUPERACAO JUDICIAL"),
])
def test_razoes_diferentes_nao_sao_equivalentes(a, b):
    assert not razoes_equivalentes(a, b)


# --- validar_parte ---


def test_cnpj_ativo_sem_divergencia():
    r = validar_parte(parte(), FakeCadastral(cadastro()))
    assert (r.fonte, r.situacao, r.divergencias) == ("brasilapi", "ativa", [])
    assert r.data_consulta == AGORA


def test_cnpj_baixado_fica_irregular():
    r = validar_parte(parte(), FakeCadastral(
        cadastro(situacao="irregular", descricao_situacao="BAIXADA")))
    assert r.situacao == "irregular"
    assert r.resultado_bruto["descricao_situacao"] == "BAIXADA"


def test_cnpj_com_digito_invalido_nem_consulta():
    cliente = FakeCadastral(cadastro())
    r = validar_parte(parte(documento="11222333000182"), cliente)
    assert (r.fonte, r.situacao) == ("algoritmo_local", "invalida")
    assert cliente.consultas == []


def test_razao_social_divergente():
    r = validar_parte(parte(nome_razao_social="OUTRA LTDA"), FakeCadastral(cadastro()))
    assert r.divergencias == ["razao_social"]


def test_cep_divergente_mostra_onde_fica_cada_um():
    cep = RespostaCep(municipio="Rio de Janeiro", uf="RJ")
    r = validar_parte(parte(cep="20040-002"), FakeCadastral(cadastro(), cep))
    assert r.divergencias == ["cep"]
    assert r.resultado_bruto["cep_contrato"] == {"municipio": "Rio de Janeiro", "uf": "RJ"}


def test_cep_igual_com_hifen_nao_diverge_nem_consulta_o_cep():
    cliente = FakeCadastral(cadastro())
    assert validar_parte(parte(cep="01310-100"), cliente).divergencias == []
    assert cliente.consultas == [CNPJ]


@pytest.mark.parametrize("no_contrato, na_receita", [(None, "01310100"), ("01310100", None)])
def test_cep_ausente_de_um_lado_nao_e_divergencia(no_contrato, na_receita):
    r = validar_parte(parte(cep=no_contrato), FakeCadastral(cadastro(cep=na_receita)))
    assert r.divergencias == []


def test_falha_so_no_cep_mantem_a_situacao_do_cnpj():
    r = validar_parte(parte(cep="20040002"), FakeCadastral(cadastro(), cep=None))
    assert (r.situacao, r.divergencias) == ("ativa", ["cep"])
    assert r.resultado_bruto["cep_contrato"] == {"erro": "sem resposta no teste"}


def test_cadastro_fora_do_ar_vira_indeterminada_com_motivo():
    r = validar_parte(parte(), FakeCadastral(cnpj=None))
    assert (r.fonte, r.situacao, r.divergencias) == ("brasilapi", "indeterminada", [])
    assert r.resultado_bruto == {"erro": "sem resposta no teste"}


def test_cpf_valido_nao_e_tratado_como_cadastro_ativo():
    # D3: dígito certo não prova que o CPF existe, então nada aqui pode sugerir isso.
    cliente = FakeCadastral(cadastro())
    r = validar_parte(parte(tipo_pessoa="PF", documento="123.456.789-09"), cliente)
    assert (r.fonte, r.situacao) == ("algoritmo_local", "indeterminada")
    assert r.resultado_bruto == {"digito_valido": True, "situacao_cadastral": None}
    assert cliente.consultas == []


def test_cpf_invalido():
    r = validar_parte(parte(tipo_pessoa="PF", documento="12345678901"), FakeCadastral())
    assert (r.fonte, r.situacao) == ("algoritmo_local", "invalida")


def test_cpf_nunca_aparece_no_resultado():
    for tipo, cpf in (("PF", "12345678909"), ("PF", "12345678901"), ("PJ", "12345678909")):
        r = validar_parte(parte(tipo_pessoa=tipo, documento=cpf), FakeCadastral())
        assert cpf not in repr(r)


@pytest.mark.parametrize("na_receita", [
    "JOSE EXEMPLO 12345678909", "JOSE EXEMPLO 123.456.789-09", "JOSE EXEMPLO ***45678***",
])
@pytest.mark.parametrize("no_contrato", ["José Exemplo", "José Exemplo 12345678909"])
def test_cpf_no_nome_de_empresario_individual_sai_da_comparacao_e_do_registro(
    no_contrato, na_receita
):
    # A BrasilAPI devolve o CPF do titular no fim da razão social, em parte coberto.
    r = validar_parte(
        parte(nome_razao_social=no_contrato), FakeCadastral(cadastro(razao_social=na_receita))
    )
    assert r.divergencias == []
    assert r.resultado_bruto["razao_social"] == "JOSE EXEMPLO"


@pytest.mark.parametrize("documento", [None, "", "---"])
def test_parte_sem_documento_nao_tem_validacao(documento):  # D18
    assert validar_parte(parte(documento=documento), FakeCadastral()) is None


# --- BrasilApi ---

CORPO = {
    "cnpj": CNPJ, "situacao_cadastral": 2, "descricao_situacao_cadastral": "ATIVA",
    "razao_social": "ACME TECNOLOGIA LTDA", "cep": "01310100", "municipio": "SAO PAULO",
    "uf": "SP", "email": "a@b.example",
    "qsa": [{"nome_socio": "SOCIO SECRETO", "cnpj_cpf_do_socio": "***456789**"}],
}


@pytest.fixture
def rota_cnpj(respx_mock):
    return respx_mock.get(f"{URL_BASE}/cnpj/v1/{CNPJ}")


@pytest.fixture
def rota_cep(respx_mock):
    return respx_mock.get(f"{URL_BASE}/cep/v2/01310100")


def test_brasilapi_le_a_resposta_sem_os_dados_dos_socios(rota_cnpj):
    rota_cnpj.respond(json=CORPO)
    r = BrasilApi(relogio=lambda: AGORA).cnpj(CNPJ)
    assert r == cadastro()
    assert "SECRETO" not in repr(r) and "example" not in repr(r)


@pytest.mark.parametrize("codigo, situacao", [
    (1, "irregular"), (2, "ativa"), (3, "irregular"), (4, "irregular"), (8, "irregular"),
])
def test_brasilapi_codigos_de_situacao(rota_cnpj, codigo, situacao):
    rota_cnpj.respond(json=CORPO | {"situacao_cadastral": codigo})
    assert BrasilApi().cnpj(CNPJ).situacao == situacao


@pytest.mark.parametrize("resposta, motivo, tentativas", [
    ({"status_code": 500}, "erro 500", 2),
    ({"status_code": 429}, "erro 429", 1),
    ({"status_code": 404, "json": {"type": "not_found"}}, "não encontrado", 1),
    ({"text": "<html>"}, "formato inesperado", 1),
    ({"json": []}, "formato inesperado", 1),
    ({"json": {"cnpj": CNPJ}}, "formato inesperado", 1),
    ({"json": CORPO | {"situacao_cadastral": 99}}, "formato inesperado", 1),
    ({"json": CORPO | {"cnpj": "12345678000195"}}, "formato inesperado", 1),
])
def test_brasilapi_falha_com_motivo(rota_cnpj, resposta, motivo, tentativas):
    rota_cnpj.respond(**resposta)
    with pytest.raises(CadastroIndisponivel, match=motivo):
        BrasilApi().cnpj(CNPJ)
    assert rota_cnpj.call_count == tentativas


@pytest.mark.parametrize("erro, motivo", [
    (httpx.ReadTimeout, "tempo esgotado"), (httpx.ConnectError, "falha de conexão"),
])
def test_brasilapi_sem_rede_tenta_duas_vezes(rota_cnpj, erro, motivo):
    rota_cnpj.mock(side_effect=erro)
    r = validar_parte(parte(), BrasilApi())
    assert r.situacao == "indeterminada" and motivo in r.resultado_bruto["erro"]
    assert rota_cnpj.call_count == 2


def test_brasilapi_segunda_tentativa_resolve(rota_cnpj):
    rota_cnpj.mock(side_effect=[httpx.ReadTimeout, httpx.Response(200, json=CORPO)])
    assert BrasilApi().cnpj(CNPJ).situacao == "ativa"


def test_cache_vale_24h_e_guarda_a_hora_da_consulta(rota_cnpj):
    rota_cnpj.respond(json=CORPO)
    agora = [AGORA]
    api = BrasilApi(relogio=lambda: agora[0])
    api.cnpj(CNPJ)
    agora[0] += timedelta(hours=23)
    # A evidência é da primeira consulta; dizer "agora" seria falso.
    assert api.cnpj(CNPJ).consultado_em == AGORA
    assert rota_cnpj.call_count == 1
    agora[0] += timedelta(hours=2)
    assert api.cnpj(CNPJ).consultado_em == agora[0]
    assert rota_cnpj.call_count == 2


def test_falha_nao_entra_no_cache(rota_cnpj):
    rota_cnpj.mock(side_effect=[httpx.Response(404), httpx.Response(200, json=CORPO)])
    api = BrasilApi()
    with pytest.raises(CadastroIndisponivel):
        api.cnpj(CNPJ)
    assert api.cnpj(CNPJ).situacao == "ativa"


def test_brasilapi_cep(rota_cep):
    rota_cep.respond(json={"cep": "01310100", "state": "SP", "city": "São Paulo"})
    api = BrasilApi()
    assert api.cep("01310100") == api.cep("01310100") == RespostaCep("São Paulo", "SP")
    assert rota_cep.call_count == 1


def test_brasilapi_cep_404_e_falha_e_nao_cep_inexistente(rota_cep):
    # A API devolve 404 tanto para CEP inexistente quanto com os serviços de origem fora do ar.
    rota_cep.respond(404, json={"type": "service_error"})
    with pytest.raises(CadastroIndisponivel):
        BrasilApi().cep("01310100")


@pytest.mark.parametrize("cep", ["123", "../cnpj/v1", ""])
def test_cep_malformado_nao_vira_url(respx_mock, cep):
    with pytest.raises(CadastroIndisponivel, match="CEP"):
        BrasilApi().cep(cep)
    assert respx_mock.calls.call_count == 0
