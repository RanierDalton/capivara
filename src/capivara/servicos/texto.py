"""Camada de texto do PDF, usada como gabarito para conferir o que o LLM cita."""

import re
import unicodedata
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

from capivara.adapters.ocr import LeitorOcr

MINIMO_DE_CARACTERES = 200
MINIMO_LIDO_PELO_OCR = 20  # ilegível ou em branco dá 0; a última página, só com a data, deu 35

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
    """PDF só com imagem, sem OCR instalado ou que o OCR não conseguiu ler."""


def _tem_pouco_texto(texto: str, minimo: int = MINIMO_DE_CARACTERES) -> bool:
    return len("".join(texto.split())) < minimo


def ler_texto(pdf: bytes, ocr: LeitorOcr | None) -> tuple[str, list[int], list[int]]:
    """O texto, as páginas lidas por OCR e as sem leitura, ou quase (a primeira é 1) (D44)."""
    try:
        folhas = PdfReader(BytesIO(pdf)).pages
        textos = [folha.extract_text() for folha in folhas]
        # Pouco texto e uma imagem: digitalizada. O pouco costuma ser o carimbo da assinatura
        # eletrônica, e por isso ele fica, junto com o que o OCR ler.
        digitalizadas = [
            i for i, folha in enumerate(folhas) if _tem_pouco_texto(textos[i]) and len(folha.images)
        ]
    except PyPdfError as erro:
        raise PdfInvalido("não foi possível ler o PDF") from erro
    lidas, nao_lidas = [], []
    # Sem OCR, nenhuma página devolve texto.
    leituras = ocr.ler(pdf, digitalizadas) if ocr and digitalizadas else [""] * len(digitalizadas)
    for i, lido in zip(digitalizadas, leituras, strict=True):
        textos[i] += "\n" + lido
        (nao_lidas if _tem_pouco_texto(lido, MINIMO_LIDO_PELO_OCR) else lidas).append(i + 1)
    texto = "\n".join(textos)
    if _tem_pouco_texto(texto):
        raise SemCamadaDeTexto(
            "o PDF parece digitalizado, e o OCR não conseguiu ler texto suficiente" if ocr else
            "o PDF parece digitalizado, e o OCR não está instalado"
        )
    return texto, lidas, nao_lidas


def extrair_texto(pdf: bytes) -> str:
    return ler_texto(pdf, ocr=None)[0]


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
