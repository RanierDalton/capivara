"""Prazo de retenção: gravado no envio, e o expurgo só com confirmação (D43)."""

from dataclasses import replace
from datetime import date

import pytest
from pydantic import ValidationError

from capivara.retencao import main
from capivara.settings import Settings
from tests.test_pipeline import analisar, contrato


def responder(monkeypatch, texto):
    monkeypatch.setattr("builtins.input", lambda _: texto)


@pytest.fixture
def em_18_de_dezembro(deps):
    """Prazo de 10 dias a partir de 2026-12-18: o último dia de guarda é 28."""
    return replace(deps, retencao_dias=10)


@pytest.mark.integracao
def test_envio_grava_o_prazo(deps, em_18_de_dezembro):
    com = contrato(deps, analisar(em_18_de_dezembro))
    assert com.retencao_ate == date(2026, 12, 28)
    assert contrato(deps, analisar(deps)).retencao_ate is None  # sem prazo configurado


@pytest.mark.integracao
def test_so_expurga_o_vencido_e_com_confirmacao(deps, em_18_de_dezembro, monkeypatch, capsys):
    vencido, sem_prazo = analisar(em_18_de_dezembro), analisar(deps)
    no_prazo = analisar(replace(deps, retencao_dias=11))

    def nao_pergunta(_):
        raise AssertionError("não havia nada a confirmar")

    monkeypatch.setattr("builtins.input", nao_pergunta)
    assert main(replace(deps, hoje=lambda: date(2026, 12, 28))) == 0  # último dia ainda guarda

    dia_29 = replace(deps, hoje=lambda: date(2026, 12, 29))
    for recusa in ("", "sim"):
        responder(monkeypatch, recusa)
        assert main(dia_29) == 0
        assert contrato(deps, vencido).status == "aguardando_revisao"

    def sem_terminal(_):
        raise EOFError

    monkeypatch.setattr("builtins.input", sem_terminal)
    assert main(dia_29) == 0 and contrato(deps, vencido).status == "aguardando_revisao"

    capsys.readouterr()
    responder(monkeypatch, "apagar")
    assert main(dia_29) == 0
    saida = capsys.readouterr().out
    assert str(vencido) in saida and str(no_prazo) not in saida and str(sem_prazo) not in saida
    assert contrato(deps, vencido).dek_embrulhada is None
    assert {contrato(deps, c).status for c in (no_prazo, sem_prazo)} == {"aguardando_revisao"}
    assert main(dia_29) == 0 and "Nenhum contrato" in capsys.readouterr().out


@pytest.mark.integracao
def test_falha_num_arquivo_nao_interrompe_os_outros(deps, em_18_de_dezembro, monkeypatch, capsys):
    cids = [analisar(em_18_de_dezembro) for _ in range(2)]
    apagar = deps.blob.delete
    chamadas = []

    def falha_no_primeiro(chave):
        chamadas.append(chave)
        if len(chamadas) == 1:
            raise ConnectionError
        apagar(chave)

    monkeypatch.setattr(deps.blob, "delete", falha_no_primeiro)
    responder(monkeypatch, "apagar")
    assert main(replace(deps, hoje=lambda: date(2027, 1, 1))) == 1
    assert "DELETE /contratos/" in capsys.readouterr().out
    assert {contrato(deps, c).status for c in cids} == {"expurgado"} and len(chamadas) == 2


def test_prazo_e_opcional_e_positivo(monkeypatch):
    monkeypatch.setenv("RETENCAO_DIAS", "")
    assert Settings(_env_file=None).retencao_dias is None
    monkeypatch.setenv("RETENCAO_DIAS", "0")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
