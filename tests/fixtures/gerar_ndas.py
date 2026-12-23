"""NDAs sintéticos. Os nomes são inventados e os documentos têm dígitos verificadores válidos.

Os dois CNPJs não constavam na BrasilAPI em 2026-12-18. Números de exemplo comuns, como
11.222.333/0001-81, pertencem a entidades e pessoas reais.

Os textos ficam expostos em constantes para que os testes saibam o gabarito.
"""

from io import BytesIO
from uuid import uuid4

import pypdfium2
from PIL import Image, ImageDraw
from pypdf import PdfReader, PdfWriter
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer

PARTES_PJ = (
    "ACME TECNOLOGIA LTDA, pessoa jurídica de direito privado, inscrita no CNPJ sob o nº "
    "99.888.777/0001-00, com sede na Avenida Paulista, 1000, São Paulo, SP, CEP 01310-100, "
    "doravante REVELADORA; e BETA SERVIÇOS S.A., pessoa jurídica de direito privado, inscrita "
    "no CNPJ sob o nº 99.777.555/0001-01, com sede em São Paulo, SP, doravante RECEPTORA."
)
PARTES_PF = (
    "MARIA EXEMPLO DA SILVA, brasileira, inscrita no CPF sob o nº 123.456.789-09, doravante "
    "REVELADORA; e JOÃO EXEMPLO DE SOUZA, brasileiro, inscrito no CPF sob o nº 987.654.321-00, "
    "doravante RECEPTORA."
)

# As chaves são os nove tipos do checklist (D7 e D11).
CLAUSULAS = {
    "definicao_confidencial": (
        "Considera-se informação confidencial todo dado técnico, comercial ou financeiro "
        "revelado por uma parte à outra, por qualquer meio, identificado ou não como sigiloso."
    ),
    "excecoes": (
        "Não se considera confidencial a informação que já era de domínio público, que já era "
        "conhecida pela RECEPTORA ou cuja divulgação seja exigida por ordem judicial."
    ),
    "vigencia": (
        "O presente acordo vigorará por 24 (vinte e quatro) meses, com início em 1º de dezembro "
        "de 2026 e término em 30 de novembro de 2028, renovando-se automaticamente por igual "
        "período, salvo denúncia por escrito com antecedência mínima de 60 (sessenta) dias."
    ),
    "rescisao": (
        "Qualquer das partes poderá rescindir este acordo a qualquer tempo, mediante "
        "notificação escrita à outra parte, sem prejuízo das obrigações de sigilo."
    ),
    "sigilo_pos_termino": (
        "As obrigações de confidencialidade permanecerão em vigor por 36 (trinta e seis) meses "
        "após o término deste acordo, qualquer que seja o motivo."
    ),
    "devolucao": (
        "Encerrado o acordo, a RECEPTORA deverá devolver ou destruir toda informação "
        "confidencial em seu poder no prazo de 10 (dez) dias."
    ),
    "penalidade": (
        "O descumprimento das obrigações aqui previstas sujeitará a parte infratora ao pagamento "
        "de multa de R$ 50.000,00 (cinquenta mil reais), limitada a esse valor a soma de todas "
        "as penalidades."
    ),
    "foro": (
        "Este acordo é regido pelas leis brasileiras, ficando eleito o foro da Comarca de São "
        "Paulo, SP, para dirimir qualquer controvérsia."
    ),
    "cessao": (
        "Nenhuma das partes poderá ceder este acordo sem consentimento prévio e escrito da "
        "outra, obrigando-se os sucessores a qualquer título."
    ),
}
TITULOS = {
    "definicao_confidencial": "Da informação confidencial",
    "excecoes": "Das exceções",
    "vigencia": "Da vigência",
    "rescisao": "Da rescisão",
    "sigilo_pos_termino": "Do sigilo após o término",
    "devolucao": "Da devolução ou destruição",
    "penalidade": "Da penalidade",
    "foro": "Do foro e da lei aplicável",
    "cessao": "Da cessão e sucessão",
}
FECHO_COM_DATA = "São Paulo, 1º de dezembro de 2026."
FECHO_SEM_DATA = "E, por estarem de acordo, as partes assinam o presente instrumento."

VIGENCIA_SEM_DATA_BASE = (
    "O presente acordo vigorará pelo prazo de 12 (doze) meses, a contar da data de sua assinatura."
)
# O contrato é datado, mas o prazo não corre dessa data: usá-la seria dedução.
VIGENCIA_DO_PRIMEIRO_ENVIO = (
    "Este acordo produzirá efeitos por 18 (dezoito) meses, contados do primeiro envio de "
    "informações confidenciais pela REVELADORA à RECEPTORA."
)
SIGILO_INDETERMINADO = (
    "As obrigações de confidencialidade permanecerão por tempo indeterminado, mesmo após o "
    "término deste acordo."
)
AMBIGUAS = {
    "definicao_confidencial": (
        "As partes manterão sigilo sobre informações relevantes, conforme o bom senso."
    ),
    "vigencia": "O presente acordo vigorará por prazo razoável, a critério das partes.",
    "penalidade": (
        "O descumprimento sujeitará a parte infratora a multa de R$ 10.000,00 (dez mil reais) "
        "por dia, sem limitação, até a reparação integral."
    ),
}


def _rodape(pagina: canvas.Canvas, doc: SimpleDocTemplate) -> None:
    pagina.setFont("Helvetica", 8)
    pagina.drawCentredString(A4[0] / 2, 30, f"Página {doc.page}")


def _montar(partes: str, clausulas: dict[str, str], fecho: str) -> bytes:
    corpo = ParagraphStyle(
        "corpo", fontName="Helvetica", fontSize=11, leading=16, alignment=TA_JUSTIFY
    )
    titulo = ParagraphStyle("titulo", parent=corpo, fontName="Helvetica-Bold", spaceBefore=10)
    itens = [
        Paragraph("ACORDO DE CONFIDENCIALIDADE", titulo), Spacer(1, 12),
        Paragraph(partes, corpo), Spacer(1, 12),
    ]
    for n, (tipo, texto) in enumerate(clausulas.items(), start=1):
        itens.append(KeepTogether([
            Paragraph(f"CLÁUSULA {n}ª - {TITULOS[tipo]}", titulo), Paragraph(texto, corpo),
        ]))
    itens += [Spacer(1, 24), Paragraph(fecho, corpo)]
    saida = BytesIO()
    # invariant: mesma entrada gera os mesmos bytes, sem data de criação.
    doc = SimpleDocTemplate(saida, pagesize=A4, invariant=1, title="NDA sintético")
    doc.build(itens, onFirstPage=_rodape, onLaterPages=_rodape)
    return saida.getvalue()


def nda_completo() -> bytes:
    return _montar(PARTES_PJ, CLAUSULAS, FECHO_COM_DATA)


def nda_sem_multa() -> bytes:
    sem = {tipo: texto for tipo, texto in CLAUSULAS.items() if tipo != "penalidade"}
    return _montar(PARTES_PJ, sem, FECHO_COM_DATA)


def nda_ambiguo() -> bytes:
    return _montar(PARTES_PJ, CLAUSULAS | AMBIGUAS, FECHO_COM_DATA)


def nda_pessoa_fisica() -> bytes:
    return _montar(PARTES_PF, CLAUSULAS, FECHO_COM_DATA)


def nda_vigencia_sem_data_base() -> bytes:
    return _montar(PARTES_PJ, CLAUSULAS | {"vigencia": VIGENCIA_SEM_DATA_BASE}, FECHO_SEM_DATA)


def nda_prazo_do_primeiro_envio() -> bytes:
    return _montar(PARTES_PJ, CLAUSULAS | {"vigencia": VIGENCIA_DO_PRIMEIRO_ENVIO}, FECHO_COM_DATA)


def nda_sigilo_indeterminado() -> bytes:
    return _montar(
        PARTES_PJ, CLAUSULAS | {"sigilo_pos_termino": SIGILO_INDETERMINADO}, FECHO_COM_DATA)


def outro_envio(pdf: bytes | None = None) -> bytes:
    """O mesmo texto em outro arquivo: o sistema só reconhece o envio repetido byte a byte (D42)."""
    return (pdf or nda_completo()) + f"\n% envio {uuid4().hex}\n".encode()


def escanear(pdf: bytes, paginas: set[int] | None = None, angulo: float = 0,
             carimbo: str = "") -> bytes:
    """Troca páginas (a primeira é 1; todas, se None) por fotos delas, como faz um scanner."""
    escritor = PdfWriter()
    originais = PdfReader(BytesIO(pdf)).pages
    with pypdfium2.PdfDocument(pdf) as documento:
        for n, original in enumerate(originais, 1):
            if paginas is not None and n not in paginas:
                escritor.add_page(original)
                continue
            foto = documento[n - 1].render(scale=200 / 72, grayscale=True).to_pil().convert("L")
            foto = foto.rotate(angulo, Image.Resampling.BICUBIC, fillcolor=255)
            saida = BytesIO()
            pagina = canvas.Canvas(saida, pagesize=A4, invariant=1)
            pagina.drawImage(ImageReader(foto), 0, 0, *A4)
            pagina.drawString(60, 12, carimbo)
            pagina.save()
            escritor.add_page(PdfReader(saida).pages[0])
    final = BytesIO()
    escritor.write(final)
    return final.getvalue()


def pdf_escaneado_sem_texto() -> bytes:
    """Página que é só uma foto do texto, como sai de um scanner."""
    imagem = Image.new("L", (800, 1100), "white")
    ImageDraw.Draw(imagem).text((80, 80), "ACORDO DE CONFIDENCIALIDADE", fill="black")
    saida = BytesIO()
    pagina = canvas.Canvas(saida, pagesize=A4, invariant=1)
    pagina.drawImage(ImageReader(imagem), 0, 0, *A4)
    pagina.save()
    return saida.getvalue()
