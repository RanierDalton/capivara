"""Extrator e provedores de LLM. Os testes comuns rodam contra os dois provedores."""

import base64
import json
from decimal import Decimal
from io import BytesIO

import httpx2
import pytest
from pydantic import ValidationError
from pypdf import PdfWriter

from capivara.adapters.extrator import ExtratorLlm, criar_provedor
from capivara.adapters.llm_anthropic import AnthropicProvider
from capivara.adapters.llm_gemini import GeminiProvider
from capivara.llm.esquema import ClausulaAvaliada, ExtracaoNDA
from capivara.llm.prompt import CITACOES_CURTAS, INSTRUCAO
from capivara.llm.provedor import (
    ExtracaoRecusada, PdfGrandeDemais, ProvedorIndisponivel, RespostaInvalida,
)
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.conferencia import conferir_valor
from capivara.servicos.texto import PdfInvalido, extrair_texto
from capivara.settings import Settings
from tests.apis_simuladas import ApiAnthropic, ApiGemini
from tests.fixtures import extracoes
from tests.fixtures import gerar_ndas as ndas


@pytest.fixture(params=[ApiAnthropic, ApiGemini], ids=["anthropic", "gemini"])
def api(request):
    return request.param()


@pytest.fixture
def extrator(api):
    return ExtratorLlm(api.provedor())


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


# --- comum aos provedores ---


def test_devolve_extracao_tokens_e_payload(api, extrator):
    r = extrator.extrair(ndas.nda_completo())
    assert len(api.pedidos) == 1
    assert r.extracao.partes[0].documento == "99888777000100"
    assert (r.tokens_entrada, r.tokens_saida) == (12_000, 2_000)
    assert json.loads(r.payload_bruto) == extracoes.nda_completo()


@pytest.mark.parametrize("texto", [None, '{"partes": ['], ids=["sem-saida", "no-meio"])
def test_recusa_vira_erro_proprio(api, extrator, texto):
    categoria = api.recusar(texto)
    with pytest.raises(ExtracaoRecusada, match=categoria):
        extrator.extrair(ndas.nda_completo())


def test_resposta_cortada_vira_erro_proprio(api, extrator):
    api.cortar()
    with pytest.raises(RespostaInvalida, match="(?i)max_tokens"):
        extrator.extrair(ndas.nda_completo())


def test_erro_de_esquema_nao_vaza_conteudo_do_contrato(api, extrator):
    dados = extracoes.nda_completo()
    dados["partes"][0] |= {"tipo_pessoa": "SEGREDO", "nome_razao_social": 1}
    api.responder(json.dumps(dados))
    with pytest.raises(RespostaInvalida) as erro:
        extrator.extrair(ndas.nda_completo())
    assert "SEGREDO" not in str(erro.value) and "partes.0.tipo_pessoa" in str(erro.value)
    assert erro.value.__cause__ is None and erro.value.__context__ is None


@pytest.mark.parametrize("status, mensagem, motivo", [
    (401, "invalid key", "chave"),
    (403, "forbidden", "chave"),
    (429, "slow down", "limite de uso"),
    (500, "boom", "erro 500"),
    (400, "algo no pedido", "erro 400"),
])
def test_falha_da_api_vira_motivo_legivel(api, extrator, status, mensagem, motivo):
    api.falhar(status, mensagem)
    with pytest.raises(ProvedorIndisponivel, match=motivo) as erro:
        extrator.extrair(ndas.nda_completo())
    assert mensagem not in str(erro.value)


def test_sem_rede_vira_motivo_legivel(api, extrator, monkeypatch):
    def cair(self, pedido):
        raise httpx2.ConnectError("sem rede")

    monkeypatch.setattr(type(api), "__call__", cair)
    with pytest.raises(ProvedorIndisponivel, match="conexão"):
        extrator.extrair(ndas.nda_completo())


def pdf_com_paginas(n):
    escritor, saida = PdfWriter(), BytesIO()
    for _ in range(n):
        escritor.add_blank_page(100, 100)
    escritor.write(saida)
    return saida.getvalue()


def test_recusa_pdf_grande_demais_sem_chamar_a_api(api, extrator):
    limites = extrator.provedor.limites
    for pdf in (pdf_com_paginas(limites.paginas + 1), b"%PDF-" + bytes(limites.bytes)):
        with pytest.raises(PdfGrandeDemais):
            extrator.extrair(pdf)
    with pytest.raises(PdfInvalido):
        extrator.extrair(b"nao e pdf")
    assert api.pedidos == []


# --- Anthropic ---


def test_anthropic_monta_a_chamada_certa():
    api, pdf = ApiAnthropic(), ndas.nda_completo()
    ExtratorLlm(api.provedor()).extrair(pdf)
    assert "server-side-fallback-2026-07-01" in api.pedidos[0].headers["anthropic-beta"]
    corpo = api.corpo
    assert corpo["model"] == "claude-opus-5-5" and corpo["fallbacks"] == "default"
    documento, instrucao = corpo["messages"][0]["content"]
    assert documento["type"] == "document" and instrucao["type"] == "text"
    assert base64.b64decode(documento["source"]["data"]) == pdf
    assert "\n" not in documento["source"]["data"]


def test_anthropic_haiku_vai_sem_fallback():
    api = ApiAnthropic()
    ExtratorLlm(api.provedor(llm_modelo="claude-haiku-5-5")).extrair(ndas.nda_completo())
    assert api.corpo["model"] == "claude-haiku-5-5" and "fallbacks" not in api.corpo


def _nos(no):
    if isinstance(no, dict):
        yield no
    filhos = no.values() if isinstance(no, dict) else no if isinstance(no, list) else ()
    for filho in filhos:
        yield from _nos(filho)


def test_anthropic_schema_respeita_os_limites_da_api():
    api = ApiAnthropic()
    ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())
    formato = api.corpo["output_config"]["format"]
    assert formato["type"] == "json_schema"
    nos = list(_nos(formato["schema"]))
    assert sum("anyOf" in no for no in nos) <= 16  # limite documentado de uniões
    objetos = [no for no in nos if no.get("type") == "object"]
    assert len(objetos) == 4
    for no in objetos:
        assert no["additionalProperties"] is False
        assert set(no["required"]) == set(no["properties"])


def test_anthropic_limite_de_bytes_considera_o_base64():
    # O limite de 32 MB da API vale para a requisição, e base64 cresce um terço.
    assert AnthropicProvider.limites.bytes * 4 / 3 < 32_000_000


def test_anthropic_custo():
    r = ExtratorLlm(ApiAnthropic().provedor()).extrair(ndas.nda_completo())
    assert r.custo_usd == Decimal("0.088")  # 12k a US$ 4/M + 2k a US$ 20/M


def test_anthropic_fallback_soma_cada_tentativa_no_seu_preco():
    def tentativa(tipo, modelo, saida):
        return {"type": tipo, "model": modelo, "input_tokens": 1_000, "output_tokens": saida,
                "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}

    api = ApiAnthropic()
    api.resposta |= {
        "model": "claude-opus-4-8",
        "usage": {"input_tokens": 1_000, "output_tokens": 1_000, "iterations": [
            tentativa("message", "claude-opus-5-5", 500),
            tentativa("fallback_message", "claude-opus-4-8", 1_000),
        ]},
    }
    r = ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())
    assert (r.tokens_entrada, r.tokens_saida) == (2_000, 1_500)
    assert r.custo_usd == Decimal("0.004") + Decimal("0.010") + Decimal("0.005") + Decimal("0.025")
    assert r.modelo == "claude-opus-4-8"


def test_anthropic_sem_credito_diz_que_e_credito():
    api = ApiAnthropic()
    api.falhar(400, "Your credit balance is too low to access the Anthropic API.")
    with pytest.raises(ProvedorIndisponivel, match="sem créditos"):
        ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())


# --- Gemini ---


def test_gemini_monta_a_chamada_certa():
    api, pdf = ApiGemini(), ndas.nda_completo()
    ExtratorLlm(api.provedor()).extrair(pdf)
    url = str(api.pedidos[0].url)
    assert "gemini-helium:generateContent" in url
    assert "chave-de-teste" not in url  # na URL, a chave acabaria em log de proxy
    corpo = api.corpo
    documento, instrucao = corpo["contents"][0]["parts"]
    assert documento["inlineData"]["mime_type"] == "application/pdf"
    assert base64.urlsafe_b64decode(
        documento["inlineData"]["data"].replace("+", "-").replace("/", "_")) == pdf
    assert "clausulas" in instrucao["text"]
    config = corpo["generationConfig"]
    assert config["responseMimeType"] == "application/json"
    assert set(config["responseJsonSchema"]["required"]) == {"partes", "campos", "clausulas"}
    assert corpo["systemInstruction"]["parts"][0]["text"]


def test_gemini_custo_inclui_o_raciocinio():
    r = ExtratorLlm(ApiGemini().provedor()).extrair(ndas.nda_completo())
    assert r.custo_usd == Decimal("0.033")  # 12k a US$ 1,50/M + 2k a US$ 7,50/M


def _instrucoes(api):
    return [json.loads(p.content)["contents"][0]["parts"][1]["text"] for p in api.pedidos]


def test_bloqueio_por_copia_tenta_de_novo_com_citacoes_curtas():
    api = ApiGemini()
    api.bloquear_por_copia(1)
    r = ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())
    assert _instrucoes(api) == [INSTRUCAO, INSTRUCAO + CITACOES_CURTAS]
    assert r.tentativas == 2 and r.extracao.partes[0].documento == "99888777000100"
    # A recusa também custa: 4k + 12k de entrada.
    assert (r.tokens_entrada, r.tokens_saida) == (16_000, 2_000)
    assert r.custo_usd == Decimal("0.006") + Decimal("0.033")


def test_bloqueio_por_copia_repetido_para_na_segunda_e_explica():
    api = ApiGemini()
    api.bloquear_por_copia(3)
    with pytest.raises(ExtracaoRecusada, match="parecida demais com texto já publicado") as erro:
        ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())
    assert len(api.pedidos) == 2
    assert erro.value.custo_usd == Decimal("0.012")


def test_falha_na_segunda_tentativa_guarda_o_custo_da_primeira():
    api = ApiGemini()
    api.bloquear_por_copia(1)
    api.responder("{")
    with pytest.raises(RespostaInvalida) as erro:
        ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())
    assert erro.value.custo_usd == Decimal("0.006") + Decimal("0.033")


def test_outras_recusas_nao_sao_repetidas(api, extrator):
    api.recusar('{"partes": [')
    with pytest.raises(ExtracaoRecusada):
        extrator.extrair(ndas.nda_completo())
    assert len(api.pedidos) == 1


def test_gemini_chave_invalida_vem_como_400():
    api = ApiGemini()
    api.falhar(400, "API key not valid. Please pass a valid API key.")
    with pytest.raises(ProvedorIndisponivel, match="chave"):
        ExtratorLlm(api.provedor()).extrair(ndas.nda_completo())


# --- escolha do provedor ---


@pytest.mark.parametrize("nome, classe", [
    ("anthropic", AnthropicProvider), ("gemini", GeminiProvider),
])
def test_provedor_vem_da_configuracao(nome, classe):
    s = Settings(_env_file=None, llm_provider=nome, anthropic_api_key="x", gemini_api_key="x")
    assert isinstance(criar_provedor(s), classe)


def test_provedor_desconhecido_falha_na_configuracao():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_provider="outro")


def test_gemini_sem_chave_falha_ao_construir():
    with pytest.raises(ProvedorIndisponivel, match="GEMINI_API_KEY"):
        criar_provedor(Settings(_env_file=None, llm_provider="gemini", gemini_api_key=None))


def test_modelo_pode_ser_trocado_pela_configuracao():
    s = Settings(_env_file=None, llm_modelo="claude-haiku-5-5", anthropic_api_key="x")
    assert criar_provedor(s).modelo == "claude-haiku-5-5"
