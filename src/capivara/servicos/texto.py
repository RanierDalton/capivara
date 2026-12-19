"""Camada de texto do PDF, usada como gabarito para conferir o que o LLM cita."""

import re
import unicodedata
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MINIMO_DE_CARACTERES = 200

_EQUIVALENTES = str.maketrans(
    {"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "–": "-", "—": "-", "‑": "-", "−": "-",
     "\u00ad": None}  # hífen opcional, invisível
)
_LETRA = r"[^\W\d_]"
# Hífen entre letras some dos dois lados da comparação. Na quebra de linha não há como
# saber se ele é da palavra ("decreto-lei") ou da separação silábica ("confiden-cial").
# Entre dígitos ele fica: "10-20" não pode virar "1020".
_HIFEN_ENTRE_LETRAS = re.compile(rf"(?<={_LETRA})-(?:\s*\n\s*)?(?={_LETRA})")


class PdfInvalido(Exception):
    """O arquivo não é um PDF legível: corrompido, protegido por senha ou outro formato."""


class SemCamadaDeTexto(Exception):
    """PDF só com imagem. OCR está fora da Fase 0 (spec §3)."""


def extrair_texto(pdf: bytes) -> str:
    try:
        texto = "\n".join(pagina.extract_text() for pagina in PdfReader(BytesIO(pdf)).pages)
    except PyPdfError as erro:
        raise PdfInvalido("não foi possível ler o PDF") from erro
    if len("".join(texto.split())) < MINIMO_DE_CARACTERES:
        raise SemCamadaDeTexto("o PDF não tem texto suficiente; parece digitalizado")
    return texto


def contar_paginas(pdf: bytes) -> int:
    try:
        return len(PdfReader(BytesIO(pdf)).pages)
    except PyPdfError as erro:
        raise PdfInvalido("não foi possível ler o PDF") from erro


def normalizar(texto: str) -> str:
    """Remove diferenças de forma (caixa, acento, espaço, quebra), nunca de conteúdo."""
    texto = unicodedata.normalize("NFKD", texto.translate(_EQUIVALENTES))
    texto = "".join(c for c in texto if not unicodedata.combining(c)).casefold()
    texto = _HIFEN_ENTRE_LETRAS.sub("", texto)
    return " ".join(texto.split())
