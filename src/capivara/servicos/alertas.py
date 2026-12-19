"""Alertas de prazo, calculados e guardados. Nada é enviado nesta fase (D19 e D27).

Sem data confiável não há alerta: valor ausente ou malformado nunca é completado.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from capivara.llm.esquema import CampoExtraidoLLM, TipoCampo

ANTECEDENCIAS_FIM = (90, 60, 30)
ANTECEDENCIAS_DENUNCIA = (30,)
AVISO_PADRAO_DIAS = 30  # usado quando o contrato renova sozinho e não diz o prazo de aviso


@dataclass(frozen=True)
class AlertaDerivado:
    tipo: Literal["vigencia_fim", "janela_denuncia"]
    data_alvo: date  # quando avisar
    data_limite: date  # o que vence: fim da vigência ou último dia para denunciar
    status: Literal["provisorio", "ativo"]
    origem_prazo_aviso: Literal["contrato", "padrao"] | None = None
    canal: Literal["nenhum"] = "nenhum"


def derivar_alertas(
    campos: Iterable[CampoExtraidoLLM], revisados: bool, hoje: date
) -> list[AlertaDerivado]:
    valores = {c.campo: c.valor for c in campos}
    fim = _fim_da_vigencia(valores)
    if fim is None:
        return []

    status = "ativo" if revisados else "provisorio"
    alertas = [
        AlertaDerivado("vigencia_fim", alvo, fim, status)
        for alvo in _gatilhos(fim, ANTECEDENCIAS_FIM, hoje)
    ]
    if valores.get(TipoCampo.RENOVACAO_AUTOMATICA) == "true":
        aviso = _inteiro(valores.get(TipoCampo.PRAZO_AVISO_DENUNCIA_DIAS))
        origem = "padrao" if aviso is None else "contrato"
        limite = _dias_antes(fim, AVISO_PADRAO_DIAS if aviso is None else aviso)
        alertas += [
            AlertaDerivado("janela_denuncia", alvo, limite, status, origem)
            for alvo in _gatilhos(limite, ANTECEDENCIAS_DENUNCIA, hoje)
        ]
    return sorted(alertas, key=lambda a: a.data_alvo)


def fim_do_prazo(inicio: date, meses: int) -> date:
    """Último dia de um prazo em meses: a véspera do mesmo dia, `meses` depois.

    Se esse dia não existe (31 de fevereiro), conta a partir do dia 1º seguinte, como no
    Código Civil, art. 132, §3º. A véspera é a leitura mais cedo, e num alerta errar para
    cedo custa menos.
    """
    anos, mes = divmod(inicio.month - 1 + meses, 12)
    ano, mes = inicio.year + anos, mes + 1
    try:
        seguinte = date(ano, mes, inicio.day)
    except ValueError:
        # Só dias 29 a 31 faltam, e nunca em dezembro. Ano fora da faixa falha de novo aqui.
        seguinte = date(ano, mes + 1 if mes < 12 else 12, 1)
    return seguinte - timedelta(days=1)


def _fim_da_vigencia(valores: dict[TipoCampo, str | None]) -> date | None:
    if fim := _data(valores.get(TipoCampo.VIGENCIA_FIM)):
        return fim
    inicio = _data(valores.get(TipoCampo.VIGENCIA_INICIO))
    meses = _inteiro(valores.get(TipoCampo.VIGENCIA_MESES))
    if inicio is None or not meses:
        return None
    try:
        return fim_do_prazo(inicio, meses)
    except (ValueError, OverflowError):  # prazo absurdo, além do ano 9999
        return None


def _gatilhos(limite: date, antecedencias: tuple[int, ...], hoje: date) -> list[date]:
    if limite < hoje:
        return []
    futuros = [alvo for d in antecedencias if (alvo := _dias_antes(limite, d)) >= hoje]
    # Contrato que chega em cima da hora é o mais urgente: avisa já em vez de não avisar.
    return futuros or [hoje]


def _dias_antes(data: date, dias: int) -> date:
    try:
        return data - timedelta(days=dias)
    except OverflowError:
        return date.min


def _data(valor: str | None) -> date | None:
    try:
        return date.fromisoformat(valor) if valor else None
    except ValueError:
        return None


def _inteiro(valor: str | None) -> int | None:
    return int(valor) if valor and valor.isdecimal() else None
