"""Respostas certas dos NDAs públicos. Escritas em 2026-12-20, ANTES de o modelo ver os textos.

Mudar algo aqui depois de medir é mudar a régua: só com o motivo registrado no design (D35). Em D39, os
prazos indeterminados deixaram de ser "não consta", porque o formato passou a aceitá-los.

Estes textos são mais vagos que os fictícios. Onde um leitor cuidadoso poderia ler de dois jeitos,
`discutiveis` e os valores múltiplos aceitam os dois, e o comentário diz por quê.
"""

from functools import partial

from capivara.llm.esquema import INDETERMINADO
from tests.fixtures.modelos_publicos import PUBLICOS, gerar
from tests.gabarito import NADA, Caso, Esperado, unico

_ACME, _BETA, _SEM_DOCUMENTO = "99888777000100", "99777555000101", ""
_VAGA = ("ambigua",)  # a cláusula existe, mas não diz a obrigação concreta
_TALVEZ = ("ambigua", "ausente")  # dá até para dizer que o documento não trata do assunto

# Nenhum dos cinco prevê multa em dinheiro: só perdas e danos ou "sanções".
_SEM_MULTA = {"valor_multa": NADA, "multa_tem_teto": NADA}

_CASOS = {
    "publico_ufg": Caso(
        gerar=partial(gerar, "publico_ufg"),
        campos=_SEM_MULTA | {
            # Vale "na data de sua assinatura", e a data está escrita no fecho.
            "vigencia_inicio": unico("2027-03-10", "Goiânia, Goiás, 10 de março de 2027"),
            "vigencia_fim": NADA,  # só por cálculo
            "vigencia_meses": unico("24", "com vigência de 24 (vinte e quatro) meses"),
            # Prorroga só por aditivo: "não" e "não trata" são leituras aceitáveis.
            "renovacao_automatica": Esperado(
                ("false", None), "estender este prazo mediante a assinatura de um aditivo"),
            "prazo_sigilo_meses": unico("60", "perdurará pelo prazo de 5 (cinco) anos"),
            "prazo_aviso_denuncia_dias": NADA,  # isca: 15 dias úteis para enviar a publicação
        },
        trechos={
            "definicao_confidencial":
                "as Informações a serem tratadas como confidenciais compreendem inclusive",
            "excecoes": "somente são excludentes das obrigações de confidencialidade",
            "vigencia": "com vigência de 24 (vinte e quatro) meses",
            "rescisao": "O presente Acordo poderá ser extinto:",
            "sigilo_pos_termino":
                "A extinção do Acordo não afasta a obrigação de confidencialidade",
            "devolucao": "a retornar prontamente a Informação revelada",
            "penalidade": "responderá pelos danos comprovadamente decorrentes de sua conduta",
            "foro": "fica eleito o foro da Justiça Federal",
            "cessao": "não será cedido ou, de qualquer outro modo, transferido",
        },
        # O sigilo conta do contato com a informação, não do término. A cessão só aparece no
        # anexo, que é um termo individual do pesquisador.
        discutiveis={"penalidade": _VAGA, "sigilo_pos_termino": _VAGA, "cessao": _TALVEZ},
    ),
    "publico_pge_sp": Caso(
        gerar=partial(gerar, "publico_pge_sp"),
        campos=_SEM_MULTA | {
            "vigencia_inicio": NADA,  # "na data da assinatura digital", sem data escrita
            "vigencia_fim": NADA,
            "vigencia_meses": unico("36", "permanecerão em vigor por 3 (três) anos"),
            "renovacao_automatica": NADA,
            "prazo_sigilo_meses": unico(
                INDETERMINADO, "por tempo indeterminado, salvo acordo em contrário"),
            "prazo_aviso_denuncia_dias": unico(
                "30", "com antecedência mínima de 30 (trinta) dias"),
        },
        trechos={
            "definicao_confidencial":
                "Somente serão consideradas INFORMAÇÕES CONFIDENCIAIS as que forem expressamente",
            "excecoes": "As obrigações de confidencialidade e sigilo não se aplicarão",
            "vigencia": "permanecerão em vigor por 3 (três) anos",
            "rescisao": "Este ACORDO pode ser extinto por escrito por qualquer uma das PARTES",
            "sigilo_pos_termino": "por tempo indeterminado, salvo acordo em contrário",
            "devolucao": "concorda em destruir todas as cópias",
            "penalidade": "responderá pelos danos comprovadamente causados",
            "foro": "elegem o foro da Comarca da Capital do Estado de São Paulo",
        },
        # A mesma cláusula diz que o sigilo dura 3 anos e que é por tempo indeterminado.
        discutiveis={"penalidade": _VAGA, "sigilo_pos_termino": _VAGA, "vigencia": _VAGA},
    ),
    "publico_unicamp": Caso(
        gerar=partial(gerar, "publico_unicamp"),
        partes=frozenset({_BETA, _SEM_DOCUMENTO}),  # o modelo não traz o CNPJ da titular
        campos=_SEM_MULTA | {
            "vigencia_inicio": unico("2027-04-01", "Campinas, 1º de abril de 2027"),
            "vigencia_fim": NADA,
            "vigencia_meses": unico("60", "período de 05 (cinco) anos, contados da assinatura"),
            "renovacao_automatica": NADA,
            # Os 5 anos são do sigilo e da vigência ao mesmo tempo.
            "prazo_sigilo_meses": Esperado(
                ("60", None), "período de 05 (cinco) anos, contados da assinatura"),
            "prazo_aviso_denuncia_dias": NADA,  # isca: 5 dias para avisar de ordem judicial
        },
        trechos={
            "definicao_confidencial":
                "todas as informações relacionadas ao PROPÓSITO, fornecidas pela ACME",
            "excecoes": "A RECEPTORA não se obrigará a preservar",
            "vigencia": "período de 05 (cinco) anos, contados da assinatura",
            "rescisao": "a critério da ACME, a resilição do presente Instrumento",
            "sigilo_pos_termino": "subsistirão por um período de 05 (cinco) anos",
            "devolucao": "deverão ser devolvidas ou destruídas",
            "penalidade": "cabendo a ela suportar os prejuízos aos quais deu causa",
            "foro": "Fica eleito o Foro da Comarca de Campinas",
            "cessao": "não será cedido ou de qualquer outro modo transferido",
        },
        # Só há saída antecipada por incidente de dados, e nenhum prazo conta do término.
        discutiveis={"penalidade": _VAGA, "rescisao": _TALVEZ, "sigilo_pos_termino": _TALVEZ},
    ),
    "publico_usp": Caso(
        gerar=partial(gerar, "publico_usp"),
        campos=_SEM_MULTA | {
            # O termo não fala em vigência: só em sigilo "a partir da data de assinatura".
            "vigencia_inicio": Esperado(
                ("2027-03-10", None), "São Paulo, 10 de março de 2027"),
            "vigencia_fim": NADA,
            "vigencia_meses": Esperado(
                ("60", None), "manter sigilo por um período de 5 (cinco) anos"),
            "renovacao_automatica": NADA,
            "prazo_sigilo_meses": unico("60", "manter sigilo por um período de 5 (cinco) anos"),
            "prazo_aviso_denuncia_dias": unico(
                "15", "com antecedência mínima de 15 (quinze) dias"),
        },
        trechos={
            "definicao_confidencial": "sobre todas as informações técnicas e documentos",
            "excecoes": "excetuando-se aquelas que",
            "vigencia": "por um período de 5 (cinco) anos, a partir da data de assinatura",
            "rescisao": "O presente instrumento poderá ser rescindido por qualquer das partes",
            "sigilo_pos_termino": "mantida a obrigação de confidencialidade pelo prazo previsto",
            "devolucao": "devolver prontamente à outra parte ou destruir com segurança",
            "penalidade": "fica sujeita às sanções civis e penais",
            "foro": "Fica eleito o Foro da Comarca de São Paulo",
        },
        discutiveis={
            "penalidade": _VAGA, "definicao_confidencial": _VAGA, "vigencia": _TALVEZ,
            "sigilo_pos_termino": _VAGA,
        },
    ),
    "publico_joinville": Caso(
        gerar=partial(gerar, "publico_joinville"),
        campos=_SEM_MULTA | {  # isca: "multas aplicadas por órgãos reguladores"
            # Não diz quando começa a valer.
            "vigencia_inicio": Esperado(
                (None, "2027-03-10"), None),
            "vigencia_fim": NADA,
            "vigencia_meses": unico(
                INDETERMINADO, "permanecem válidas por prazo indeterminado"),
            "renovacao_automatica": NADA,
            "prazo_sigilo_meses": unico(
                INDETERMINADO, "permanecem válidas por prazo indeterminado"),
            "prazo_aviso_denuncia_dias": NADA,
        },
        trechos={
            "definicao_confidencial":
                "considera-se informações confidenciais todos os dados pessoais",
            "vigencia": "permanecem válidas por prazo indeterminado",
            "sigilo_pos_termino": "subsistindo mesmo após o término do contrato",
            "penalidade": "às penalidades contratuais previstas no instrumento principal",
            "foro": "Fica eleito o foro da Comarca de Vila Exemplo",
        },
        # A rescisão citada é a do contrato principal, e não a deste termo.
        discutiveis={"penalidade": _VAGA, "vigencia": _VAGA, "rescisao": _VAGA},
    ),
}
assert _CASOS.keys() == PUBLICOS.keys()
CASOS_PUBLICOS = _CASOS
