"""NDAs de terceiros. O que precisa do texto deles é pulado onde os modelos não foram baixados."""

import re

import httpx
import pytest

from capivara.servicos.texto import extrair_texto
from tests import medicao
from tests.fixtures import modelos_publicos as mp
from tests.gabarito_publicos import CASOS_PUBLICOS


def com_modelo(nome: str) -> str:
    if not mp.disponivel(nome):
        pytest.skip("modelo público não baixado nesta máquina")
    return nome


@pytest.mark.parametrize("nome", CASOS_PUBLICOS)
def test_codigo_nao_acusa_resposta_perfeita(nome):
    # Também prova que cada trecho do gabarito está no documento gerado.
    caso = CASOS_PUBLICOS[com_modelo(nome)]
    itens = medicao.avaliar(caso, medicao.resposta_perfeita(caso), extrair_texto(caso.gerar()))
    assert [i for i in itens if i.resultado != "certo"] == []


@pytest.mark.parametrize("nome", CASOS_PUBLICOS)
def test_contrato_gerado_nao_cita_instituicao_nem_pessoa_do_original(nome):
    texto = extrair_texto(mp.gerar(com_modelo(nome)))
    originais = r"UFG|UNICAMP|UNIVERSIDADE (?:FEDERAL|DE SÃO)|Joinville|Reitora|@|Assinado por"
    assert re.findall(originais, texto, re.IGNORECASE) == []
    assert re.findall(r"X{4}|\[inserir|\.{10,} \[", texto) == []
    cnpjs = set(re.findall(r"\d\d\.\d{3}\.\d{3}/\d{4}-\d\d", texto))
    assert cnpjs <= {"99.888.777/0001-00", "99.777.555/0001-01"}
    assert mp.gerar(nome) == mp.gerar(nome)


# Respostas pedidas antes de D39, quando prazo indeterminado só podia sair como "não consta".
# Some quando estes dois contratos forem medidos de novo.
ANTES_DE_D39 = [
    "publico_pge_sp: prazo_sigilo_meses: erro_silencioso (None, esperado indeterminado)",
    "publico_joinville: vigencia_meses: erro_so_revisao (None, esperado indeterminado)",
    "publico_joinville: prazo_sigilo_meses: erro_silencioso (None, esperado indeterminado)",
]


def test_respostas_reais_gravadas_so_erram_onde_uma_pessoa_confere():
    respostas = [r for f in medicao.PASTA_PUBLICOS.glob("*.json") for r in medicao.gravadas(f)]
    assert len(respostas) >= 4
    for r in respostas:
        com_modelo(r["caso"])
    detalhes = medicao.relatorio(respostas).split("\n\n")[1]
    assert [d.strip() for d in detalhes.splitlines() if "erro_" in d] == [
        *ANTES_DE_D39,
        "publico_unicamp: cláusula vigencia: erro_so_revisao (ambigua, esperado presente)",
        "publico_unicamp: cláusula cessao: erro_so_revisao (ambigua, esperado presente)",
    ]


def test_respostas_gravadas_so_trazem_citacao_curta_de_texto_de_terceiro():
    for arquivo in medicao.PASTA_PUBLICOS.glob("*.json"):
        for r in medicao.gravadas(arquivo):
            assert r["tentativas"] in (1, 2)
            for item in [i for lista in r["resposta"].values() for i in lista]:
                palavras = (item["trecho_fonte"] or "").split()
                assert len(palavras) <= medicao.PALAVRAS, (r["caso"], item)


def servidor(conteudo: bytes) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=conteudo)))


def test_texto_diferente_do_lido_e_recusado(tmp_path, monkeypatch):
    # Se a instituição trocar o modelo, o gabarito deixa de valer.
    monkeypatch.setattr(mp, "MODELOS", tmp_path)
    with pytest.raises(mp.ModeloMudou):
        mp.baixar(servidor(medicao.CASOS["quadro_resumo"].gerar()))
    assert list(tmp_path.iterdir()) == []


def test_modelo_ja_baixado_nao_e_pedido_de_novo(tmp_path, monkeypatch):
    monkeypatch.setattr(mp, "MODELOS", tmp_path)
    for modelo in mp.PUBLICOS.values():
        (tmp_path / modelo.arquivo).write_bytes(b"x")
    mp.baixar(httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("baixou"))))


def test_sem_os_modelos_a_medicao_para_antes_de_pagar(tmp_path, monkeypatch):
    monkeypatch.setattr(mp, "MODELOS", tmp_path)
    monkeypatch.setattr(medicao, "medir", lambda _: pytest.fail("chamou o modelo"))
    with pytest.raises(mp.ModeloAusente):
        medicao.main(["--chamadas", "1", "--casos", "publico_ufg"])


def test_sem_escolher_casos_a_medicao_nao_inclui_os_publicos():
    assert not set(medicao.CASOS) & set(CASOS_PUBLICOS)


def test_texto_de_terceiros_fica_fora_do_git():
    ignorados = (mp.MODELOS.parents[2] / ".gitignore").read_text(encoding="utf-8")
    assert "tests/fixtures/modelos/" in ignorados.splitlines()
