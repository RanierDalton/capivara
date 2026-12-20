"""APIs de LLM simuladas no transporte HTTP.

Os SDKs rodam de verdade, e o corpo guardado é o que iria pela rede. As duas classes têm a
mesma interface para que os testes comuns rodem contra os dois provedores.
"""

import json

import anthropic
import httpx2
from google import genai
from google.genai import types as gtypes

from capivara.adapters.llm_anthropic import AnthropicProvider
from capivara.adapters.llm_gemini import GeminiProvider
from capivara.settings import Settings
from tests.fixtures import extracoes


class ApiSimulada:
    """Guarda os pedidos e devolve as respostas de `antes`, uma vez cada, e depois a configurada."""

    def __init__(self) -> None:
        self.pedidos: list[httpx2.Request] = []
        self.antes: list[dict] = []
        self.status = 200
        self.responder(json.dumps(extracoes.nda_completo()))

    def __call__(self, pedido: httpx2.Request) -> httpx2.Response:
        self.pedidos.append(pedido)
        resposta = self.antes.pop(0) if self.antes else self.resposta
        return httpx2.Response(self.status, json=resposta)

    @property
    def corpo(self) -> dict:
        return json.loads(self.pedidos[-1].content)

    @property
    def transporte(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(lambda pedido: self(pedido))


class ApiAnthropic(ApiSimulada):
    def provedor(self, **config) -> AnthropicProvider:
        return AnthropicProvider(Settings(_env_file=None, **config), cliente=anthropic.Anthropic(
            api_key="chave-de-teste", max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=self.transporte),
        ))

    def responder(self, texto, fim="end_turn", **extra):
        self.resposta = {
            "id": "msg_teste", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": texto}] if texto is not None else [],
            "stop_reason": fim, "stop_sequence": None,
            "usage": {"input_tokens": 12_000, "output_tokens": 2_000},
        } | extra

    def recusar(self, texto) -> str:
        self.responder(texto, "refusal", stop_details={
            "type": "refusal", "category": "bio", "explanation": None})
        return "bio"

    def cortar(self):
        self.responder('{"partes": [', "max_tokens")

    def falhar(self, status, mensagem):
        self.status = status
        self.resposta = {"type": "error", "error": {"type": "erro", "message": mensagem}}


class ApiGemini(ApiSimulada):
    def provedor(self) -> GeminiProvider:
        return GeminiProvider(Settings(_env_file=None), cliente=genai.Client(
            api_key="chave-de-teste", vertexai=False,
            http_options=gtypes.HttpOptions(
                httpx_client=httpx2.Client(transport=self.transporte),
                retry_options=gtypes.HttpRetryOptions(attempts=1),
            ),
        ))

    def responder(self, texto, fim="STOP"):
        partes = [{"text": "raciocinando", "thought": True}]
        if texto is not None:
            partes.append({"text": texto})
        self.resposta = {
            "candidates": [{"content": {"role": "model", "parts": partes}, "finishReason": fim}],
            "modelVersion": "gemini-helium",
            "usageMetadata": {"promptTokenCount": 12_000, "candidatesTokenCount": 1_500,
                              "thoughtsTokenCount": 500},
        }

    def recusar(self, texto) -> str:
        # O bloqueio do pedido vem sem candidato; o da resposta vem como finishReason.
        if texto is None:
            self.resposta = {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"},
                             "modelVersion": "gemini-helium",
                             "usageMetadata": {"promptTokenCount": 12_000}}
            return "PROHIBITED_CONTENT"
        self.responder(texto, "SPII")
        return "SPII"

    def bloquear_por_copia(self, vezes: int):
        # Como veio de verdade: sem conteúdo, e só a entrada contada.
        self.antes = [{
            "candidates": [{"finishReason": "RECITATION"}], "modelVersion": "gemini-helium",
            "usageMetadata": {"promptTokenCount": 4_000},
        }] * vezes

    def cortar(self):
        self.responder('{"partes": [', "MAX_TOKENS")

    def falhar(self, status, mensagem):
        self.status = status
        self.resposta = {"error": {"code": status, "message": mensagem, "status": "ERRO"}}
