"""Rotas que a tela usa, e os cuidados com o que ela mostra. Cliques: test_tela_no_navegador."""

import re
from pathlib import Path
from uuid import uuid4

import pytest

from capivara import main
from tests.fakes import deps_de_teste
from tests.fixtures import gerar_ndas as ndas
from tests.test_api import cliente_de, enviar
from tests.test_pipeline import com_pessoa_fisica

TELA = Path(main.__file__).parent / "tela"


@pytest.fixture
def cliente(deps):
    with cliente_de(deps) as c:
        yield c


@pytest.mark.integracao
def test_pdf_original_volta_igual_e_sem_ficar_em_cache(deps, cliente):
    local = enviar(cliente).headers["location"]
    r = cliente.get(f"{local}/arquivo")
    assert r.status_code == 200 and r.content == ndas.nda_completo()
    assert r.headers["content-type"] == "application/pdf"
    # Sem isto, o navegador guardaria em disco, em claro, o que o servidor cifra.
    assert r.headers["cache-control"] == "no-store"
    assert cliente.get(local).headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'self'" in r.headers["content-security-policy"]


@pytest.mark.integracao
def test_pdf_expurgado_ou_inexistente_nao_e_entregue(cliente):
    local = enviar(cliente).headers["location"]
    assert cliente.delete(local).status_code == 204
    assert cliente.get(f"{local}/arquivo").status_code == 410
    assert cliente.get(f"/contratos/{uuid4()}/arquivo").status_code == 404


@pytest.mark.integracao
def test_arquivo_sumido_do_storage_responde_503(deps, cliente):
    local = enviar(cliente).headers["location"]
    deps.blob._objetos.clear()
    assert cliente.get(f"{local}/arquivo").status_code == 503


@pytest.mark.integracao
def test_lista_traz_os_mais_novos_primeiro_com_o_score_atual(cliente):
    assert cliente.get("/contratos").json() == []
    a, b = (enviar(cliente, ndas.outro_envio()).json()["id"] for _ in range(2))
    com_erro = enviar(cliente, ndas.pdf_escaneado_sem_texto()).json()["id"]
    detalhe = cliente.get(f"/contratos/{a}").json()
    revisao = {"itens": [
        {"objeto_tipo": "campo", "objeto_id": x["id"], "veredito": "confirmado"}
        if x["campo"] != "multa_tem_teto" else
        {"objeto_tipo": "campo", "objeto_id": x["id"], "veredito": "corrigido",
         "valor_novo": "false"}
        for x in detalhe["campos"]
    ]}
    novo = cliente.post(f"/contratos/{a}/revisao", json=revisao).json()["score"]["risco_composto"]
    lista = cliente.get("/contratos").json()
    assert [x["id"] for x in lista] == [com_erro, b, a]
    assert [x["status"] for x in lista] == ["erro", "aguardando_revisao", "concluido"]
    assert lista[0]["partes"] == [] and lista[0]["risco_composto"] is None
    assert lista[2]["partes"] == ["ACME TECNOLOGIA LTDA", "BETA SERVIÇOS S.A."]
    assert lista[2]["risco_composto"] == novo != lista[1]["risco_composto"]


@pytest.mark.integracao
def test_lista_nao_mostra_nome_de_pessoa_fisica(abrir_sessao):
    with cliente_de(deps_de_teste(abrir_sessao, com_pessoa_fisica())) as c:
        enviar(c)
        r = c.get("/contratos")
        assert "Pessoa física" in r.json()[0]["partes"]
        assert "MARIA" not in r.text and "123.456" not in r.text


@pytest.mark.integracao
def test_tela_abre_pela_raiz_com_politica_restrita(cliente):
    r = cliente.get("/")
    assert r.status_code == 200 and "<title>Capivara" in r.text
    politica = r.headers["content-security-policy"]
    assert "default-src 'none'" in politica and "unsafe" not in politica
    assert "http" not in politica  # nada vem de fora
    for arquivo in re.findall(r'(?:src|href)="(/tela/[^"]+)"', r.text):
        assert cliente.get(arquivo).status_code == 200


def test_tela_nunca_monta_html_com_texto_do_contrato():
    # O contrato vem de terceiros: um <script> na citação tem de aparecer como texto.
    codigo = (TELA / "app.js").read_text(encoding="utf-8")
    proibidos = r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(|localStorage"
    assert re.findall(proibidos, codigo) == []
    pagina = (TELA / "index.html").read_text(encoding="utf-8")
    assert "http" not in pagina and "style=" not in pagina


def test_tela_conhece_todos_os_campos_clausulas_e_motivos():
    from typing import get_args

    from capivara.llm.esquema import TipoCampo, TipoClausula
    from capivara.servicos.revisao import Motivo

    codigo = (TELA / "app.js").read_text(encoding="utf-8")
    nomes = [*TipoCampo, *TipoClausula, *get_args(Motivo)]
    assert [n for n in nomes if not re.search(rf"\b{n}: ", codigo)] == []
