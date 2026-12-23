"""OCR local com o Tesseract, para páginas que são só imagem (D44).

A página vai e volta por pipe: nem a imagem nem o texto do contrato passam pelo disco.
"""

import shutil
import subprocess
from collections.abc import Sequence
from io import BytesIO
from threading import Lock
from typing import Protocol

import pypdfium2
from PIL import Image, ImageStat

DPI = 300
LADO_MAXIMO = 5000  # px; A4 a 300 dpi tem 3508. Sem teto, uma página gigante esgota a memória.
SEGUNDOS_POR_PAGINA = 60

_PDFIUM = Lock()  # o PDFium não aceita uso por duas threads, e cada análise roda numa


class FalhaDeOcr(Exception):
    """O OCR não rodou. A mensagem nunca traz conteúdo do contrato."""


class LeitorOcr(Protocol):
    def ler(self, pdf: bytes, paginas: Sequence[int]) -> list[str]:
        """Texto de cada página pedida (a primeira é 0), na mesma ordem."""


class Tesseract:
    def __init__(self, comando: str) -> None:
        self.comando = comando

    def ler(self, pdf: bytes, paginas: Sequence[int]) -> list[str]:
        return [self._reconhecer(_endireitar(_imagem(pdf, n))) for n in paginas]

    def _reconhecer(self, imagem: Image.Image) -> str:
        entrada = BytesIO()
        imagem.save(entrada, "PNG", dpi=(DPI, DPI))
        try:
            saida = subprocess.run(
                [self.comando, "stdin", "stdout", "-l", "por"], input=entrada.getvalue(),
                capture_output=True, timeout=SEGUNDOS_POR_PAGINA, check=True,
            )
        except subprocess.TimeoutExpired:
            raise FalhaDeOcr("o OCR demorou demais numa página") from None
        except (OSError, subprocess.CalledProcessError):
            raise FalhaDeOcr(
                "o OCR falhou; confira se o Tesseract tem o idioma português (por)"
            ) from None
        return saida.stdout.decode("utf-8", errors="replace")


def localizar_tesseract(comando: str | None) -> Tesseract | None:
    """None: não instalado. Um caminho configurado e errado falha já na subida."""
    achado = shutil.which(comando or "tesseract")
    if comando and achado is None:
        raise FileNotFoundError("TESSERACT_CMD não aponta para um programa")
    return Tesseract(achado) if achado else None


def _imagem(pdf: bytes, pagina: int) -> Image.Image:
    try:
        with _PDFIUM, pypdfium2.PdfDocument(pdf) as documento:
            folha = documento[pagina]
            escala = min(DPI / 72, LADO_MAXIMO / max(folha.get_size()))
            # A cópia desliga a imagem da memória do PDFium, liberada ao fechar o documento.
            return folha.render(scale=escala, grayscale=True).to_pil().convert("L").copy()
    except pypdfium2.PdfiumError:
        raise FalhaDeOcr("não foi possível desenhar uma página para o OCR") from None


def _endireitar(imagem: Image.Image) -> Image.Image:
    """Gira até 4 graus. Na página reta, linhas de texto e entrelinhas contrastam mais."""
    mini = imagem.copy()
    mini.thumbnail((900, 900))
    fundo = ImageStat.Stat(mini).median[0]  # branco num papel cinza criaria uma borda falsa

    def contraste(angulo: float) -> int:
        girada = mini.rotate(angulo, Image.Resampling.BILINEAR, fillcolor=fundo)
        medias = girada.resize((1, girada.height), Image.Resampling.BOX).tobytes()
        return sum((a - b) ** 2 for a, b in zip(medias, medias[1:], strict=False))

    # A página reta vem primeiro: no empate, como numa folha em branco, nada gira.
    angulo = max(sorted((q / 4 for q in range(-16, 17)), key=abs), key=contraste)
    return imagem.rotate(angulo, Image.Resampling.BICUBIC, fillcolor=fundo) if angulo else imagem
