"""Extrações escritas à mão para os NDAs sintéticos.

Provisórias: a Tarefa 12 grava respostas reais do modelo no lugar destas.
"""

from typing import Any

from tests.fixtures.gerar_ndas import CLAUSULAS

VIGENCIA = CLAUSULAS["vigencia"]


def _campo(campo: str, valor: str | None, trecho: str | None) -> dict[str, Any]:
    return {"campo": campo, "valor": valor, "trecho_fonte": trecho, "pagina": 1 if trecho else None}


def nda_completo() -> dict[str, Any]:
    return {
        "partes": [
            {"tipo_pessoa": "PJ", "nome_razao_social": "ACME TECNOLOGIA LTDA",
             "documento": "99888777000100", "papel_contrato": "reveladora", "cep": "01310100",
             "trecho_fonte": "ACME TECNOLOGIA LTDA, pessoa jurídica de direito privado",
             "pagina": 1},
            {"tipo_pessoa": "PJ", "nome_razao_social": "BETA SERVIÇOS S.A.",
             "documento": "99777555000101", "papel_contrato": "receptora", "cep": None,
             "trecho_fonte": "BETA SERVIÇOS S.A., pessoa jurídica de direito privado",
             "pagina": 1},
        ],
        "campos": [
            _campo("vigencia_inicio", "2026-12-01", "com início em 1º de dezembro de 2026"),
            _campo("vigencia_fim", "2028-11-30", "término em 30 de novembro de 2028"),
            _campo("vigencia_meses", "24", "vigorará por 24 (vinte e quatro) meses"),
            _campo("renovacao_automatica", "true", "renovando-se automaticamente por igual período"),
            _campo("prazo_sigilo_meses", "36",
                   "permanecerão em vigor por 36 (trinta e seis) meses após o término"),
            _campo("prazo_aviso_denuncia_dias", "60",
                   "antecedência mínima de 60 (sessenta) dias"),
            _campo("valor_multa", "50000.00", "multa de R$ 50.000,00 (cinquenta mil reais)"),
            _campo("multa_tem_teto", "true",
                   "limitada a esse valor a soma de todas as penalidades"),
        ],
        "clausulas": [
            {"clausula_tipo": tipo, "presente": "presente", "risco_detectado": None,
             "trecho_fonte": texto, "pagina": 1}
            for tipo, texto in CLAUSULAS.items()
        ],
    }
