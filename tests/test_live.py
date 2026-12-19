"""Chama o modelo de verdade e paga por isso. Rode só de propósito: `pytest -m live`.

Use depois de mudar prompt, esquema ou modelo. São três NDAs: serve de alarme, e não de
medida de precisão.
"""

import pytest

from tests.avaliacao import TETO_USD, extrair_ao_vivo, gasto, problemas

pytestmark = pytest.mark.live


@pytest.mark.parametrize("nome", ["nda_completo", "nda_sem_multa", "nda_ambiguo"])
def test_extracao_real_bate_com_o_gabarito(nome):
    assert problemas(nome, extrair_ao_vivo(nome).extracao) == []


def test_guarda_de_custo():
    assert gasto() < TETO_USD
