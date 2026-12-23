"""Contratos com o prazo de retenção vencido: lista e, só com confirmação, expurga (D43).

Uso: `python -m capivara.retencao`
"""

import sqlalchemy as sa

from capivara.db.models import Contrato
from capivara.servicos.expurgo import ArquivoNaoApagado, expurgar
from capivara.servicos.pipeline import Deps, montar_deps
from capivara.settings import get_settings


def vencidos(deps: Deps) -> list[Contrato]:
    """`retencao_ate` é o último dia de guarda: o contrato vence no dia seguinte."""
    with deps.abrir_sessao() as s:
        return list(s.scalars(
            sa.select(Contrato)
            .where(Contrato.retencao_ate < deps.hoje(), Contrato.status != "expurgado")
            .order_by(Contrato.retencao_ate, Contrato.id)
        ))


def main(deps: Deps) -> int:
    contratos = vencidos(deps)
    if not contratos:
        print("Nenhum contrato com o prazo vencido.")
        return 0
    for c in contratos:
        print(f"{c.id}  prazo até {c.retencao_ate:%d/%m/%Y}  {c.status}")
    print(f"\n{len(contratos)} contrato(s) com o prazo vencido. O expurgo não tem volta.")
    try:
        resposta = input('Digite "apagar" para expurgar todos os listados: ')
    except EOFError:  # sem terminal, ninguém confirmou
        resposta = ""
    if resposta.strip().lower() != "apagar":
        print("Nada foi apagado.")
        return 0
    falhas = 0
    for c in contratos:
        try:
            expurgar(c.id, deps)
        except ArquivoNaoApagado:
            falhas += 1
            # O contrato já sai da próxima lista, então o pedido avulso é o caminho.
            print(f"{c.id}: ilegível, mas o arquivo cifrado ficou. Repita com DELETE /contratos/{c.id}")
    print(f"{len(contratos) - falhas} expurgado(s) por completo, {falhas} com arquivo pendente.")
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main(montar_deps(get_settings())))
