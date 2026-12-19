"""Respostas reais do modelo para os NDAs sintéticos, gravadas por tests/gravar_fixtures.py.

Cada chamada devolve uma cópia nova, para o teste alterar à vontade.
"""

import json
from pathlib import Path
from typing import Any

PASTA = Path(__file__).parent / "gravadas"


def gravacao(nome: str) -> dict[str, Any]:
    return json.loads((PASTA / f"{nome}.json").read_text(encoding="utf-8"))


def nda_completo() -> dict[str, Any]:
    return gravacao("nda_completo")["resposta"]
