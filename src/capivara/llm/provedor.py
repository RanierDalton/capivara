"""A estratégia de LLM: o que o extrator espera de qualquer provedor.

Prompt, esquema, validação e limites são comuns e ficam no extrator. Cada provedor só
traduz a chamada e a resposta da própria API.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel

MAX_TOKENS = 16_000  # inclui o raciocínio do modelo, não só o JSON

# US$ por milhão de tokens: (entrada, saída).
Preco = tuple[Decimal, Decimal]
PRECO_DESCONHECIDO: Preco = (Decimal(10), Decimal(50))  # para cima: a guarda não pode subestimar


class PdfGrandeDemais(Exception):
    """O PDF passa do que o provedor aceita."""


class FalhaDeExtracao(Exception):
    """Não houve extração utilizável. A mensagem nunca traz conteúdo do contrato."""

    custo_usd = Decimal(0)  # o que já tinha sido gasto quando falhou


class ExtracaoRecusada(FalhaDeExtracao):
    """Os filtros de segurança do provedor recusaram o pedido ou a resposta."""


class RespostaInvalida(FalhaDeExtracao):
    """Resposta cortada ou fora do esquema."""


class ProvedorIndisponivel(FalhaDeExtracao):
    """A chamada não foi atendida: chave, crédito, limite de uso, rede ou erro do serviço."""


@dataclass(frozen=True)
class Limites:
    bytes: int
    paginas: int


@dataclass(frozen=True)
class RespostaLlm:
    texto: str
    modelo: str  # o que de fato respondeu, que pode não ser o pedido
    tokens_entrada: int
    tokens_saida: int
    custo_usd: Decimal  # a preço de tabela, mesmo em camada gratuita
    # "copia": bloqueada por repetir texto que o provedor reconhece como publicado.
    fim: Literal["completo", "recusado", "copia", "cortado"]
    motivo_fim: str


class LlmProvider(Protocol):
    modelo: str
    limites: Limites

    def gerar(
        self, pdf: bytes, sistema: str, instrucao: str, esquema: type[BaseModel]
    ) -> RespostaLlm:
        """Faz uma chamada. Falha da API sai sempre como `ProvedorIndisponivel`."""
        ...


def custo_total(respostas: Sequence[RespostaLlm]) -> Decimal:
    return sum((r.custo_usd for r in respostas), Decimal(0))


def custo(precos: dict[str, Preco], modelo: str, entrada: int, saida: int) -> Decimal:
    # Prefixo mais longo primeiro: o ID devolvido pode vir com sufixo de versão.
    conhecidos = sorted((m for m in precos if modelo.startswith(m)), key=len, reverse=True)
    preco = precos[conhecidos[0]] if conhecidos else PRECO_DESCONHECIDO
    return (entrada * preco[0] + saida * preco[1]) / 1_000_000


def motivo_da_falha(status: int | None) -> str:
    """Texto seguro para guardar no contrato: a mensagem original da API não entra."""
    match status:
        case 401 | 403:
            return "chave de API inválida ou sem permissão"
        case 429:
            return "limite de uso atingido; tente de novo mais tarde"
        case _:
            return f"o provedor respondeu com erro {status}"
