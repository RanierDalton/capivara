"""Extração estruturada do NDA: uma chamada só (D20), por qualquer `LlmProvider` (D23)."""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from pydantic import ValidationError

from capivara.adapters.llm_anthropic import AnthropicProvider
from capivara.adapters.llm_gemini import GeminiProvider
from capivara.llm.esquema import ExtracaoNDA
from capivara.llm.prompt import INSTRUCAO, SISTEMA
from capivara.llm.provedor import (
    ExtracaoRecusada, Limites, LlmProvider, PdfGrandeDemais, RespostaInvalida,
)
from capivara.servicos.texto import contar_paginas
from capivara.settings import Settings

log = logging.getLogger(__name__)

PROVEDORES = {"anthropic": AnthropicProvider, "gemini": GeminiProvider}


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


def criar_provedor(settings: Settings) -> LlmProvider:
    return PROVEDORES[settings.llm_provider](settings)


def verificar_limites(pdf: bytes, limites: Limites) -> None:
    if len(pdf) > limites.bytes:
        raise PdfGrandeDemais(f"o PDF tem mais de {limites.bytes // 1_000_000} MB")
    if contar_paginas(pdf) > limites.paginas:
        raise PdfGrandeDemais(f"o PDF tem mais de {limites.paginas} páginas")


class ExtratorLlm:
    def __init__(self, provedor: LlmProvider) -> None:
        self.provedor = provedor

    def extrair(self, pdf: bytes) -> ResultadoExtracao:
        verificar_limites(pdf, self.provedor.limites)
        r = self.provedor.gerar(pdf, SISTEMA, INSTRUCAO, ExtracaoNDA)
        # Antes de qualquer erro: resposta recusada ou cortada também custa.
        log.info(
            "extração: modelo=%s entrada=%d saida=%d custo_usd=%s fim=%s motivo=%s",
            r.modelo, r.tokens_entrada, r.tokens_saida, r.custo_usd, r.fim, r.motivo_fim,
        )
        if r.fim == "recusado":
            raise ExtracaoRecusada(f"pedido recusado pelo provedor (motivo: {r.motivo_fim})")
        if r.fim == "cortado":
            raise RespostaInvalida(f"resposta incompleta: {r.motivo_fim}")
        return ResultadoExtracao(
            extracao=_validar(r.texto), tokens_entrada=r.tokens_entrada,
            tokens_saida=r.tokens_saida, custo_usd=r.custo_usd, payload_bruto=r.texto,
            modelo=r.modelo,
        )


def _validar(payload: str) -> ExtracaoNDA:
    try:
        return ExtracaoNDA.model_validate_json(payload)
    except ValidationError as erro:
        # O texto original do erro inclui os valores recebidos, que são do contrato.
        locais = sorted({
            ".".join(str(p) for p in e["loc"]) or "estrutura"
            for e in erro.errors(include_input=False, include_context=False)
        })
    # Fora do `except`, para o erro original não seguir encadeado até o log.
    raise RespostaInvalida(f"resposta fora do esquema em: {', '.join(locais)}")
