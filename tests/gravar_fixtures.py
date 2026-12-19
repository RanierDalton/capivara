"""Grava respostas reais do modelo em tests/fixtures/gravadas. CUSTA DINHEIRO.

    uv run python -m tests.gravar_fixtures nda_completo nda_sem_multa

No máximo três NDAs por execução. Só grava resposta que bate com o gabarito: a fixture serve
para testar o código em volta, e uma resposta ruim é achado para o prompt.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from tests.avaliacao import (
    CASOS, MAX_CHAMADAS, extrair_ao_vivo, gasto, problemas, versao_do_pedido,
)

PASTA = Path(__file__).parent / "fixtures" / "gravadas"


def main(nomes: list[str]) -> int:
    if not 1 <= len(nomes) <= MAX_CHAMADAS or not set(nomes) <= set(CASOS):
        print(f"informe de 1 a {MAX_CHAMADAS} nomes entre: {', '.join(CASOS)}")
        return 2
    falhou = False
    PASTA.mkdir(exist_ok=True)
    for nome in nomes:
        r = extrair_ao_vivo(nome)
        if achados := problemas(nome, r.extracao):
            falhou = True
            print(f"{nome}: NÃO gravado\n  " + "\n  ".join(achados))
            continue
        gravacao = {
            "modelo": r.modelo, "gravado_em": datetime.now(UTC).date().isoformat(),
            "versao_do_pedido": versao_do_pedido(), "resposta": json.loads(r.payload_bruto),
        }
        (PASTA / f"{nome}.json").write_text(
            json.dumps(gravacao, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n",
        )
        print(f"{nome}: gravado ({r.modelo}, US$ {r.custo_usd})")
    print(f"total: US$ {gasto()}")
    return int(falhou)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
