"""NDAs fictícios com as dificuldades de contratos reais, uma por documento.

Nada aqui veio de contrato de verdade: empresas, pessoas e valores são inventados. O texto do
`longo` e do `duas_colunas` é o mesmo, para separar o efeito do layout do efeito do conteúdo.
"""

from io import BytesIO
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.enums import TA_JUSTIFY
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    BaseDocTemplate, Frame, PageBreak, PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from tests.fixtures.gerar_ndas import CLAUSULAS, PARTES_PJ, TITULOS

PARTES = (
    "Pelo presente instrumento particular, de um lado, ACME TECNOLOGIA LTDA, sociedade "
    "empresária limitada, inscrita no CNPJ sob o nº 99.888.777/0001-00, com sede na Avenida "
    "Paulista, 1000, São Paulo, SP, CEP 01310-100, neste ato representada por sua "
    "administradora, MARIA EXEMPLO DA SILVA, brasileira, engenheira, inscrita no CPF sob o nº "
    "123.456.789-09, doravante denominada REVELADORA;",
    "e, de outro lado, BETA SERVIÇOS S.A., sociedade por ações, inscrita no CNPJ sob o nº "
    "99.777.555/0001-01, com sede em São Paulo, SP, neste ato representada por seu diretor, "
    "JOÃO EXEMPLO DE SOUZA, brasileiro, contador, inscrito no CPF sob o nº 987.654.321-00, "
    "doravante denominada RECEPTORA, têm entre si justo e acordado o que segue.",
)

# Os trechos do gabarito são pedaços literais destes textos.
VIGENCIA = (
    "Este Acordo vigorará pelo prazo de 5 (cinco) anos, com início em 15 de março de 2027 e "
    "término em 14 de março de 2032"
)
SEM_RENOVACAO = "vedada a renovação automática ou tácita"
DENUNCIA = (
    "denunciado por qualquer das Partes, sem motivo, mediante aviso escrito com antecedência "
    "mínima de 3 (três) meses"
)
SIGILO = "subsistirão pelo prazo de 10 (dez) anos após o término deste Acordo"
MULTA = (
    "multa não compensatória de R$ 250.000,00 (duzentos e cinquenta mil reais) por evento de "
    "violação"
)
TETO = "a soma das multas aplicadas não excederá R$ 1.000.000,00 (um milhão de reais)"
DEFINICAO = (
    "Considera-se Informação Confidencial toda informação técnica, comercial, financeira, "
    "jurídica ou estratégica revelada pela REVELADORA"
)
EXCECOES = "Não se sujeitam ao dever de sigilo as informações que já eram de domínio público"
DEVOLUCAO = "devolverá ou destruirá, no prazo de 15 (quinze) dias"
ARBITRAGEM = "será resolvida por arbitragem, com sede em São Paulo, SP"

# Vários números são iscas: 48 horas, 6 meses, R$ 15.000,00, 24 meses, R$ 2.000.000,00.
# Não há cláusula de cessão nem de sucessão.
LONGO = [
    ("Das definições", [
        f"{DEFINICAO}, por escrito, verbalmente, por meio eletrônico ou por inspeção de suas "
        "instalações, esteja ou não identificada como sigilosa, incluindo códigos-fonte, "
        "especificações, planilhas de custos, listas de clientes, estudos de mercado e planos "
        "de negócio relativos ao Projeto Horizonte.",
        "Projeto Horizonte é o estudo de viabilidade de uma plataforma de rastreamento de "
        "cargas, com investimento estimado em R$ 3.200.000,00 (três milhões e duzentos mil "
        "reais), cuja contratação dependerá de instrumento próprio e não decorre deste Acordo.",
        "Representantes são os administradores, empregados, consultores e auditores da "
        "RECEPTORA que precisem conhecer a Informação Confidencial para avaliar o Projeto.",
    ]),
    ("Do objeto", [
        "Este Acordo disciplina o tratamento da Informação Confidencial trocada durante a "
        "avaliação do Projeto Horizonte, estimada em 8 (oito) meses. A conclusão da avaliação, "
        "em qualquer sentido, não altera as obrigações aqui assumidas.",
        "Nenhuma das Partes fica obrigada a celebrar negócio futuro, nem a indenizar a outra "
        "pelas despesas que esta tiver com estudos, viagens, protótipos ou assessoria.",
    ]),
    ("Das obrigações da receptora", [
        "A RECEPTORA usará a Informação Confidencial somente para avaliar o Projeto Horizonte, "
        "com o mesmo cuidado que dedica às suas próprias informações sensíveis e, em nenhuma "
        "hipótese, com cuidado inferior ao que se espera de uma empresa diligente do seu setor.",
        "O acesso será restrito aos Representantes, que deverão assinar termo individual de "
        "ciência antes de receber qualquer documento. A RECEPTORA manterá a lista atualizada "
        "dessas pessoas e responderá pelos atos delas como se fossem seus.",
        "É vedado à RECEPTORA copiar, resumir, traduzir, descompilar ou submeter a engenharia "
        "reversa os materiais recebidos, salvo na medida estritamente necessária à avaliação e "
        "mediante registro de cada cópia produzida.",
    ]),
    ("Das exceções", [
        f"{EXCECOES} na data da revelação, que tenham sido obtidas licitamente de terceiro sem "
        "dever de segredo ou que a RECEPTORA comprove ter desenvolvido de forma independente.",
        "Se a revelação for exigida por autoridade competente, a RECEPTORA avisará a REVELADORA "
        "em até 2 (dois) dias úteis, para que esta possa buscar a medida de proteção cabível, e "
        "entregará apenas a parcela legalmente exigida.",
    ]),
    ("Da segurança da informação", [
        "A RECEPTORA adotará controle de acesso por usuário, cifragem em trânsito e em repouso, "
        "registro de eventos e cópias de segurança protegidas. Os registros de acesso serão "
        "conservados por 6 (seis) meses, contados de cada evento.",
        "Qualquer incidente que envolva Informação Confidencial será comunicado à REVELADORA "
        "em até 48 (quarenta e oito) horas, com a descrição dos dados afetados, das medidas de "
        "contenção e das pessoas responsáveis pela apuração.",
    ]),
    ("Dos dados pessoais", [
        "Se a Informação Confidencial contiver dados pessoais, as Partes observarão a Lei nº "
        "13.709, de 14 de agosto de 2018, tratando apenas o mínimo necessário e atendendo às "
        "solicitações dos titulares no prazo legal.",
        "É proibido o uso desses dados para treinar modelos, formar perfis ou enriquecer bases "
        "próprias, ainda que de forma agregada, sem autorização escrita e específica.",
    ]),
    ("Da auditoria", [
        "A REVELADORA poderá verificar o cumprimento deste Acordo uma vez a cada 12 (doze) "
        "meses, em horário comercial e com aviso de 10 (dez) dias úteis. O custo da "
        "verificação caberá à REVELADORA até o limite de R$ 15.000,00 (quinze mil reais).",
        "Constatada irregularidade, a RECEPTORA apresentará plano de correção em 5 (cinco) "
        "dias úteis, sem prejuízo das demais consequências previstas neste instrumento.",
    ]),
    ("Da propriedade intelectual", [
        "A revelação não transfere nem licencia patente, marca, direito autoral ou segredo de "
        "negócio. Melhorias desenvolvidas a partir da Informação Confidencial pertencerão à "
        "REVELADORA, salvo ajuste escrito em sentido diverso.",
    ]),
    ("Da vigência", [
        f"{VIGENCIA}, {SEM_RENOVACAO}. A continuidade da relação após essa data dependerá de "
        "novo instrumento, assinado por ambas as Partes, não bastando a troca de mensagens nem "
        "a tolerância no uso das informações.",
    ]),
    ("Do encerramento antecipado", [
        f"Este Acordo poderá ser {DENUNCIA}, hipótese em que a RECEPTORA cessará de imediato o "
        "uso da Informação Confidencial.",
        "A violação de qualquer obrigação autoriza a resolução imediata, por simples "
        "comunicação, sem necessidade de interpelação judicial ou de prazo de cura.",
    ]),
    ("Da sobrevivência das obrigações", [
        f"As obrigações de sigilo {SIGILO}, seja qual for a causa do encerramento. Quanto aos "
        "segredos de negócio, perdurarão enquanto a informação conservar essa natureza.",
    ]),
    ("Da devolução dos materiais", [
        f"Encerrado o Acordo, ou a pedido da REVELADORA, a RECEPTORA {DEVOLUCAO}, todos os "
        "materiais que contenham Informação Confidencial, inclusive cópias, resumos e "
        "anotações, e entregará declaração assinada que confirme a providência.",
    ]),
    ("Da não contratação", [
        "Durante a avaliação do Projeto e nos 24 (vinte e quatro) meses seguintes, nenhuma das "
        "Partes contratará empregado da outra que tenha participado das tratativas, exceto em "
        "resposta espontânea a anúncio dirigido ao público em geral.",
    ]),
    ("Das consequências do descumprimento", [
        f"A violação do dever de sigilo sujeitará a RECEPTORA ao pagamento de {MULTA}, sem "
        "prejuízo da apuração de perdas e danos que superem esse montante.",
        f"Para os fins do item anterior, {TETO} em todo o período de vigência.",
        "A RECEPTORA manterá seguro de responsabilidade civil com cobertura mínima de R$ "
        "2.000.000,00 (dois milhões de reais), cuja apólice será apresentada quando solicitada.",
    ]),
    ("Das comunicações", [
        "Os avisos previstos neste Acordo serão enviados por escrito aos endereços do "
        "preâmbulo ou por correio eletrônico com confirmação de leitura, e se considerarão "
        "recebidos no primeiro dia útil seguinte à confirmação.",
    ]),
    ("Das disposições gerais", [
        "A tolerância de uma Parte com o descumprimento da outra não importa renúncia nem "
        "novação. A invalidade de uma disposição não prejudica as demais, que serão "
        "interpretadas de modo a preservar a intenção original.",
        "Qualquer alteração exigirá termo aditivo assinado pelas Partes. Este instrumento "
        "substitui entendimentos anteriores sobre a mesma matéria, verbais ou escritos.",
    ]),
    ("Da solução de controvérsias", [
        f"Toda controvérsia oriunda deste Acordo {ARBITRAGEM}, em português e segundo a lei "
        "brasileira, por três árbitros nomeados conforme o regulamento da câmara escolhida.",
    ]),
]

# Anexos também têm prazos e valores, que não são os do acordo.
ANEXOS = [
    ("ANEXO I - TERMO INDIVIDUAL DE CIÊNCIA (MODELO)", [
        "Eu, ____________________, inscrito no CPF sob o nº ____________________, declaro que "
        "li o Acordo de Confidencialidade firmado entre a REVELADORA e a RECEPTORA e que "
        "conheço as obrigações que dele resultam para mim.",
        "Comprometo-me a usar os materiais recebidos apenas nas atividades que me forem "
        "atribuídas, a não os guardar em equipamento pessoal e a devolvê-los no último dia de "
        "trabalho no Projeto.",
        "Este termo individual vale por 2 (dois) anos, a contar da minha assinatura, e deverá "
        "ser renovado se eu continuar com acesso aos materiais depois desse prazo.",
        "Estou ciente de que o descumprimento pode acarretar medida disciplinar e o "
        "ressarcimento de equipamentos extraviados, fixado em R$ 4.500,00 (quatro mil e "
        "quinhentos reais) por unidade.",
        "Local e data: ____________________. Assinatura: ____________________.",
    ]),
    ("ANEXO II - REQUISITOS MÍNIMOS DE SEGURANÇA", [
        "Senhas terão ao menos 14 caracteres e serão trocadas se houver suspeita de vazamento. "
        "O acesso remoto exigirá segundo fator de autenticação, sem exceção para diretores, "
        "prestadores de serviço ou contas de emergência.",
        "Contas sem uso por 30 (trinta) dias serão bloqueadas. Contas de pessoas desligadas "
        "serão encerradas no mesmo dia, com revogação das sessões abertas e das chaves de "
        "acesso emitidas em nome delas.",
        "Arquivos em trânsito usarão canal cifrado. É proibido o envio de materiais por "
        "aplicativo de mensagens, por conta particular de correio eletrônico ou por serviço de "
        "armazenamento não homologado pela REVELADORA.",
        "Cópias de segurança serão cifradas, testadas a cada 3 (três) meses e mantidas em local "
        "distinto do ambiente principal, com registro de quem as acessou e por qual motivo.",
        "Correções críticas de segurança serão aplicadas em até 7 (sete) dias da publicação. As "
        "demais seguirão calendário mensal, documentado e disponível para verificação.",
        "Equipamentos terão disco cifrado, bloqueio de tela após 5 (cinco) minutos e proteção "
        "contra programas maliciosos. A perda de equipamento será tratada como incidente.",
        "Impressões serão evitadas. Quando indispensáveis, ficarão em armário com chave e serão "
        "fragmentadas ao fim do uso, com anotação da data e do responsável pela destruição.",
        "O ambiente de testes não conterá dados reais. Se a reprodução de um defeito exigir "
        "dado real, ele será mascarado antes da cópia e apagado assim que o defeito for sanado.",
        "Os registros de eventos indicarão usuário, data, hora, origem e operação realizada, e "
        "serão protegidos contra alteração, inclusive por administradores do sistema.",
    ]),
]

QUADRO = [
    ["1. Início", "01/02/2027"],
    ["2. Término", "31/01/2029"],
    ["3. Prazo de vigência", "24 meses"],
    ["4. Renovação", "Automática, por igual período"],
    ["5. Aviso para não renovar", "45 dias"],
    ["6. Sigilo após o término", "5 anos"],
    ["7. Multa por descumprimento", "R$ 80.000,00"],
    ["8. Limite total das multas", "R$ 160.000,00"],
]
REMISSIVAS = {
    "vigencia": (
        "O prazo do Acordo é o dos itens 1 a 3 do Quadro Resumo, e sua renovação segue os "
        "itens 4 e 5."
    ),
    "sigilo_pos_termino": (
        "O dever de sigilo continua após o término pelo prazo do item 6 do Quadro Resumo."
    ),
    "penalidade": (
        "O descumprimento sujeita a parte infratora à multa do item 7 do Quadro Resumo, "
        "observado o limite do item 8."
    ),
}
# O quadro diz 24 meses e R$ 80.000,00. O corpo diz outra coisa.
CONTRADITORIAS = {
    "vigencia": (
        "O presente acordo vigorará por 36 (trinta e seis) meses, contados da data de início "
        "indicada no Quadro Resumo, renovando-se conforme os itens 4 e 5."
    ),
    "penalidade": (
        "O descumprimento sujeita a parte infratora a multa de R$ 8.000,00 (oito mil reais), "
        "observado o limite do item 8 do Quadro Resumo."
    ),
}
# Números só por extenso, ordem indireta e títulos que não ajudam.
CONFUSAS = {
    "definicao_confidencial": (
        "Por reservado se haverá tudo quanto uma parte der a conhecer à outra em razão das "
        "tratativas, seja dado técnico, comercial ou financeiro, ainda que não o advirta."
    ),
    "excecoes": (
        "Não se dirá que não é público aquilo que, sem culpa da RECEPTORA, já o era, nem se "
        "lhe exigirá segredo do que por ordem de juiz deva revelar."
    ),
    "vigencia": (
        "Terá o ajuste duração de dois anos, principiando em primeiro de fevereiro de dois mil "
        "e vinte e sete, e, findo o prazo, no silêncio das partes, reputar-se-á prorrogado por "
        "iguais e sucessivos períodos, salvo se uma delas manifestar à outra, com trinta dias "
        "de antecedência, o desígnio de não prosseguir."
    ),
    "rescisao": (
        "A qualquer tempo será lícito a qualquer das partes dar por findo o ajuste, bastando "
        "que o comunique por escrito à outra."
    ),
    "sigilo_pos_termino": (
        "O dever de segredo sobrevive ao ajuste por um lustro, isto é, por cinco anos contados "
        "de seu fim."
    ),
    "devolucao": (
        "Findo o ajuste, restituir-se-á em dez dias o que houver sido entregue, ou se provará "
        "que foi destruído."
    ),
    "penalidade": (
        "Quem faltar ao prometido pagará à outra parte vinte por cento do valor do contrato "
        "principal, não comportando tal sanção limite algum."
    ),
    "foro": (
        "Das questões que daqui nascerem conhecerá o juízo da Comarca de São Paulo, com "
        "renúncia a qualquer outro."
    ),
    "cessao": (
        "É defeso a qualquer das partes transferir a outrem a posição que ocupa neste ajuste "
        "sem que a outra o consinta por escrito."
    ),
}
FECHO = "E, por estarem de acordo, as partes assinam o presente instrumento."

_CORPO = ParagraphStyle("c", fontName="Helvetica", fontSize=11, leading=17,
                        alignment=TA_JUSTIFY, spaceAfter=9)
# Com este espaço, a quebra de página cai no meio da cláusula da multa (há teste disso).
_ESPACADO = ParagraphStyle("e", parent=_CORPO, fontSize=12, leading=24.5, spaceAfter=12)
_MIUDO = ParagraphStyle("m", parent=_CORPO, fontSize=8.5, leading=11, spaceAfter=5)


def _moldura(pagina: canvas.Canvas, doc: BaseDocTemplate) -> None:
    """Cabeçalho e rodapé em toda página: entram no meio das cláusulas que a atravessam."""
    pagina.setFont("Helvetica", 8)
    pagina.drawString(60, A4[1] - 35, "CONFIDENCIAL - Acordo nº 114/2027 - Projeto Horizonte")
    pagina.drawCentredString(A4[0] / 2, 30, f"Página {doc.page}")


def _documento(itens: list, colunas: int = 1) -> bytes:
    saida = BytesIO()
    margem, vao = 60, 20
    largura = (A4[0] - 2 * margem - vao * (colunas - 1)) / colunas
    quadros = [
        Frame(margem + i * (largura + vao), 55, largura, A4[1] - 110, 0, 0, 0, 0)
        for i in range(colunas)
    ]
    doc = BaseDocTemplate(saida, pagesize=A4, invariant=1, title="NDA sintético")
    doc.addPageTemplates(PageTemplate(frames=quadros, onPage=_moldura))
    doc.build(itens)
    return saida.getvalue()


def _longo(estilo: ParagraphStyle, colunas: int) -> bytes:
    titulo = ParagraphStyle("t", parent=estilo, fontName="Helvetica-Bold")
    itens = [Paragraph("ACORDO DE CONFIDENCIALIDADE", titulo)]
    itens += [Paragraph(p, estilo) for p in PARTES]
    for n, (nome, paragrafos) in enumerate(LONGO, start=1):
        itens.append(Paragraph(f"CLÁUSULA {n} - {nome.upper()}", titulo))
        itens += [Paragraph(f"{n}.{i}. {p}", estilo) for i, p in enumerate(paragrafos, start=1)]
    itens.append(Paragraph(FECHO, estilo))
    for nome, paragrafos in ANEXOS:
        itens += [PageBreak() if colunas == 1 else Spacer(1, 8), Paragraph(nome, titulo)]
        itens += [Paragraph(f"{i}. {p}", estilo) for i, p in enumerate(paragrafos, start=1)]
    return _documento(itens, colunas)


def longo() -> bytes:
    return _longo(_ESPACADO, colunas=1)


def duas_colunas() -> bytes:
    return _longo(_MIUDO, colunas=2)


def _com_clausulas(clausulas: dict[str, str], quadro: list[list[str]] | None = None) -> bytes:
    titulo = ParagraphStyle("t", parent=_CORPO, fontName="Helvetica-Bold")
    itens = [Paragraph("ACORDO DE CONFIDENCIALIDADE", titulo), Paragraph(PARTES_PJ, _CORPO)]
    if quadro:
        tabela = Table(quadro, colWidths=[200, 240])
        tabela.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]))
        itens += [Paragraph("QUADRO RESUMO", titulo), tabela, Spacer(1, 12)]
    for n, texto in enumerate(clausulas.values(), start=1):
        itens.append(Paragraph(f"{n}. {texto}", _CORPO))
    itens.append(Paragraph(FECHO, _CORPO))
    return _documento(itens)


def quadro_resumo() -> bytes:
    return _com_clausulas(CLAUSULAS | REMISSIVAS, QUADRO)


def contraditorio() -> bytes:
    # Com uma data de término no quadro, um dos dois prazos venceria a disputa.
    quadro = [QUADRO[0], ["2. Término", "Ao fim do prazo de vigência"], *QUADRO[2:]]
    return _com_clausulas(CLAUSULAS | REMISSIVAS | CONTRADITORIAS, quadro)


def redacao_confusa() -> bytes:
    return _com_clausulas(CONFUSAS)


def _ruido(texto: str) -> str:
    """Erros típicos de OCR, sempre os mesmos."""
    for certo, errado in (("00", "O0"), ("rn", "m"), ("ção", "cao"), ("1", "l"), ("ii", "n")):
        texto = texto.replace(certo, errado)
    return texto


def _quebrar(texto: str, fonte: ImageFont.FreeTypeFont, largura: int) -> list[str]:
    linhas, atual = [], ""
    for palavra in texto.split():
        if fonte.getlength(f"{atual} {palavra}") > largura:
            linhas.append(atual)
            atual = palavra
        else:
            atual = f"{atual} {palavra}".strip()
    return [*linhas, atual, ""]


def escaneado_com_ocr() -> bytes:
    """Foto do contrato com texto invisível por cima. O modelo vê a foto; o código lê o OCR."""
    fonte = ImageFont.truetype(
        str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"), 24)
    blocos = ["ACORDO DE CONFIDENCIALIDADE", PARTES_PJ]
    blocos += [f"CLÁUSULA {n} - {TITULOS[t]}. {x}" for n, (t, x) in enumerate(CLAUSULAS.items(), 1)]
    linhas = [linha for b in [*blocos, FECHO] for linha in _quebrar(b, fonte, 1000)]

    saida = BytesIO()
    pagina = canvas.Canvas(saida, pagesize=A4, invariant=1)
    escala = A4[0] / 1240
    for inicio in range(0, len(linhas), 44):
        imagem = Image.new("L", (1240, 1754), 244)
        desenho = ImageDraw.Draw(imagem)
        camada = pagina.beginText()
        camada.setTextRenderMode(3)  # invisível
        camada.setFont("Helvetica", 9)
        for i, linha in enumerate(linhas[inicio:inicio + 44]):
            y = 110 + i * 34
            desenho.text((120, y), linha, fill=50, font=fonte)
            camada.setTextOrigin(120 * escala, A4[1] - (y + 24) * escala)
            camada.textOut(_ruido(linha))
        torta = imagem.rotate(0.6, fillcolor=244, resample=Image.Resampling.BICUBIC)
        pagina.drawImage(ImageReader(torta), 0, 0, *A4)
        pagina.drawText(camada)
        pagina.showPage()
    pagina.save()
    return saida.getvalue()
