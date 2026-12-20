"""Consulta ao Portal da Transparência. O corte é no HTTP (respx); nada daqui usa a rede."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from capivara.adapters.transparencia import (
    MAXIMO_DE_PAGINAS, URL_BASE, PortalTransparencia, Sancao,
)
from capivara.servicos.sancoes import dia_da_consulta
from tests.fakes import FakeSancoes

CNPJ = "11222333000181"
FILIAL = "11222333000262"
AGORA = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def registro(id_=1, **troca) -> dict:
    """Só os campos do contrato publicado pela API (CeisDTO) que importam aqui."""
    return {
        "id": id_, "dataInicioSancao": "10/01/2026", "dataFimSancao": "10/01/2028",
        "tipoSancao": {"descricaoResumida": "Impedimento", "descricaoPortal": "x"},
        "orgaoSancionador": {"nome": "Prefeitura", "siglaUf": "SP"},
        "sancionado": {"nome": "ACME", "codigoFormatado": "11.222.333/0001-81"},
        "linkPublicacao": "https://exemplo.invalid/do",
        "textoPublicacao": "cita FULANO SECRETO",
    } | troca


def portal(**kw) -> PortalTransparencia:
    return PortalTransparencia(SecretStr("chave-secreta"), **kw)


@pytest.fixture
def rotas(respx_mock):
    """Os dois cadastros vazios, até o teste dizer outra coisa."""
    r = {c: respx_mock.get(f"{URL_BASE}/{c}") for c in ("ceis", "cnep")}
    for rota in r.values():
        rota.respond(json=[])
    return r


def paginas(*listas):
    """Responde conforme o número da página; depois da última, lista vazia."""
    def responder(pedido):
        n = int(pedido.url.params["pagina"])
        return httpx.Response(200, json=listas[n - 1] if n <= len(listas) else [])
    return responder


def test_le_o_registro_e_descarta_o_texto_da_publicacao(rotas):
    rotas["ceis"].mock(side_effect=paginas([registro()]))
    c = portal(relogio=lambda: AGORA).consultar(CNPJ)
    assert c.registros == (Sancao(
        "ceis", CNPJ, "Impedimento", "Prefeitura", date(2026, 1, 10), date(2028, 1, 10),
        "https://exemplo.invalid/do"),)
    assert c.falha is None and c.consultado_em == AGORA and "SECRETO" not in repr(c)


def test_envia_cnpj_e_chave_do_jeito_que_a_api_pede(rotas):
    portal().consultar(CNPJ)
    for rota in rotas.values():
        pedido = rota.calls.last.request
        assert dict(pedido.url.params) == {"codigoSancionado": CNPJ, "pagina": "1"}
        assert pedido.headers["chave-api-dados"] == "chave-secreta"


def test_nada_encontrado_nao_e_falha(rotas):
    c = portal().consultar(CNPJ)
    assert (c.registros, c.falha) == ((), None)


def test_le_todas_as_paginas_sem_repetir(rotas):
    rotas["cnep"].mock(side_effect=paginas([registro(1), registro(2)], [registro(2), registro(3)]))
    c = portal().consultar(CNPJ)
    assert len(c.registros) == 3 and {r.cadastro for r in c.registros} == {"cnep"}


def test_api_que_ignora_a_pagina_nao_prende_a_leitura(rotas):
    rotas["ceis"].respond(json=[registro()])
    c = portal().consultar(CNPJ)
    assert len(c.registros) == 1 and c.falha is None and rotas["ceis"].call_count == 2


def test_registros_alem_do_limite_sao_avisados(rotas):
    rotas["ceis"].mock(side_effect=paginas(*[[registro(n)] for n in range(1, 99)]))
    c = portal().consultar(CNPJ)
    assert len(c.registros) == MAXIMO_DE_PAGINAS and "limite de leitura" in c.falha


def test_filial_da_mesma_empresa_conta(rotas):
    rotas["ceis"].mock(side_effect=paginas(
        [registro(sancionado={"nome": "x", "codigoFormatado": "11.222.333/0002-62"})]))
    assert portal().consultar(CNPJ).registros[0].cnpj == FILIAL


@pytest.mark.parametrize("troca", [
    {"sancionado": {"nome": "x", "codigoFormatado": "99.777.555/0001-01"}},  # filtro ignorado
    {"sancionado": {"nome": "x", "codigoFormatado": "***.456.789-**"}},
    {"sancionado": {"nome": "x", "codigoFormatado": None}},
    {"sancionado": None},
    {"dataFimSancao": "2028-01-10"},
    {"dataFimSancao": "31/02/2028"},
])
def test_registro_que_nao_da_para_ler_vira_falha_e_nao_lista_vazia(rotas, troca):
    rotas["ceis"].respond(json=[registro(**troca)])
    c = portal().consultar(CNPJ)
    assert c.registros == () and c.falha == "CEIS: resposta em formato inesperado"


@pytest.mark.parametrize("valor", [None, "", "Sem informação"])
def test_data_que_o_portal_nao_informa(rotas, valor):
    rotas["ceis"].mock(side_effect=paginas([registro(dataFimSancao=valor)]))
    assert portal().consultar(CNPJ).registros[0].fim is None


@pytest.mark.parametrize("link", [None, "", "javascript:alert(1)", "Diário Oficial p. 3"])
def test_link_que_nao_e_endereco_web_e_descartado(rotas, link):
    rotas["ceis"].mock(side_effect=paginas([registro(linkPublicacao=link)]))
    assert portal().consultar(CNPJ).registros[0].link is None


@pytest.mark.parametrize("resposta, motivo, tentativas", [
    ({"status_code": 401}, "chave da API foi recusada", 1),
    ({"status_code": 403}, "chave da API foi recusada", 1),
    ({"status_code": 429}, "limite de consultas", 1),
    ({"status_code": 302}, "erro 302", 1),
    ({"status_code": 500}, "erro 500", 2),
    ({"text": "<html>"}, "formato inesperado", 1),
    ({"json": {"erro": "x"}}, "formato inesperado", 1),
    ({"json": {}}, "formato inesperado", 1),  # um objeto vazio não é "nada consta"
    ({"json": ["x"]}, "formato inesperado", 1),
])
def test_falha_traz_o_motivo_e_nao_esconde_o_outro_cadastro(rotas, resposta, motivo, tentativas):
    rotas["ceis"].respond(**resposta)
    rotas["cnep"].mock(side_effect=paginas([registro()]))
    c = portal().consultar(CNPJ)
    assert c.falha.startswith("CEIS: ") and motivo in c.falha and "CNEP" not in c.falha
    assert [r.cadastro for r in c.registros] == ["cnep"]
    assert rotas["ceis"].call_count == tentativas


@pytest.mark.parametrize("erro, motivo", [
    (httpx.ReadTimeout, "tempo esgotado"), (httpx.ConnectError, "falha de conexão"),
])
def test_sem_rede_tenta_duas_vezes_e_nao_mostra_a_chave(rotas, erro, motivo):
    rotas["ceis"].mock(side_effect=erro)
    c = portal().consultar(CNPJ)
    assert motivo in c.falha and "secreta" not in repr(c) and rotas["ceis"].call_count == 2


def test_falha_na_segunda_pagina_mantem_a_primeira(rotas):
    rotas["ceis"].mock(side_effect=[httpx.Response(200, json=[registro()]), httpx.Response(429)])
    c = portal().consultar(CNPJ)
    assert len(c.registros) == 1 and "limite" in c.falha


def test_cache_de_24h_so_para_consulta_completa(rotas):
    agora = [AGORA]
    api = portal(relogio=lambda: agora[0])
    rotas["ceis"].respond(500)
    assert api.consultar(CNPJ).falha
    rotas["ceis"].respond(json=[])
    assert api.consultar(CNPJ).falha is None  # a falha não ficou guardada
    chamadas = rotas["ceis"].call_count
    agora[0] += timedelta(hours=23)
    assert api.consultar(CNPJ).consultado_em == AGORA and rotas["ceis"].call_count == chamadas
    agora[0] += timedelta(hours=2)
    assert api.consultar(CNPJ).consultado_em == agora[0]


def test_dia_da_consulta_e_o_do_brasil():
    c = FakeSancoes().consultar(CNPJ)
    noite = type(c)(datetime(2026, 12, 19, 1, 0, tzinfo=UTC))  # 22h do dia 18 em Brasília
    assert dia_da_consulta(noite) == date(2026, 12, 18)
