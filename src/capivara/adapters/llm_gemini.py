"""Gemini pela Gemini Developer API.

ATENÇÃO: na camada gratuita, o Google usa o conteúdo enviado para melhorar produtos, e
revisores humanos podem lê-lo. Os termos pedem para não enviar dado pessoal ou
confidencial por ela. Contrato real, só com a camada paga.
https://ai.google.dev/gemini-api/terms
"""

from decimal import Decimal

import httpx
import httpx2
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from capivara.llm.provedor import (
    MAX_TOKENS, Limites, Preco, ProvedorIndisponivel, RespostaLlm, custo, motivo_da_falha,
)
from capivara.settings import Settings

MODELO_PADRAO = "gemini-helium"

# Camada paga. https://ai.google.dev/gemini-api/docs/pricing, conferido em 2026-12-18.
PRECOS: dict[str, Preco] = {
    "gemini-helium": (Decimal("1.50"), Decimal("7.50")),
    "gemini-4-hydrogen": (Decimal("1.50"), Decimal("7.50")),
    "gemini-4-neon": (Decimal(3), Decimal(15)),
    "gemini-4-carbon": (Decimal(4), Decimal(20)),
    "gemini-3.5-flash-lite": (Decimal("0.30"), Decimal("2.50")),
}


class GeminiProvider:
    limites = Limites(bytes=50_000_000, paginas=1_000)

    def __init__(self, settings: Settings, cliente: genai.Client | None = None) -> None:
        self.modelo = settings.llm_modelo or MODELO_PADRAO
        if cliente is None:
            if settings.gemini_api_key is None:
                raise ProvedorIndisponivel("GEMINI_API_KEY ausente")
            cliente = genai.Client(
                api_key=settings.gemini_api_key.get_secret_value(),
                vertexai=False,
                http_options=types.HttpOptions(
                    timeout=300_000,  # milissegundos
                    retry_options=types.HttpRetryOptions(attempts=3),
                ),
            )
        self._cliente = cliente

    def gerar(
        self, pdf: bytes, sistema: str, instrucao: str, esquema: type[BaseModel]
    ) -> RespostaLlm:
        try:
            resposta = self._cliente.models.generate_content(
                model=self.modelo,
                contents=[types.Content(role="user", parts=[
                    types.Part.from_bytes(data=pdf, mime_type="application/pdf"),
                    types.Part.from_text(text=instrucao),
                ])],
                config=types.GenerateContentConfig(
                    system_instruction=sistema,
                    max_output_tokens=MAX_TOKENS,
                    thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MEDIUM),
                    response_mime_type="application/json",
                    response_json_schema=esquema.model_json_schema(),
                ),
            )
        except errors.APIError as erro:
            if erro.code == 400 and "api key" in (erro.message or "").lower():
                raise ProvedorIndisponivel(motivo_da_falha(401)) from erro
            raise ProvedorIndisponivel(motivo_da_falha(erro.code)) from erro
        except (httpx.TransportError, httpx2.TransportError) as erro:
            raise ProvedorIndisponivel("falha de conexão com o Gemini") from erro
        return self._traduzir(resposta)

    def _traduzir(self, resposta: types.GenerateContentResponse) -> RespostaLlm:
        uso = resposta.usage_metadata or types.GenerateContentResponseUsageMetadata()
        entrada = uso.prompt_token_count or 0
        # O raciocínio é cobrado como saída, mas vem em outro contador.
        saida = (uso.candidates_token_count or 0) + (uso.thoughts_token_count or 0)
        modelo = resposta.model_version or self.modelo

        texto, fim = "", "recusado"
        if resposta.candidates:
            candidato = resposta.candidates[0]
            partes = (candidato.content and candidato.content.parts) or []
            texto = "".join(p.text for p in partes if p.text and not p.thought)
            motivo = candidato.finish_reason.value if candidato.finish_reason else "não informado"
            # Fora STOP e MAX_TOKENS, os motivos são bloqueios: SAFETY, SPII (dado pessoal
            # sensível), RECITATION (cópia de texto protegido), PROHIBITED_CONTENT...
            fim = {"STOP": "completo", "MAX_TOKENS": "cortado"}.get(motivo, "recusado")
        else:
            bloqueio = resposta.prompt_feedback and resposta.prompt_feedback.block_reason
            motivo = bloqueio.value if bloqueio else "não informado"
        return RespostaLlm(
            texto=texto, modelo=modelo, tokens_entrada=entrada, tokens_saida=saida,
            custo_usd=custo(PRECOS, modelo, entrada, saida), fim=fim, motivo_fim=motivo,
        )
