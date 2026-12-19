"""Verifica se o trecho citado pelo LLM existe no documento (D5).

Não há limiar de semelhança: paráfrase precisa falhar. `nao_ancorado` não descarta a
informação, só obriga um humano a conferir. Por isso, na dúvida, não ancora.
"""

import re
from typing import Literal

from capivara.servicos.texto import normalizar

# "12" aparece em qualquer contrato; encontrá-lo não prova nada.
TAMANHO_MINIMO = 8


def verificar_ancoragem(trecho: str, gabarito: str) -> Literal["ancorado", "nao_ancorado"]:
    alvo = normalizar(trecho)
    if len(alvo) < TAMANHO_MINIMO:
        return "nao_ancorado"
    # As bordas não podem cortar palavra nem número: "R$ 5.000" não está em "R$ 5.000.000".
    padrao = re.escape(alvo)
    if alvo[0].isalnum():
        padrao = r"(?<!\w)" + padrao
    if alvo[0].isdigit():
        padrao = r"(?<!\d[.,])" + padrao
    if alvo[-1].isalnum():
        padrao += r"(?!\w)"
    if alvo[-1].isdigit():
        padrao += r"(?![.,]\d)"
    return "ancorado" if re.search(padrao, normalizar(gabarito)) else "nao_ancorado"
