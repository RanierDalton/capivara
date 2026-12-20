"""Garante, de graça, que a medição mede: os PDFs têm a dificuldade prometida e a conta fecha."""

import json
from decimal import Decimal

import pytest

from capivara.llm.esquema import ExtracaoNDA
from capivara.llm.provedor import ExtracaoRecusada
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.texto import contar_paginas, extrair_texto
from tests import medicao
from tests.fixtures import ndas_dificeis as nd
from tests.medicao import CASOS, avaliar, relatorio, resposta_perfeita


@pytest.fixture(scope="module")
def textos() -> dict[str, str]:
    return {nome: extrair_texto(caso.gerar()) for nome, caso in CASOS.items()}


def avisos_falsos(nome: str, textos: dict[str, str]) -> set[str]:
    itens = avaliar(CASOS[nome], resposta_perfeita(CASOS[nome]), textos[nome])
    assert {i.resultado for i in itens} <= {"certo", "alarme_falso"}
    return {i.nome for i in itens if i.resultado == "alarme_falso"}


def resultado(nome: str, textos: dict[str, str], mudar) -> dict[str, str]:
    """Avalia a resposta perfeita depois de estragada por `mudar`."""
    dados = resposta_perfeita(CASOS[nome]).model_dump(mode="json")
    mudar(dados)
    itens = avaliar(CASOS[nome], ExtracaoNDA.model_validate(dados), textos[nome])
    return {i.nome: i.resultado for i in itens}


def campo(dados: dict, nome: str) -> dict:
    return next(c for c in dados["campos"] if c["campo"] == nome)


# O que o código acusa mesmo quando o modelo acerta tudo. É a linha de base, sem custo: se uma
# mudança na ancoragem ou na conferência a melhorar, atualize aqui.
@pytest.mark.parametrize(("nome", "esperados"), [
    ("longo", {"valor_multa", "cláusula penalidade"}),  # a quebra de página parte o trecho
    ("duas_colunas", set()),
    ("quadro_resumo", set()),
    ("contraditorio", set()),
    ("redacao_confusa", set()),
])
def test_avisos_falsos_com_resposta_perfeita(nome, esperados, textos):
    assert avisos_falsos(nome, textos) == esperados


def test_ocr_ruim_gera_aviso_e_nao_aprovacao(textos):
    # A imagem está certa e a camada de texto, não: o código precisa desconfiar.
    assert {"valor_multa", "vigencia_inicio", "vigencia_fim"} <= avisos_falsos(
        "escaneado_com_ocr", textos)


def test_documentos_tem_a_dificuldade_prometida(textos):
    assert contar_paginas(nd.longo()) >= 7
    assert "Página 5" in textos["longo"]
    assert verificar_ancoragem(nd.MULTA, textos["longo"]) == "nao_ancorado"
    assert "24 meses" in textos["contraditorio"] and "36 (trinta" in textos["contraditorio"]
    assert "sucessor" not in textos["longo"] and " ceder" not in textos["longo"]


def test_geracao_e_reproduzivel():
    assert nd.escaneado_com_ocr() == nd.escaneado_com_ocr()


def test_erro_critico_com_trecho_certo_e_avisado(textos):
    r = resultado("duas_colunas", textos, lambda d: campo(d, "valor_multa").update(valor="15000.00"))
    assert r["valor_multa"] == "erro_avisado"


def test_isca_com_citacao_verdadeira_passa_em_silencio(textos):
    # O pior caso: 24 meses existe no contrato, só que é o prazo de não contratação.
    def trocar(d):
        campo(d, "prazo_sigilo_meses").update(
            valor="24", trecho_fonte="nos 24 (vinte e quatro) meses seguintes")
    assert resultado("duas_colunas", textos, trocar)["prazo_sigilo_meses"] == "erro_silencioso"


def test_isca_em_campo_critico_depende_da_pessoa(textos):
    def trocar(d):
        campo(d, "valor_multa").update(valor="15000.00", trecho_fonte="limite de R$ 15.000,00")
    assert resultado("duas_colunas", textos, trocar)["valor_multa"] == "erro_so_revisao"


def test_parte_a_mais_repetida_ou_faltando_e_erro(textos):
    def representante(d):
        d["partes"].append(d["partes"][0] | {
            "documento": "12345678909", "trecho_fonte": "CPF sob o nº 123.456.789-09"})
    assert resultado("longo", textos, representante)["parte 12345678909"] == "erro_silencioso"
    assert resultado("longo", textos, lambda d: d["partes"].append(d["partes"][0]))[
        "parte 99888777000100"] == "erro_silencioso"
    assert resultado("longo", textos, lambda d: d["partes"].pop())[
        "parte 99777555000101"] == "erro_silencioso"


def test_contradicao_nao_notada_e_erro(textos):
    def aceitar(d):
        next(c for c in d["clausulas"] if c["clausula_tipo"] == "vigencia")["presente"] = "presente"
    assert resultado("contraditorio", textos, aceitar)["cláusula vigencia"] == "erro_silencioso"


def test_relatorio_soma_todos_os_itens():
    respostas = [{"caso": n, "resposta": resposta_perfeita(c).model_dump(mode="json")}
                 for n, c in CASOS.items()]
    assert "0 de 114  errado, e ninguém" in relatorio(respostas)


def test_clausula_dada_como_ambigua_por_engano_iria_para_revisao():  # D33.1
    caso = medicao.CASOS["longo"]
    resposta = medicao.resposta_perfeita(caso)
    devolucao = next(c for c in resposta.clausulas if c.clausula_tipo == "devolucao")
    devolucao.presente = "ambigua"
    itens = medicao.avaliar(caso, resposta, extrair_texto(caso.gerar()))
    assert {i.resultado for i in itens if i.nome == "cláusula devolucao"} == {"erro_so_revisao"}


class ExtratorCaro:
    def __init__(self, *_):
        self.chamadas = 0

    def extrair(self, pdf):
        from types import SimpleNamespace
        self.chamadas += 1
        if self.chamadas == 2:
            raise RuntimeError("fora do ar")
        return SimpleNamespace(modelo="m", custo_usd=Decimal("1.00"), payload_bruto="{}",
                               tentativas=1)


def test_medicao_para_no_teto_e_guarda_o_que_pagou(monkeypatch):
    extrator = ExtratorCaro()
    monkeypatch.setattr(medicao, "ExtratorLlm", lambda _: extrator)
    monkeypatch.setattr(medicao, "criar_provedor", lambda _: None)
    respostas, falhas, _ = medicao.medir(["quadro_resumo"] * 9)
    assert extrator.chamadas == 3 and len(respostas) == 2
    assert "fora do ar" in falhas[0] and "teto" in falhas[1]


def test_gasto_com_falha_tambem_conta_para_o_teto(monkeypatch):
    class SempreFalha:
        chamadas = 0

        def extrair(self, pdf):
            self.chamadas += 1
            erro = ExtracaoRecusada("bloqueada")
            erro.custo_usd = Decimal("0.60")
            raise erro

    extrator = SempreFalha()
    monkeypatch.setattr(medicao, "ExtratorLlm", lambda _: extrator)
    monkeypatch.setattr(medicao, "criar_provedor", lambda _: None)
    respostas, falhas, perdido = medicao.medir(["quadro_resumo"] * 9)
    assert (extrator.chamadas, respostas, perdido) == (3, [], Decimal("1.80"))
    assert "teto" in falhas[-1]


def test_casos_publicos_e_ficticios_nao_se_misturam(monkeypatch):
    monkeypatch.setattr(medicao, "medir", lambda _: pytest.fail("chamou o modelo"))
    with pytest.raises(SystemExit):
        medicao.main(["--chamadas", "2", "--casos", "longo", "publico_ufg"])


def test_citacao_encurtada_mantem_o_veredito_do_codigo():
    texto = "O prazo de vigência deste acordo será de 24 (vinte e quatro) meses, a contar da data"
    inventada = texto.replace("será de", "é de")
    resposta = medicao.encurtar_citacoes({"campos": [
        {"campo": "vigencia_meses", "valor": "24", "trecho_fonte": texto},
        {"campo": "vigencia_meses", "valor": "24", "trecho_fonte": inventada},
        {"campo": "valor_multa", "valor": None, "trecho_fonte": None},
    ]}, texto)
    certa, errada, vazia = (c["trecho_fonte"] for c in resposta["campos"])
    assert certa in texto and "24" in certa and len(certa.split()) == medicao.PALAVRAS
    assert "é de" in errada and len(errada.split()) == medicao.PALAVRAS
    assert vazia is None


def test_citacao_que_nao_da_para_encurtar_e_omitida_e_continua_acusada():
    # O erro está na primeira palavra e o número na nona: nenhum pedaço de 8 traz os dois.
    texto = "O prazo de vigência deste acordo será de 24 (vinte e quatro) meses, a contar da data"
    inventada = texto.replace("O prazo", "Um prazo")
    [campo] = medicao.encurtar_citacoes({"campos": [
        {"campo": "vigencia_meses", "valor": "24", "trecho_fonte": inventada}]}, texto)["campos"]
    assert campo["trecho_fonte"] == medicao.OMITIDA
    assert len(medicao.OMITIDA.split()) <= medicao.PALAVRAS
    assert medicao.verificar_ancoragem(medicao.OMITIDA, texto) == "nao_ancorado"


@pytest.mark.parametrize("argumentos", [[], ["--chamadas", "0"], ["--chamadas", "19"]])
def test_sem_pedido_explicito_nao_chama_o_modelo(argumentos, monkeypatch):
    monkeypatch.setattr(medicao, "medir", lambda _: pytest.fail("chamou o modelo"))
    with pytest.raises(SystemExit):
        medicao.main(argumentos)


def test_recalcular_nao_chama_o_modelo(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(medicao, "medir", lambda _: pytest.fail("chamou o modelo"))
    arquivo = tmp_path / "m.json"
    arquivo.write_text(json.dumps({"respostas": [
        {"caso": "quadro_resumo",
         "resposta": resposta_perfeita(CASOS["quadro_resumo"]).model_dump(mode="json")}
    ]}), encoding="utf-8")
    assert medicao.main(["--recalcular", str(arquivo)]) == 0
    assert "19 de 19  certo" in capsys.readouterr().out


def test_respostas_reais_gravadas_nao_tem_erro():
    """Refaz a conta da última medição paga. Mudança no código que a piore aparece aqui."""
    respostas = [r for f in medicao.PASTA.glob("*.json") for r in medicao.gravadas(f)]
    texto = relatorio(respostas)
    assert len(respostas) >= 10
    assert "erro_" not in texto.split("\n\n")[1]
