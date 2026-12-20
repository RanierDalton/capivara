"""NDAs com texto de outras pessoas: modelos públicos preenchidos com dados fictícios.

    uv run python -m tests.fixtures.modelos_publicos        baixa os modelos para MODELOS

Os textos NÃO estão no repositório. Só um deles traz licença, e ela exige crédito e uso não
comercial. Aqui ficam o endereço, a impressão digital do texto e o que trocamos nele. As
instituições e pessoas dos originais saem: o resultado não é contrato de ninguém.
"""

import hashlib
import html
import re
import sys
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import httpx
from pypdf import PdfReader
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen import canvas
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph

MODELOS = Path(__file__).parent / "modelos"  # ignorada pelo git
TAMANHO_MAXIMO = 5_000_000

ACME = (
    "ACME TECNOLOGIA LTDA, sociedade empresária limitada, inscrita no CNPJ sob o nº "
    "99.888.777/0001-00, com sede na Avenida Paulista, 1000, São Paulo, SP, CEP 01310-100, neste "
    "ato representada por sua administradora, MARIA EXEMPLO DA SILVA, CPF nº 123.456.789-09"
)
BETA = (
    "BETA SERVIÇOS S.A., sociedade por ações, inscrita no CNPJ sob o nº 99.777.555/0001-01, com "
    "sede em São Paulo, SP, neste ato representada por seu diretor, JOÃO EXEMPLO DE SOUZA, CPF "
    "nº 987.654.321-00"
)


@dataclass(frozen=True)
class Modelo:
    autor: str
    url: str
    arquivo: str
    impressao: str  # sha256 do texto extraído; o Google Docs gera um PDF diferente a cada vez
    trocas: tuple[tuple[str, str], ...]  # expressão regular -> texto; cada uma precisa agir
    rodape: str = ""


class ModeloAusente(Exception):
    """O arquivo não foi baixado nesta máquina."""


class ModeloMudou(Exception):
    """O texto no endereço não é mais o que foi lido para escrever o gabarito."""


PUBLICOS = {
    "publico_ufg": Modelo(
        "Universidade Federal de Goiás",
        "https://pitt.prpi.ufg.br/images/stories/"
        "Minuta_Acordo_de_Sigilo_e_Confidencialidade_e_Anexo.pdf",
        "ufg.pdf",
        "20c464504151ed11e889a5c06ca2efc6cf4c0d1ca50553dab733c3905217bfbf",
        (
            (r"UNIVERSIDADE FEDERAL DE GOIÁS\s+SETOR DE CONVÊNIOS\s+\*\*MINUTA\*\*", ""),
            (r"UNIVERSIDADE FEDERAL DE GOIÁS, instituição.*?referida como “UFG”\.",
             f"{ACME}, adiante referida como “ACME”."),
            (r"XXXX, \[inserir tipo.*?como “XXXX”;", f"{BETA}, adiante referida como “BETA”;"),
            (r"UFG é uma Universidade qualificada pela legislação como uma",
             "ACME é uma empresa parceira de"),
            (r"\[sem fins lucrativos/com fins lucrativos\]", "com fins lucrativos"),
            (r"prazo de XXXX \(XXXX\) dias/meses/anos", "prazo de 5 (cinco) anos"),
            (r"vigência de XXXX \(XXXX\)\s+dias/meses/anos",
             "vigência de 24 (vinte e quatro) meses"),
            (r"Goiânia, Goiás, 202X", "Goiânia, Goiás, 10 de março de 2027"),
            (r"UNIVERSIDADE FEDERAL DE GOIÁS - UFG", "ACME"),
            (r"Universidade Federal de Goiás – UFG", "ACME"),
            (r"UNIVERSIDADE FEDERAL DE GOIÁS", "ACME TECNOLOGIA LTDA"),
            (r"\bUFG\b", "ACME"),
            (r"\bXXXX\b", "BETA"),
        ),
    ),
    "publico_pge_sp": Modelo(
        "Toolkit do Marco Legal de CT&I, Procuradoria Geral do Estado de São Paulo, v. 2026. "
        "Licença: uso não comercial, com indicação dos autores",
        "https://docs.google.com/document/d/1WwE4Fhy_f8cJcv7Ao8h_i2JBH1OOos-R/export?format=pdf",
        "pge_sp.pdf",
        "60be9b76585d07a9df489a7aa8c1effa00c4c0205af711346825c4da4d83708b",
        (
            (r"\A.*?\[\[p4\]\]", ""),  # capa, instruções de uso e equipe
            (r"Toolkit do Marco Legal de Ciência, Tecnologia e Inovação\s+Procuradoria Geral do "
             r"Estado de São Paulo\s+Acordo de Confidencialidade\s+v\. 2026", ""),
            (r"OBS: A garantia.*?negociação de um projeto\.", ""),
            (r"OBS: Os Considerandos.*?forem necessários\.", ""),
            (r"OBS: Caso o instrumento.*?Processo Civil\.", ""),
            (r"\[ESTADO DE SÃO PAULO\], por intermédio.*?CPF nº \.+;", f"{ACME};"),
            (r"\.{10,}\s+\[indicar a entidade.*?documentos pessoais\];", f"{BETA};"),
            (r"\.{10,} \[identificar o objeto que se pretende realizar\]",
             "desenvolver uma plataforma de rastreamento de cargas"),
            (r"IV\. \[\.\.\.\]", ""),
            (r"…+ \[inserir período, por exemplo, 3 anos\]", "3 (três) anos"),
            (r"…+ \[inserir período, por exemplo, 30 dias\]", "30 (trinta) dias"),
            (r"\[tempo indeterminado\]", "tempo indeterminado"),
            (r"\[Comarca da Capital do Estado de São Paulo\]",
             "Comarca da Capital do Estado de São Paulo"),
            (r"\[Local\]", "São Paulo"),
            (r"AS PARTES \S THE PARTIES.*\Z", "ACME TECNOLOGIA LTDA\n\nBETA SERVIÇOS S.A."),
        ),
        rodape="Adaptado de: Toolkit do Marco Legal de CT&I, PGE-SP, v. 2026",
    ),
    "publico_unicamp": Modelo(
        "Agência de Inovação Inova Unicamp",
        "https://inova.unicamp.br/wp-content/uploads/2024/11/"
        "Anexo-II-–-Acordo-de-Confidencialidade_001_2024-1.docx",
        "unicamp.docx",
        "4ac3038ba0f3883dca24d77055ee26d5c263c010a50497cbb0dd4f652a24f274",
        (
            (r"\(RAZÃO SOCIAL\), inscrita.*?\(ENDEREÇO COMPLETO\),+", f"{BETA},"),
            (r"“PROCESSO DE PRODUÇÃO DE CORANTE NATURAL AZUL”", "“PROCESSO FICTÍCIO DE EXEMPLO”"),
            (r"sob nº BR\d+-\d em \d\d/\d\d/\d{4}", "sob nº BR000000000000-0 em 01/02/2020"),
            (r"Universidade Estadual de Campinas - UNICAMP", "ACME TECNOLOGIA LTDA"),
            (r"Agência de Inovação Inova Unicamp.*?edital\.parcerias@inova\.unicamp\.br",
             "Avenida Paulista, 1000\nCEP: 01310-100 - São Paulo - SP"),
            (r"(?i)\bunicamp\b", "ACME"),
            (r"Local, data", "Campinas, 1º de abril de 2027"),
        ),
    ),
    "publico_usp": Modelo(
        "Universidade de São Paulo, minuta padrão",
        "https://www.fau.usp.br/wp-content/uploads/2022/01/Termo-de-Confidencialidade.docx",
        "usp.docx",
        "6b1edc3d69d6aee5e4b246647bfdf588fdf009e14bed772fb9223d5eac83a557",
        (
            (r"São Paulo, _+ de _+ de _+", "São Paulo, 10 de março de 2027"),
            (r"UNIVERSIDADE DE SÃO PAULO\s+CNPJ nº\s+[\d./-]+",
             "ACME TECNOLOGIA LTDA\nCNPJ nº\n99.888.777/0001-00"),
            (r"Unidade USP\s+CNPJ\s+", ""),
            (r"Número USP", ""),
            (r"Razão Social\s+CNPJ nº", "BETA SERVIÇOS S.A.\nCNPJ nº\n99.777.555/0001-01"),
            (r"Escopo da Tecnologia", "Escopo da Tecnologia: plataforma de rastreamento de cargas"),
        ),
    ),
    "publico_joinville": Modelo(
        "Município de Joinville, anexo SEI 27218734",
        "https://www.joinville.sc.gov.br/public/edital/anexo/62069de59596f061b1380f7ac2868504.pdf",
        "joinville.pdf",
        "6461edb590842ddc8a00e26cc5d38ef5d11fbfea5de41db7378f455ceeb06571",
        (
            (r"Documento assinado eletronicamente por.*\Z", ""),  # traz nomes de servidores
            (r"Anexo\s+27218734\s+SEI\s+[\d.-]+\s+/\s+pg\.\s+\d", ""),
            (r"ANEXO\s+SEI\s+Nº\s+27218734/2025\s+-\s+SAP\.UGC", ""),
            (r"inscrito\s+no\s+CNPJ\s+nº\s+\[número\]", "inscrito no CNPJ nº 99.888.777/0001-00"),
            (r"\[Empresa/Pessoa\s+Física\],\s+\[qualificação\s+completa\]", BETA),
            (r"Joinville/SC,\s+_+\s+de\s+_+\s+de\s+_+",
             "Vila Exemplo/SC, 10 de março de 2027"),
            (r"\[Nome/Razão\s+Social\]\s+\[Representante\s+Legal\]\s+\[CPF/CNPJ\]",
             "BETA SERVIÇOS S.A."),
            (r"JOINVILLE", "VILA EXEMPLO"),
            (r"Joinville", "Vila Exemplo"),
        ),
    ),
}


def _ler(conteudo: bytes) -> str:
    """Texto do arquivo, com a marca [[pN]] no início de cada página de PDF."""
    if conteudo.startswith(b"%PDF-"):
        paginas = PdfReader(BytesIO(conteudo)).pages
        texto = "\n".join(f"[[p{i}]]\n{p.extract_text()}" for i, p in enumerate(paginas, start=1))
        return texto.replace("\xa0", " ").replace("\t", " ")
    with zipfile.ZipFile(BytesIO(conteudo)) as docx:
        if docx.getinfo("word/document.xml").file_size > TAMANHO_MAXIMO:
            raise ValueError("documento grande demais depois de descompactado")
        xml = docx.read("word/document.xml").decode("utf-8")
    xml = re.sub(r"</w:p>", "\n\n", re.sub(r"<w:br/>", "\n", xml))
    return html.unescape(re.sub(r"<[^>]+>", "", xml)).replace("\xa0", " ")


def impressao(conteudo: bytes) -> str:
    """Não muda com espaço nem com metadados do arquivo, só com o texto."""
    return hashlib.sha256("".join(_ler(conteudo).split()).encode()).hexdigest()


def conferir(nome: str, conteudo: bytes) -> bytes:
    if impressao(conteudo) != PUBLICOS[nome].impressao:
        raise ModeloMudou(f"{nome}: o texto mudou; releia o modelo e refaça o gabarito")
    return conteudo


def disponivel(nome: str) -> bool:
    return (MODELOS / PUBLICOS[nome].arquivo).exists()


def preenchido(nome: str) -> str:
    modelo = PUBLICOS[nome]
    try:
        conteudo = (MODELOS / modelo.arquivo).read_bytes()
    except FileNotFoundError:
        raise ModeloAusente(
            f"{nome}: rode `uv run python -m tests.fixtures.modelos_publicos`") from None
    texto = _ler(conferir(nome, conteudo))
    for padrao, novo in modelo.trocas:
        texto, vezes = re.subn(padrao, lambda _, n=novo: n, texto, flags=re.DOTALL)
        if not vezes:
            raise ValueError(f"{nome}: a troca {padrao!r} não achou nada")
    return re.sub(r"\[\[p\d+\]\]", "", texto)


# Começo de item, título em maiúsculas ou rótulo: daí em diante é outro parágrafo.
_NOVO = re.compile(
    r"\d+(?:\.\d+)*\.?\s|[a-z]\)|[IVX]+\s?[–.]\s|•|CLÁUSULA|[A-ZÀ-Ú][^a-zà-ú]{5,}(?<![.;])$"
    r"|[A-Z][\w ]{2,30}:\s")


def _paragrafos(texto: str) -> list[str]:
    """Junta as linhas que só a largura da página original separou."""
    saida = [""]
    for linha in (" ".join(x.split()) for x in texto.splitlines()):
        if not linha or _NOVO.match(linha) or _NOVO.match(saida[-1]) and saida[-1].isupper():
            saida.append(linha)
        elif saida[-1].endswith("-"):
            saida[-1] += linha
        else:
            saida[-1] = f"{saida[-1]} {linha}".strip()
    return [p for p in saida if p]


def gerar(nome: str) -> bytes:
    estilo = ParagraphStyle("p", fontName="Helvetica", fontSize=10.5, leading=15,
                            alignment=TA_JUSTIFY, spaceAfter=7)
    titulo = ParagraphStyle("t", parent=estilo, fontName="Helvetica-Bold")

    def rodape(pagina: canvas.Canvas, doc: BaseDocTemplate) -> None:
        pagina.setFont("Helvetica", 8)
        pagina.drawString(60, 30, PUBLICOS[nome].rodape)
        pagina.drawRightString(A4[0] - 60, 30, f"{doc.page}")

    saida = BytesIO()
    doc = BaseDocTemplate(saida, pagesize=A4, invariant=1, title="NDA fictício")
    quadro = Frame(60, 55, A4[0] - 120, A4[1] - 110, 0, 0, 0, 0)
    doc.addPageTemplates(PageTemplate(frames=[quadro], onPage=rodape))
    doc.build([Paragraph(escape(p), titulo if p.isupper() else estilo)
               for p in _paragrafos(preenchido(nome))])
    return saida.getvalue()


def baixar(cliente: httpx.Client) -> None:
    MODELOS.mkdir(exist_ok=True)
    for nome, modelo in PUBLICOS.items():
        if disponivel(nome):
            continue
        resposta = cliente.get(modelo.url)
        resposta.raise_for_status()
        if len(resposta.content) > TAMANHO_MAXIMO:
            raise ValueError(f"{nome}: arquivo grande demais")
        (MODELOS / modelo.arquivo).write_bytes(conferir(nome, resposta.content))
        print(f"{modelo.arquivo}: {modelo.autor}")


if __name__ == "__main__":
    with httpx.Client(follow_redirects=True, timeout=60) as c:
        sys.exit(baixar(c))
