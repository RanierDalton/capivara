"""Implementações em memória dos Protocols, para testar sem rede."""

from capivara.adapters.blob import BlobNaoEncontrado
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
