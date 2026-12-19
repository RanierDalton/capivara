"""As notas didáticas citam o código por arquivo e linha, e isso apodrece a cada mudança."""

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
PASTA = RAIZ / "docs" / "knowledge"
NOTAS = {
    "00-por-que-fatia-vertical.md", "01-configuracao-e-doze-fatores.md",
    "02-modelagem-e-migracao.md", "03-criptografia-envelope.md", "04-pii-hash-e-lgpd.md",
    "05-portas-e-adaptadores.md", "06-grounding-e-alucinacao.md", "07-extracao-estruturada.md",
    "08-integracao-com-api-externa.md", "09-scoring-auditavel.md",
    "10-datas-e-estado-provisorio.md", "11-assincronia-e-maquina-de-estados.md",
    "12-human-in-the-loop-e-auditoria.md", "13-testando-sistema-com-llm.md",
}
SECOES = [
    "O problema concreto", "O conceito", "Como foi aplicado aqui", "Alternativas e por que não",
    "O que o mercado pergunta", "Armadilhas do dia a dia", "Para ir além",
]
REFERENCIA = re.compile(
    r"`((?:(?:src|tests|config|migrations)/[\w./-]+|pyproject\.toml))(?::(\d+))?`")
# "`verificar_ancoragem` (`src/.../ancoragem.py:16`)": a linha precisa conter o nome.
NOME_E_LINHA = re.compile(r"`(\w+)(?:\(\))?` \(`([\w./-]+\.py):(\d+)`\)")
LINK = re.compile(r"\]\(([^)#]+)\)")


def ler(nome: str) -> str:
    return (PASTA / nome).read_text(encoding="utf-8")


def linha(arquivo: str, numero: str) -> str:
    linhas = (RAIZ / arquivo).read_text(encoding="utf-8").splitlines()
    return linhas[int(numero) - 1] if int(numero) <= len(linhas) else ""


def test_todas_as_notas_existem():
    assert {f.name for f in PASTA.glob("*.md")} - {"README.md"} == NOTAS


@pytest.mark.parametrize("nota", sorted(NOTAS))
def test_nota_segue_o_template(nota):
    texto = ler(nota)
    assert re.findall(r"^## (.+)$", texto, re.M) == SECOES
    assert "**Em uma frase:**" in texto


@pytest.mark.parametrize("nota", sorted(NOTAS | {"README.md"}))
def test_referencias_ao_codigo_apontam_para_algo(nota):
    texto = ler(nota)
    quebradas = [
        f"{arquivo}:{numero}" for arquivo, numero in REFERENCIA.findall(texto)
        if not (RAIZ / arquivo).exists() or (numero and not linha(arquivo, numero).strip())
    ]
    quebradas += [f"{nome} em {arquivo}:{numero}"
                  for nome, arquivo, numero in NOME_E_LINHA.findall(texto)
                  if nome.lower() not in linha(arquivo, numero).lower()]
    assert quebradas == []


@pytest.mark.parametrize("nota", sorted(NOTAS))
def test_testes_citados_existem(nota):
    codigo = "".join(f.read_text(encoding="utf-8") for f in (RAIZ / "tests").glob("test_*.py"))
    assert [t for t in re.findall(r"`(test_\w+)`", ler(nota)) if f"def {t}(" not in codigo] == []


@pytest.mark.parametrize("pagina", ["docs/knowledge/README.md", "README.md"])
def test_links_funcionam(pagina):
    arquivo = RAIZ / pagina
    locais = [x for x in LINK.findall(arquivo.read_text(encoding="utf-8")) if "://" not in x]
    assert locais and [x for x in locais if not (arquivo.parent / x).exists()] == []


def test_indice_lista_todas_as_notas():
    assert NOTAS <= set(LINK.findall(ler("README.md")))
