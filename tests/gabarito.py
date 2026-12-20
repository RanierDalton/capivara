"""O formato de uma resposta certa, usado pela medição."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from tests.avaliacao import PJ


@dataclass(frozen=True)
class Esperado:
    """Valores aceitos e, para o teste gratuito, a citação que um modelo perfeito faria."""

    valores: tuple[str | None, ...]
    trecho: str | None = None


def unico(valor: str, trecho: str) -> Esperado:
    return Esperado((valor,), trecho)


NADA = Esperado((None,))


@dataclass(frozen=True)
class Caso:
    gerar: Callable[[], bytes]
    campos: dict[str, Esperado]
    trechos: dict[str, str]  # citação de cada cláusula; a que falta aqui é "ausente"
    ambiguas: frozenset[str] = field(default_factory=frozenset)
    # Outras leituras aceitas, além da esperada, por cláusula.
    discutiveis: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    partes: frozenset[str] = frozenset(PJ)  # documentos; "" é a parte que não traz nenhum
