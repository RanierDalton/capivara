"""Implementações em memória dos Protocols, para testar sem rede."""

from capivara.adapters.blob import BlobNaoEncontrado
from capivara.adapters.brasilapi import CadastroIndisponivel, RespostaCep, RespostaCnpj
from capivara.adapters.extrator import ResultadoExtracao


class FakeBlobStore:
    def __init__(self) -> None:
        self._objetos: dict[str, bytes] = {}

    def put(self, chave: str, dados: bytes) -> None:
        self._objetos[chave] = dados

    def get(self, chave: str) -> bytes:
        try:
            return self._objetos[chave]
        except KeyError:
            raise BlobNaoEncontrado(chave) from None

    def delete(self, chave: str) -> None:
        self._objetos.pop(chave, None)

    def existe(self, chave: str) -> bool:
        return chave in self._objetos

    def vazio(self) -> bool:
        return not self._objetos


class ExtratorFake:
    """Devolve sempre o mesmo resultado e conta as chamadas."""

    def __init__(self, resultado: ResultadoExtracao) -> None:
        self._resultado = resultado
        self.chamadas = 0

    def extrair(self, pdf: bytes) -> ResultadoExtracao:
        self.chamadas += 1
        return self._resultado


class FakeCadastral:
    """Devolve as respostas dadas e anota o que foi consultado. `None` simula falha."""

    def __init__(self, cnpj: RespostaCnpj | None = None, cep: RespostaCep | None = None) -> None:
        self._cnpj, self._cep = cnpj, cep
        self.consultas: list[str] = []

    def cnpj(self, cnpj: str) -> RespostaCnpj:
        self.consultas.append(cnpj)
        return self._ou_falha(self._cnpj)

    def cep(self, cep: str) -> RespostaCep:
        self.consultas.append(cep)
        return self._ou_falha(self._cep)

    @staticmethod
    def _ou_falha(resposta):
        if resposta is None:
            raise CadastroIndisponivel("sem resposta no teste")
        return resposta
