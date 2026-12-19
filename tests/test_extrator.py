import base64
import json
from decimal import Decimal
from io import BytesIO

import anthropic
import httpx2
import pytest
from pydantic import ValidationError
from pypdf import PdfWriter

from capivara.adapters.extrator import (
    LIMITE_BYTES, ExtracaoRecusada, ExtratorAnthropic, PdfGrandeDemais, RespostaInvalida,
)
from capivara.llm.esquema import ClausulaAvaliada, ExtracaoNDA
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.conferencia import conferir_valor
from capivara.servicos.texto import PdfInvalido, extrair_texto
from capivara.settings import Settings
from tests.fixtures import extracoes
from tests.fixtures import gerar_ndas as ndas


class ApiSimulada:
    """Responde no lugar da API, abaixo do SDK: o corpo enviado é o que iria pela rede."""

    def __init__(self) -> None:
        self.pedidos: list[httpx2.Request] = []
        self.resposta = resposta_da_api(json.dumps(extracoes.nda_completo()))

    def __call__(self, pedido: httpx2.Request) -> httpx2.Response:
        self.pedidos.append(pedido)
        return httpx2.Response(200, json=self.resposta)

    @property
    def corpo(self) -> dict:
        return json.loads(self.pedidos[-1].content)


def resposta_da_api(texto, *, stop_reason="end_turn", **extra):
    return {
        "id": "msg_teste", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "text", "text": texto}] if texto is not None else [],
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 12_000, "output_tokens": 2_000},
    } | extra


@pytest.fixture
def api():
    return ApiSimulada()


@pytest.fixture
def extrator(api):
    cliente = anthropic.Anthropic(
        api_key="chave-de-teste", max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(api)),
    )
    return ExtratorAnthropic(Settings(_env_file=None), cliente=cliente)


# --- esquema ---


def test_fixture_valida_contra_o_esquema():
    extracao = ExtracaoNDA.model_validate(extracoes.nda_completo())
    assert len(extracao.clausulas) == 9 and len(extracao.campos) == 8


def test_fixture_ancora_e_confere_com_o_pdf():
    texto = extrair_texto(ndas.nda_completo())
    extracao = ExtracaoNDA.model_validate(extracoes.nda_completo())
    for item in [*extracao.partes, *extracao.campos, *extracao.clausulas]:
        assert verificar_ancoragem(item.trecho_fonte, texto) == "ancorado", item
    for c in extracao.campos:
        assert conferir_valor(c.campo, c.valor, c.trecho_fonte) != "diverge", c


def test_campo_sem_valor_e_aceito_como_nulo():  # Review Focus 4: não inventa data
    dados = extracoes.nda_completo()
    dados["campos"][0] |= {"valor": None, "trecho_fonte": None, "pagina": None}
    assert ExtracaoNDA.model_validate(dados).campos[0].valor is None


def test_clausula_fora_do_checklist_e_rejeitada():
    with pytest.raises(ValidationError):
        ClausulaAvaliada(clausula_tipo="inventada", presente="presente", risco_detectado=None,
                         trecho_fonte=None, pagina=None)


@pytest.mark.parametrize("lista", ["campos", "clausulas"])
def test_item_do_checklist_faltando_ou_repetido_e_rejeitado(lista):
    # Omitir uma cláusula não é o mesmo que declará-la ausente.
    faltando, repetido = extracoes.nda_completo(), extracoes.nda_completo()
    faltando[lista].pop()
    repetido[lista].append(repetido[lista][0])
    for dados in (faltando, repetido):
        with pytest.raises(ValidationError):
            ExtracaoNDA.model_validate(dados)


# --- chamada ---


def test_monta_a_chamada_certa(api, extrator):
    pdf = ndas.nda_completo()
    extrator.extrair(pdf)
    assert len(api.pedidos) == 1
    assert "server-side-fallback-2026-07-01" in api.pedidos[0].headers["anthropic-beta"]
    corpo = api.corpo
    assert corpo["model"] == "claude-opus-5-5" and corpo["fallbacks"] == "default"
    documento, instrucao = corpo["messages"][0]["content"]
    assert documento["type"] == "document" and instrucao["type"] == "text"
    assert base64.b64decode(documento["source"]["data"]) == pdf
    assert "\n" not in documento["source"]["data"]


def test_schema_enviado_respeita_os_limites_da_api(api, extrator):
    extrator.extrair(ndas.nda_completo())
    formato = api.corpo["output_config"]["format"]
    assert formato["type"] == "json_schema"
    objetos, unioes = [], 0

    def visitar(no):
        nonlocal unioes
        if isinstance(no, dict):
            unioes += "anyOf" in no
            if no.get("type") == "object":
                objetos.append(no)
            for filho in no.values():
                visitar(filho)
        elif isinstance(no, list):
            for filho in no:
                visitar(filho)

    visitar(formato["schema"])
    assert unioes <= 16  # limite documentado de parâmetros com união
    for objeto in objetos:
        assert objeto["additionalProperties"] is False
        assert set(objeto["required"]) == set(objeto["properties"])


def test_devolve_extracao_tokens_custo_e_payload(api, extrator):
    r = extrator.extrair(ndas.nda_completo())
    assert r.extracao.partes[0].documento == "11222333000181"
    assert (r.tokens_entrada, r.tokens_saida) == (12_000, 2_000)
    assert r.custo_usd == Decimal("0.088")  # 12k a US$ 4/M + 2k a US$ 20/M
    assert r.modelo == "claude-opus-5-5"
    assert json.loads(r.payload_bruto) == extracoes.nda_completo()


def test_fallback_soma_todas_as_tentativas_cada_uma_no_seu_preco(api, extrator):
    api.resposta |= {
        "model": "claude-opus-4-8",
        "usage": {"input_tokens": 1_000, "output_tokens": 1_000, "iterations": [
            {"type": "message", "model": "claude-opus-5-5", "input_tokens": 1_000,
             "output_tokens": 500, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0},
            {"type": "fallback_message", "model": "claude-opus-4-8", "input_tokens": 1_000,
             "output_tokens": 1_000, "cache_read_input_tokens": 0,
             "cache_creation_input_tokens": 0},
        ]},
    }
    r = extrator.extrair(ndas.nda_completo())
    assert (r.tokens_entrada, r.tokens_saida) == (2_000, 1_500)
    assert r.custo_usd == Decimal("0.004") + Decimal("0.010") + Decimal("0.005") + Decimal("0.025")
    assert r.modelo == "claude-opus-4-8"


# --- falhas ---


@pytest.mark.parametrize("texto", [None, '{"partes": ['], ids=["sem-saida", "no-meio"])
def test_recusa_vira_erro_proprio(api, extrator, texto):
    api.resposta = resposta_da_api(
        texto, stop_reason="refusal",
        stop_details={"type": "refusal", "category": "bio", "explanation": None},
    )
    with pytest.raises(ExtracaoRecusada, match="bio"):
        extrator.extrair(ndas.nda_completo())


def test_resposta_cortada_vira_erro_proprio(api, extrator):
    api.resposta = resposta_da_api('{"partes": [', stop_reason="max_tokens")
    with pytest.raises(RespostaInvalida, match="max_tokens"):
        extrator.extrair(ndas.nda_completo())


def test_erro_de_esquema_nao_vaza_conteudo_do_contrato(api, extrator):
    dados = extracoes.nda_completo()
    dados["partes"][0] |= {"tipo_pessoa": "SEGREDO", "nome_razao_social": 1}
    api.resposta = resposta_da_api(json.dumps(dados))
    with pytest.raises(RespostaInvalida) as erro:
        extrator.extrair(ndas.nda_completo())
    assert "SEGREDO" not in str(erro.value) and "partes.0.tipo_pessoa" in str(erro.value)
    assert erro.value.__cause__ is None


def pdf_com_paginas(n):
    escritor, saida = PdfWriter(), BytesIO()
    for _ in range(n):
        escritor.add_blank_page(100, 100)
    escritor.write(saida)
    return saida.getvalue()


def test_recusa_pdf_grande_demais_sem_chamar_a_api(api, extrator):
    for pdf in (pdf_com_paginas(601), b"%PDF-" + bytes(LIMITE_BYTES)):
        with pytest.raises(PdfGrandeDemais):
            extrator.extrair(pdf)
    with pytest.raises(PdfInvalido):
        extrator.extrair(b"nao e pdf")
    assert api.pedidos == []


def test_limite_de_bytes_considera_o_base64():
    # O limite de 32 MB da API vale para a requisição, e base64 cresce um terço.
    assert LIMITE_BYTES * 4 / 3 < 32_000_000
