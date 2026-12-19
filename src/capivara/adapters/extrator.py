"""Extração estruturada do NDA pelo Claude: uma chamada só, por D20."""

import base64
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

import anthropic
from anthropic.types.beta import BetaMessage
from pydantic import ValidationError

from capivara.llm.esquema import ExtracaoNDA
from capivara.llm.prompt import INSTRUCAO, SISTEMA
from capivara.servicos.texto import contar_paginas
from capivara.settings import Settings

log = logging.getLogger(__name__)

MODELO = "claude-opus-5-5"
MAX_TOKENS = 16_000  # inclui o raciocínio do modelo, não só o JSON

# A API aceita requisições de até 32 MB, e o PDF viaja em base64, um terço maior.
LIMITE_BYTES = 23_000_000
LIMITE_PAGINAS = 600

# US$ por milhão de tokens (entrada, saída). O segundo modelo pode atender como fallback.
# https://platform.claude.com/docs/en/about-claude/pricing, conferido em 2026-12-18.
PRECOS = {
    "claude-opus-5-5": (Decimal(4), Decimal(20)),
    "claude-opus-4-8": (Decimal(5), Decimal(25)),
}
PRECO_DESCONHECIDO = (Decimal(10), Decimal(50))  # para cima: a guarda de custo não pode subestimar


class PdfGrandeDemais(Exception):
    """O PDF passa do que a API aceita."""


class FalhaDeExtracao(Exception):
    """O modelo não entregou uma extração utilizável."""


class ExtracaoRecusada(FalhaDeExtracao):
    """Os classificadores de segurança recusaram o pedido, inclusive no fallback."""


class RespostaInvalida(FalhaDeExtracao):
    """Resposta cortada ou fora do esquema. A mensagem nunca traz conteúdo do contrato."""


@dataclass(frozen=True)
class ResultadoExtracao:
    extracao: ExtracaoNDA
    tokens_entrada: int
    tokens_saida: int
    custo_usd: Decimal
    payload_bruto: str
    modelo: str


class Extrator(Protocol):
    def extrair(self, pdf: bytes) -> ResultadoExtracao: ...


def verificar_limites(pdf: bytes) -> None:
    if len(pdf) > LIMITE_BYTES:
        raise PdfGrandeDemais(f"o PDF tem mais de {LIMITE_BYTES // 1_000_000} MB")
    if contar_paginas(pdf) > LIMITE_PAGINAS:
        raise PdfGrandeDemais(f"o PDF tem mais de {LIMITE_PAGINAS} páginas")


class ExtratorAnthropic:
    def __init__(self, settings: Settings, cliente: anthropic.Anthropic | None = None) -> None:
        chave = settings.anthropic_api_key
        # Sem chave no .env, o SDK procura outra credencial, como a do `ant auth login`.
        self._cliente = cliente or anthropic.Anthropic(
            api_key=chave.get_secret_value() if chave else None
        )

    def extrair(self, pdf: bytes) -> ResultadoExtracao:
        verificar_limites(pdf)
        # `create` e não `parse`: o `parse` valida o JSON antes de devolver a resposta, e uma
        # recusa ou um corte virariam erro de validação, com trechos do contrato na mensagem.
        resposta = self._cliente.beta.messages.create(
            model=MODELO,
            max_tokens=MAX_TOKENS,
            system=SISTEMA,
            messages=[{
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {
                            "type": "base64",
                            "media_type": "application/pdf",
                            "data": base64.standard_b64encode(pdf).decode("ascii"),
                        },
                    },
                    {"type": "text", "text": INSTRUCAO},
                ],
            }],
            output_config={
                "effort": "medium",
                "format": {
                    "type": "json_schema", "schema": anthropic.transform_schema(ExtracaoNDA),
                },
            },
            fallbacks="default",
            betas=["server-side-fallback-2026-07-01"],
        )
        entrada, saida, custo = _consumo(resposta)
        log.info(
            "extração: modelo=%s entrada=%d saida=%d custo_usd=%s fim=%s",
            resposta.model, entrada, saida, custo, resposta.stop_reason,
        )
        payload = _texto(resposta)
        return ResultadoExtracao(
            extracao=_validar(payload), tokens_entrada=entrada, tokens_saida=saida,
            custo_usd=custo, payload_bruto=payload, modelo=resposta.model,
        )


def _texto(resposta: BetaMessage) -> str:
    if resposta.stop_reason == "refusal":
        categoria = resposta.stop_details.category if resposta.stop_details else None
        raise ExtracaoRecusada(f"pedido recusado (categoria: {categoria or 'não informada'})")
    if resposta.stop_reason != "end_turn":
        raise RespostaInvalida(f"resposta incompleta: {resposta.stop_reason}")
    return "".join(bloco.text for bloco in resposta.content if bloco.type == "text")


def _validar(payload: str) -> ExtracaoNDA:
    try:
        return ExtracaoNDA.model_validate_json(payload)
    except ValidationError as erro:
        # O texto original do erro inclui os valores recebidos, que são do contrato.
        locais = sorted({
            ".".join(str(p) for p in e["loc"]) or "estrutura"
            for e in erro.errors(include_input=False, include_context=False)
        })
    raise RespostaInvalida(f"resposta fora do esquema em: {', '.join(locais)}")


def _consumo(resposta: BetaMessage) -> tuple[int, int, Decimal]:
    """Soma todas as tentativas, cada uma no preço do modelo que a executou.

    É um teto: recusas antes de qualquer saída nem sempre são cobradas, mas entram na conta.
    """
    tentativas = [
        (i.model, i.input_tokens, i.output_tokens)
        for i in resposta.usage.iterations or []
        if i.type in ("message", "fallback_message")
    ] or [(resposta.model, resposta.usage.input_tokens, resposta.usage.output_tokens)]
    custo = Decimal(0)
    for modelo, entrada, saida in tentativas:
        # O ID devolvido pode vir com sufixo de versão.
        preco = next((p for m, p in PRECOS.items() if modelo.startswith(m)), PRECO_DESCONHECIDO)
        custo += (entrada * preco[0] + saida * preco[1]) / 1_000_000
    return sum(t[1] for t in tentativas), sum(t[2] for t in tentativas), custo
