"""Prova, olhando o banco e o bucket por fora, que nada sensível fica legível em repouso.

É o item 6 do "pronto quando". Usa o MinIO real: um fake não provaria nada sobre o bucket.
"""

import re
from dataclasses import replace

import pytest
import sqlalchemy as sa

from capivara.crypto.envelope import decifrar, desembrulhar
from capivara.db.base import Base
from capivara.db.models import CampoExtraido, Parte
from tests.fakes import deps_de_teste
from tests.fixtures import gerar_ndas as ndas
from tests.test_api import cliente_de
from tests.test_blob import blob_store_real, s3, settings_de_teste  # noqa: F401
from tests.test_pipeline import analisar, com_pessoa_fisica, contrato, ler

pytestmark = pytest.mark.integracao

CPF = re.compile(r"(?<![0-9a-f])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![0-9a-f])")


def _linhas(deps):
    with deps.abrir_sessao() as s:
        for tabela in Base.metadata.sorted_tables:
            for linha in s.execute(sa.select(tabela)).mappings():
                yield from ((f"{tabela.name}.{k}", v) for k, v in linha.items())


def binarios(deps) -> list[bytes]:
    return [v for _, v in _linhas(deps) if isinstance(v, bytes)]


def despejo(deps) -> str:
    """Todo o banco como texto. Bytes entram em latin-1, então texto claro neles aparece."""
    return "\n".join(
        v.decode("latin-1") if isinstance(v, bytes) else str(v) for _, v in _linhas(deps))


@pytest.fixture
def analisado(abrir_sessao, blob_store_real):  # noqa: F811
    deps = replace(deps_de_teste(abrir_sessao, com_pessoa_fisica()), blob=blob_store_real)
    return deps, analisar(deps, ndas.nda_pessoa_fisica())


def test_banco_nao_tem_conteudo_do_contrato_em_claro(analisado):
    deps, _ = analisado
    texto = despejo(deps)
    for trecho in ("CONFIDENCIAL", "%PDF", "MARIA", "EXEMPLO DA SILVA", "50000.00", "cinquenta",
                   "trecho_fonte"):
        assert trecho not in texto, trecho
    assert "ACME" in texto or "BETA" in texto  # o despejo enxerga o que está em claro


def test_toda_coluna_binaria_abre_so_com_a_chave_do_contrato(analisado):
    deps, cid = analisado
    c = contrato(deps, cid)
    dek = desembrulhar(c.dek_embrulhada, deps.chaves)
    conteudos = [b for b in binarios(deps) if b != c.dek_embrulhada]
    assert len(conteudos) > 20
    for conteudo in conteudos:
        decifrar(conteudo, dek)  # falharia se algo tivesse sido gravado sem cifrar


def test_nenhum_cpf_completo_no_banco(analisado):
    deps, cid = analisado
    assert any(p.cpf_mascarado for p in ler(deps, Parte, cid))
    textos = [(onde, str(v)) for onde, v in _linhas(deps) if not isinstance(v, bytes)]
    assert [onde for onde, v in textos if CPF.search(v)] == []
    assert CPF.search("123.456.789-09") and CPF.search("12345678909")


def test_objeto_no_bucket_nao_e_pdf_legivel(analisado):
    deps, cid = analisado
    c = contrato(deps, cid)
    bruto = deps.blob.get(c.arquivo_url)
    assert b"%PDF" not in bruto and b"/Type" not in bruto
    assert decifrar(bruto, desembrulhar(c.dek_embrulhada, deps.chaves)).startswith(b"%PDF")


def test_cpf_em_qualquer_texto_livre_sai_mascarado_na_api(abrir_sessao):
    dados = com_pessoa_fisica()
    trecho = "multa devida por CPF 123.456.789-09"
    dados["campos"][6]["trecho_fonte"] = trecho
    dados["clausulas"][0] |= {"trecho_fonte": trecho, "risco_detectado": trecho}
    dados["partes"][0]["papel_contrato"] = trecho
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps, ndas.nda_pessoa_fisica())
    assert any(x.trecho_fonte for x in ler(deps, CampoExtraido, cid))
    with cliente_de(deps) as c:
        r = c.get(f"/contratos/{cid}")
    assert r.text.count("***.***.789-09") >= 5
    assert "123.456" not in r.text and "12345678909" not in r.text
