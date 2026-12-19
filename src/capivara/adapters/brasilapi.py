"""Consulta a CNPJ e CEP na BrasilAPI, serviço comunitário e sem garantia de disponibilidade.

Só sai daqui o que a validação usa. A resposta de CNPJ traz também nome, faixa etária e CPF
parcial dos sócios, além de e-mail e telefone: nada disso é necessário, então é descartado.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

import httpx

URL_BASE = "https://brasilapi.com.br/api"
VALIDADE_DO_CACHE = timedelta(hours=24)
TENTATIVAS = 2

# Códigos da Receita: 1 nula, 2 ativa, 3 suspensa, 4 inapta, 8 baixada.
_SITUACOES: dict[int, Literal["ativa", "irregular"]] = {
    1: "irregular", 2: "ativa", 3: "irregular", 4: "irregular", 8: "irregular",
}


class CadastroIndisponivel(Exception):
    """Não deu para confirmar o dado. Nunca significa que ele está certo ou errado."""


@dataclass(frozen=True)
class RespostaCnpj:
    situacao: Literal["ativa", "irregular"]
    descricao_situacao: str
    razao_social: str
    cep: str | None
    municipio: str
    uf: str
    consultado_em: datetime


@dataclass(frozen=True)
class RespostaCep:
    municipio: str
    uf: str


class ClienteCadastral(Protocol):
    """Os dois métodos levantam `CadastroIndisponivel` se não houver resposta confiável."""

    def cnpj(self, cnpj: str) -> RespostaCnpj: ...
    def cep(self, cep: str) -> RespostaCep: ...


class BrasilApi:
    def __init__(self, relogio: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._http = httpx.Client(timeout=5)
        self._relogio = relogio
        self._cache: dict[str, tuple[datetime, Any]] = {}

    def cnpj(self, cnpj: str) -> RespostaCnpj:
        if not re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", cnpj):
            raise CadastroIndisponivel("CNPJ fora do formato")

        def ler(corpo: dict[str, Any]) -> RespostaCnpj:
            if corpo["cnpj"] != cnpj:
                raise ValueError("resposta de outro CNPJ")
            return RespostaCnpj(
                situacao=_SITUACOES[corpo["situacao_cadastral"]],
                descricao_situacao=corpo["descricao_situacao_cadastral"],
                razao_social=corpo["razao_social"],
                cep=corpo["cep"] or None,
                municipio=corpo["municipio"],
                uf=corpo["uf"],
                consultado_em=self._relogio(),
            )

        return self._consultar(f"/cnpj/v1/{cnpj}", ler)

    def cep(self, cep: str) -> RespostaCep:
        if not re.fullmatch(r"[0-9]{8}", cep):
            raise CadastroIndisponivel("CEP fora do formato")
        return self._consultar(
            f"/cep/v2/{cep}", lambda corpo: RespostaCep(corpo["city"], corpo["state"])
        )

    def _consultar[T](self, caminho: str, ler: Callable[[dict[str, Any]], T]) -> T:
        agora = self._relogio()
        guardado = self._cache.get(caminho)
        if guardado and agora - guardado[0] < VALIDADE_DO_CACHE:
            return guardado[1]
        resposta = self._buscar(caminho)
        # No CEP, o 404 também aparece quando os serviços de origem estão fora do ar. No
        # CNPJ, a base é uma cópia da Receita, e empresa recente pode ainda não estar nela.
        if resposta.status_code == 404:
            raise CadastroIndisponivel("não encontrado na BrasilAPI")
        if resposta.status_code != 200:
            raise CadastroIndisponivel(f"a BrasilAPI respondeu com erro {resposta.status_code}")
        try:
            lido = ler(resposta.json())
        except (ValueError, KeyError, TypeError):
            raise CadastroIndisponivel("a BrasilAPI respondeu em formato inesperado") from None
        self._cache[caminho] = (agora, lido)  # só sucesso: falha guardada duraria 24h
        return lido

    def _buscar(self, caminho: str) -> httpx.Response:
        for tentativa in range(1, TENTATIVAS + 1):
            ultima = tentativa == TENTATIVAS
            try:
                resposta = self._http.get(URL_BASE + caminho)
            except httpx.TimeoutException:
                if ultima:
                    raise CadastroIndisponivel("tempo esgotado na BrasilAPI") from None
            except httpx.TransportError:
                if ultima:
                    raise CadastroIndisponivel("falha de conexão com a BrasilAPI") from None
            else:
                # 4xx não muda se repetir; insistir num 429 só piora o limite.
                if resposta.status_code < 500 or ultima:
                    return resposta
        raise AssertionError("inalcançável")
