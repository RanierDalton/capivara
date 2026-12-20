"""Extração estruturada do NDA: uma chamada só (D20), por qualquer `LlmProvider` (D23).

A exceção é a resposta bloqueada por cópia, que ganha uma segunda tentativa (D37).
"""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from pydantic import ValidationError

from capivara.adapters.llm_anthropic import AnthropicProvider
from capivara.adapters.llm_gemini import GeminiProvider
from capivara.llm.esquema import ExtracaoNDA
from capivara.llm.prompt import CITACOES_CURTAS, INSTRUCAO, SISTEMA
from capivara.llm.provedor import (
    ExtracaoRecusada, FalhaDeExtracao, Limites, LlmProvider, PdfGrandeDemais, RespostaInvalida,
    RespostaLlm, custo_total,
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
    tentativas: int = 1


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
        respostas: list[RespostaLlm] = []
        try:
            return self._extrair(pdf, respostas)
        except FalhaDeExtracao as erro:
            erro.custo_usd = custo_total(respostas)
            raise

    def _extrair(self, pdf: bytes, respostas: list[RespostaLlm]) -> ResultadoExtracao:
        """Guarda cada resposta em `respostas`, para o custo não se perder se algo falhar."""
        respostas.append(self._chamar(pdf, INSTRUCAO))
        if respostas[0].fim == "copia":
            # Repetir o mesmo pedido não adianta: medido em D36.
            respostas.append(self._chamar(pdf, INSTRUCAO + CITACOES_CURTAS))
        r = respostas[-1]
        if r.fim == "copia":
            raise ExtracaoRecusada(
                "o provedor de IA bloqueou a resposta por achá-la parecida demais com texto já "
                "publicado; este contrato precisa ser analisado por uma pessoa"
            )
        if r.fim == "recusado":
            raise ExtracaoRecusada(f"pedido recusado pelo provedor (motivo: {r.motivo_fim})")
        if r.fim == "cortado":
            raise RespostaInvalida(f"resposta incompleta: {r.motivo_fim}")
        return ResultadoExtracao(
            extracao=_validar(r.texto), tokens_entrada=sum(t.tokens_entrada for t in respostas),
            tokens_saida=sum(t.tokens_saida for t in respostas),
            custo_usd=custo_total(respostas), payload_bruto=r.texto,
            modelo=r.modelo, tentativas=len(respostas),
        )

    def _chamar(self, pdf: bytes, instrucao: str) -> RespostaLlm:
        r = self.provedor.gerar(pdf, SISTEMA, instrucao, ExtracaoNDA)
        # Antes de qualquer erro: resposta recusada ou cortada também custa.
        log.info(
            "extração: modelo=%s entrada=%d saida=%d custo_usd=%s fim=%s motivo=%s",
            r.modelo, r.tokens_entrada, r.tokens_saida, r.custo_usd, r.fim, r.motivo_fim,
        )
        return r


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
