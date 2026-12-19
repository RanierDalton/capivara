"""Acesso à chave mestra (KEK).

Dívida declarada em D15: KEK em variável de ambiente não equivale a um HSM. O
Protocol existe para que um KMS entre sem mexer em quem usa a chave.
"""

import base64
import binascii
from typing import Protocol

from pydantic import SecretStr

from capivara.settings import Settings

TAMANHO_CHAVE = 32


class KekAusente(Exception):
    """A KEK não foi definida ou não serve como chave."""


class KeyProvider(Protocol):
    def kek(self) -> bytes: ...


def decodificar_chave(valor: SecretStr | None) -> bytes | None:
    """Decodifica 32 bytes em base64, ou devolve `None` se não for isso."""
    if valor is None:
        return None
    try:
        chave = base64.b64decode(valor.get_secret_value().strip(), validate=True)
    except (binascii.Error, ValueError):
        return None
    return chave if len(chave) == TAMANHO_CHAVE else None


class EnvKeyProvider:
    def __init__(self, settings: Settings) -> None:
        kek = decodificar_chave(settings.capivara_kek)
        if kek is None:
            raise KekAusente(
                f"CAPIVARA_KEK ausente ou inválida: esperados {TAMANHO_CHAVE} bytes em base64"
            )
        self._kek = kek

    def kek(self) -> bytes:
        return self._kek
