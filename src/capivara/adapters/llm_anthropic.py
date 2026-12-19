import base64
from decimal import Decimal

import anthropic
from anthropic.types.beta import BetaMessage
from pydantic import BaseModel

from capivara.llm.provedor import (
    MAX_TOKENS, Limites, Preco, ProvedorIndisponivel, RespostaLlm, custo, motivo_da_falha,
)
from capivara.settings import Settings

MODELO_PADRAO = "claude-opus-5-5"

# https://platform.claude.com/docs/en/about-claude/pricing, conferido em 2026-12-18.
PRECOS: dict[str, Preco] = {
    "claude-opus-5-5": (Decimal(4), Decimal(20)),
    "claude-opus-4-8": (Decimal(5), Decimal(25)),  # pode atender como fallback
    "claude-haiku-5-5": (Decimal("0.10"), Decimal("0.50")),  # até 100 mil tokens de entrada
}


class AnthropicProvider:
    # A API aceita requisições de até 32 MB, e o PDF viaja em base64, um terço maior.
    limites = Limites(bytes=23_000_000, paginas=600)

    def __init__(self, settings: Settings, cliente: anthropic.Anthropic | None = None) -> None:
        self.modelo = settings.llm_modelo or MODELO_PADRAO
        # Em recusa, a API repete o pedido em outro modelo. O Haiku não tem esse recurso.
        self._fallback = {} if self.modelo.startswith("claude-haiku") else {
            "fallbacks": "default", "betas": ["server-side-fallback-2026-07-01"],
        }
        chave = settings.anthropic_api_key
        # Sem chave no .env, o SDK procura outra credencial, como a do `ant auth login`.
        self._cliente = cliente or anthropic.Anthropic(
            api_key=chave.get_secret_value() if chave else None
        )

    def gerar(
        self, pdf: bytes, sistema: str, instrucao: str, esquema: type[BaseModel]
    ) -> RespostaLlm:
        try:
            # `create` e não `parse`: o `parse` valida o JSON antes de devolver a resposta, e
            # uma recusa ou um corte virariam erro de validação, com trechos do contrato.
            resposta = self._cliente.beta.messages.create(
                model=self.modelo,
                max_tokens=MAX_TOKENS,
                system=sistema,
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
                        {"type": "text", "text": instrucao},
                    ],
                }],
                output_config={
                    "effort": "medium",
                    "format": {
                        "type": "json_schema", "schema": anthropic.transform_schema(esquema),
                    },
                },
                **self._fallback,
            )
        except anthropic.APIStatusError as erro:
            if "credit balance" in str(erro):  # vem como 400, sem código próprio
                raise ProvedorIndisponivel("conta da Anthropic sem créditos") from erro
            raise ProvedorIndisponivel(motivo_da_falha(erro.status_code)) from erro
        except anthropic.APIConnectionError as erro:
            raise ProvedorIndisponivel("falha de conexão com a Anthropic") from erro
        return _traduzir(resposta)


def _traduzir(resposta: BetaMessage) -> RespostaLlm:
    # Com fallback, cada tentativa é cobrada no preço do modelo que a executou. A soma é um
    # teto: recusas antes de qualquer saída nem sempre são cobradas, mas entram na conta.
    tentativas = [
        (i.model, i.input_tokens, i.output_tokens)
        for i in resposta.usage.iterations or []
        if i.type in ("message", "fallback_message")
    ] or [(resposta.model, resposta.usage.input_tokens, resposta.usage.output_tokens)]

    fim, motivo = "cortado", str(resposta.stop_reason)
    if resposta.stop_reason == "end_turn":
        fim = "completo"
    elif resposta.stop_reason == "refusal":
        fim = "recusado"
        motivo = (resposta.stop_details and resposta.stop_details.category) or "não informado"
    return RespostaLlm(
        texto="".join(b.text for b in resposta.content if b.type == "text"),
        modelo=resposta.model,
        tokens_entrada=sum(t[1] for t in tentativas),
        tokens_saida=sum(t[2] for t in tentativas),
        custo_usd=sum((custo(PRECOS, *t) for t in tentativas), Decimal(0)),
        fim=fim,
        motivo_fim=motivo,
    )
