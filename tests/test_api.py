"""API HTTP, do upload à consulta. O TestClient roda a tarefa em segundo plano até o fim."""

import tempfile
from uuid import uuid4

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from capivara.db.models import Contrato
from capivara.main import criar_app
from tests.fakes import deps_de_teste
from tests.fixtures import gerar_ndas as ndas
from tests.test_extrator import pdf_com_paginas
from tests.test_pipeline import com_pessoa_fisica

pytestmark = pytest.mark.integracao


def cliente_de(deps) -> TestClient:
    return TestClient(criar_app(deps), base_url="http://localhost")


@pytest.fixture
def cliente(deps):
    with cliente_de(deps) as c:
        yield c


def enviar(cliente, conteudo=None, nome="nda.pdf", **campos):
    return cliente.post(
        "/contratos", files={"arquivo": (nome, conteudo or ndas.nda_completo(), "application/pdf")},
        data={"tipo": "NDA"} | campos,
    )


def nada_persistido(deps) -> bool:
    with deps.abrir_sessao() as s:
        return s.scalar(sa.select(sa.func.count()).select_from(Contrato)) == 0 and deps.blob.vazio()


def test_upload_responde_202_e_o_resultado_aparece_na_consulta(cliente):
    r = enviar(cliente)
    assert r.status_code == 202 and r.json()["status"] == "recebido"
    assert r.headers["location"] == f"/contratos/{r.json()['id']}"
    corpo = cliente.get(r.headers["location"]).json()
    assert corpo["status"] == "aguardando_revisao"
    assert [p["documento"] for p in corpo["partes"]] == ["99888777000100", "99777555000101"]
    assert corpo["partes"][0]["validacao"]["situacao"] == "ativa"
    multa = next(c for c in corpo["campos"] if c["campo"] == "valor_multa")
    assert multa["valor"] == "50000.00" and "cinquenta mil" in multa["trecho_fonte"]
    assert (multa["ancoragem"], multa["conferencia"]) == ("ancorado", "confere")
    assert len(corpo["campos"]) == 8 and len(corpo["clausulas"]) == 9
    assert corpo["alertas"][0]["status"] == "provisorio"
    assert corpo["score"]["faixa"] == "baixo"


def test_mesmo_pdf_responde_200_com_a_analise_existente(deps, cliente):  # D42
    primeiro = enviar(cliente)
    segundo = enviar(cliente, nome="outro-nome.pdf")
    assert segundo.status_code == 200 and segundo.json() == {
        "id": primeiro.json()["id"], "status": "aguardando_revisao", "ja_existia": True}
    assert segundo.headers["location"] == primeiro.headers["location"]
    assert deps.extrator.chamadas == 1 and primeiro.json()["ja_existia"] is False


def test_score_traz_breakdown_e_aviso(cliente):
    local = enviar(cliente).headers["location"]
    score = cliente.get(f"{local}/score").json()
    assert score["risco_composto"] == 6.67
    assert score["penalidades"][0]["pontos"] == 20
    assert score["versao_modelo_score"] == "fase0.2" and len(score["hash_config_score"]) == 64
    assert "não substitui" in score["aviso"]
    assert cliente.get(local).json()["score"] == score


@pytest.mark.parametrize("conteudo", [b"MZ\x90\x00", b"%PDF-", b"%PDF-1.4\n" + b"x" * 500])
def test_arquivo_que_nao_e_pdf_responde_400_sem_persistir(deps, cliente, conteudo):
    # Review Focus 1
    r = enviar(cliente, conteudo)
    assert r.status_code == 400 and r.json()["detail"]
    assert nada_persistido(deps)


def test_pdf_acima_do_limite_responde_413_sem_chamar_o_llm(deps, cliente):
    # Review Focus 2: páginas, bytes do PDF e tamanho da requisição inteira
    limite = deps.limites
    for conteudo in (pdf_com_paginas(limite.paginas + 1), b"%PDF-" + bytes(limite.bytes),
                     b"%PDF-" + bytes(limite.bytes * 10)):
        assert enviar(cliente, conteudo).status_code == 413
    assert nada_persistido(deps) and deps.extrator.chamadas == 0


def test_upload_sem_tamanho_declarado_e_recusado(deps, cliente):
    r = cliente.post("/contratos", content=iter([b"x"]), headers={"content-type": "text/plain"})
    assert r.status_code == 411 and nada_persistido(deps)


def test_upload_grande_nao_passa_pelo_disco_em_claro(abrir_sessao, monkeypatch):
    # O Starlette grava em arquivo temporário o upload acima de 1 MB, antes de cifrarmos.
    from dataclasses import replace

    from capivara.llm.provedor import Limites

    def proibido(*a, **k):
        raise AssertionError("o upload foi gravado em disco")

    monkeypatch.setattr(tempfile, "_mkstemp_inner", proibido)
    monkeypatch.setattr(tempfile, "TemporaryFile", proibido)
    deps = replace(deps_de_teste(abrir_sessao), limites=Limites(5_000_000, 10))
    with cliente_de(deps) as c:
        assert enviar(c, ndas.nda_completo() + b"\n%" + b"x" * 2_000_000).status_code == 202


def test_tipo_desconhecido_responde_422(deps, cliente):
    assert enviar(cliente, tipo="LOCACAO").status_code == 422
    assert nada_persistido(deps)


def test_id_inexistente_responde_404(cliente):
    assert cliente.get(f"/contratos/{uuid4()}").status_code == 404
    assert cliente.get(f"/contratos/{uuid4()}/score").status_code == 404


def test_contrato_com_erro_mostra_o_motivo_e_nao_tem_score(cliente):
    local = enviar(cliente, ndas.pdf_escaneado_sem_texto()).headers["location"]
    corpo = cliente.get(local).json()
    assert corpo["status"] == "erro" and "digitalizado" in corpo["erro_motivo"]
    assert corpo["score"] is None and corpo["partes"] == []
    r = cliente.get(f"{local}/score")
    assert r.status_code == 404 and "erro" in r.json()["detail"]


def test_cpf_sai_mascarado_na_resposta(abrir_sessao):
    with cliente_de(deps_de_teste(abrir_sessao, com_pessoa_fisica())) as c:
        r = c.get(enviar(c, ndas.nda_pessoa_fisica()).headers["location"])
    parte = next(p for p in r.json()["partes"] if p["tipo_pessoa"] == "PF")
    assert parte["documento"] == "***.***.789-09" and parte["nome"] == "MARIA EXEMPLO DA SILVA"
    assert "***.***.789-09" in parte["trecho_fonte"]  # o CPF também aparece dentro do trecho
    assert parte["validacao"]["fonte"] == "algoritmo_local"
    assert "123.456" not in r.text and "12345678909" not in r.text


def test_healthz(cliente):
    assert cliente.get("/healthz").json() == {"status": "ok"}


def test_healthz_acusa_banco_fora(deps):
    from dataclasses import replace

    from sqlalchemy.orm import sessionmaker

    app = criar_app(deps)
    with TestClient(app, base_url="http://localhost") as c:
        fora = sa.create_engine("postgresql+psycopg://x:senha-x@127.0.0.1:1/x")
        app.state.deps = replace(deps, abrir_sessao=sessionmaker(fora))
        r = c.get("/healthz")
    assert r.status_code == 503 and "senha-x" not in r.text


def test_host_estranho_e_recusado(cliente):
    # Sem login na Fase 0, um site qualquer não pode ler a API pelo navegador do usuário.
    assert cliente.get("/healthz", headers={"host": "site.example"}).status_code == 400
