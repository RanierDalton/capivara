"""Proteção de CPF e pseudônimo de parte (D4 e D15).

Nenhuma exceção daqui inclui o documento recebido: mensagem de erro vai para log.
"""

import hashlib
import hmac
import re

from capivara.crypto.keys import decodificar_chave
from capivara.settings import Settings

# Aceita o que aparece em PDF: sem pontuação, com espaço, travessão ou quebra de linha.
# Na dúvida mascara: 11 dígitos seguidos podem ser telefone, e tudo bem.
_CPF_EM_TEXTO = re.compile(
    r"(?<![0-9])[0-9]{3}\s*\.?\s*[0-9]{3}\s*\.?\s*([0-9]{3})\s*[-‐-―−/.]?\s*([0-9]{2})(?![0-9])"
)


class PepperAusente(Exception):
    """O pepper não foi definido ou não serve como chave."""


def carregar_pepper(settings: Settings) -> bytes:
    pepper = decodificar_chave(settings.cpf_pepper)
    if pepper is None:
        raise PepperAusente("CPF_PEPPER ausente ou inválido: esperados 32 bytes em base64")
    return pepper


def _digitos_do_cpf(cpf: str) -> str:
    digitos = re.sub(r"[^0-9]", "", cpf)
    if len(digitos) != 11:
        raise ValueError("CPF precisa ter 11 dígitos")
    return digitos


def _hmac(dominio: str, valor: str, pepper: bytes) -> str:
    # O domínio impede que o mesmo documento gere o mesmo código em usos diferentes.
    if not pepper:
        raise PepperAusente("pepper vazio")
    return hmac.new(pepper, f"{dominio}:{valor}".encode(), hashlib.sha256).hexdigest()


def mascarar_cpf(cpf: str) -> str:
    digitos = _digitos_do_cpf(cpf)
    return f"***.***.{digitos[6:9]}-{digitos[9:]}"


def hash_cpf(cpf: str, pepper: bytes) -> str:
    return _hmac("cpf", _digitos_do_cpf(cpf), pepper)


def parte_ref(documento: str, pepper: bytes) -> str:
    """Pseudônimo estável de uma parte, a partir de CPF ou CNPJ (inclusive alfanumérico)."""
    normalizado = re.sub(r"[^0-9A-Z]", "", documento.upper())
    if not normalizado:
        raise ValueError("documento vazio")
    return _hmac("parte", normalizado, pepper)


def marca_do_arquivo(conteudo: bytes, pepper: bytes) -> str:
    """Reconhece o mesmo arquivo enviado de novo (D42).

    Com chave, e não um SHA-256 puro: quem tivesse o banco e uma cópia de um contrato
    conhecido poderia confirmar que ele foi analisado aqui.
    """
    return _hmac("arquivo", hashlib.sha256(conteudo).hexdigest(), pepper)


def mascarar_cpf_em_texto(texto: str) -> str:
    return _CPF_EM_TEXTO.sub(r"***.***.\1-\2", texto)
