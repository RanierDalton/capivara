"""Envelope encryption: cada contrato tem sua DEK, e a KEK só cifra DEKs (D15).

Formato de todo blob: nonce (12 bytes) + conteúdo cifrado + tag GCM (16 bytes).
"""

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from capivara.crypto.keys import TAMANHO_CHAVE, KeyProvider

TAMANHO_NONCE = 12
TAMANHO_TAG = 16


class FalhaDeDecifracao(Exception):
    """Chave errada, conteúdo adulterado ou chave já destruída.

    O GCM não distingue os dois primeiros casos, e a mensagem também não.
    """


def gerar_dek() -> bytes:
    return AESGCM.generate_key(bit_length=TAMANHO_CHAVE * 8)


def cifrar(dados: bytes, dek: bytes) -> bytes:
    if len(dek) != TAMANHO_CHAVE:
        raise ValueError(f"a chave precisa ter {TAMANHO_CHAVE} bytes")
    nonce = os.urandom(TAMANHO_NONCE)
    return nonce + AESGCM(dek).encrypt(nonce, dados, None)


def decifrar(blob: bytes | None, dek: bytes) -> bytes:
    if not blob or len(blob) < TAMANHO_NONCE + TAMANHO_TAG:
        raise FalhaDeDecifracao("conteúdo cifrado ausente ou truncado")
    if len(dek) != TAMANHO_CHAVE:
        raise FalhaDeDecifracao("chave de tamanho inválido")
    try:
        return AESGCM(dek).decrypt(blob[:TAMANHO_NONCE], blob[TAMANHO_NONCE:], None)
    except InvalidTag:
        raise FalhaDeDecifracao("chave errada ou conteúdo adulterado") from None


def cifrar_texto(texto: str, dek: bytes) -> bytes:
    return cifrar(texto.encode("utf-8"), dek)


def decifrar_texto(blob: bytes | None, dek: bytes) -> str:
    try:
        return decifrar(blob, dek).decode("utf-8")
    except UnicodeDecodeError:
        # `from None`: o erro original carrega os bytes já decifrados.
        raise FalhaDeDecifracao("o conteúdo decifrado não é texto UTF-8") from None


def embrulhar(dek: bytes, kp: KeyProvider) -> bytes:
    return cifrar(dek, kp.kek())


def desembrulhar(dek_embrulhada: bytes | None, kp: KeyProvider) -> bytes:
    return decifrar(dek_embrulhada, kp.kek())
