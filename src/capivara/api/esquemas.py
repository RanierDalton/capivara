"""Formato das respostas. Todo texto que sai daqui passa pela máscara de CPF (D15)."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from capivara.crypto.envelope import decifrar_texto
from capivara.crypto.pii import mascarar_cpf_em_texto
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, Contrato, Parte, ScoreRisco, ValidacaoCadastral,
)

AVISO = (
    "Triagem automatizada: aponta pontos de atenção e não substitui avaliação jurídica."  # D10
)


class ContratoRecebido(BaseModel):
    id: UUID
    status: str


class ValidacaoSaida(BaseModel):
    fonte: str
    situacao: str
    data_consulta: datetime
    detalhes: dict[str, Any]


class ParteSaida(BaseModel):
    id: UUID
    tipo_pessoa: str
    nome: str | None
    documento: str | None
    papel: str | None
    trecho_fonte: str | None
    pagina: int | None
    ancoragem: str | None
    validacao: ValidacaoSaida | None


class CampoSaida(BaseModel):
    id: UUID
    campo: str
    valor: str | None
    trecho_fonte: str | None
    pagina: int | None
    ancoragem: str | None
    conferencia: str | None
    revisado_por_humano: bool


class ClausulaSaida(BaseModel):
    id: UUID
    clausula_tipo: str
    presente: str
    comentario_do_modelo: str | None  # não entra no score (D25)
    trecho_fonte: str | None
    pagina: int | None
    ancoragem: str | None
    revisado_por_humano: bool


class AlertaSaida(BaseModel):
    tipo: str
    data_alvo: date
    data_limite: date
    origem_prazo_aviso: str | None
    status: str


class PenalidadeSaida(BaseModel):
    dimensao: str
    regra: str
    fator: str
    pontos: float
    fonte: str
    parte: int | None


class ScoreSaida(BaseModel):
    """Risco de 0 (limpo) a 100 (pior). Dimensão nula não foi avaliada."""

    risco_composto: float
    faixa: str
    faixa_minima_por: str | None
    bloqueio_critico: bool
    risco_cadastral: float | None
    risco_contratual: float
    risco_judicial: float | None
    risco_sancoes: float | None
    dimensoes_ausentes: list[str]
    pesos_usados: dict[str, float]
    penalidades: list[PenalidadeSaida]
    data_calculo: datetime
    versao_modelo_score: str
    hash_config_score: str
    aviso: str = AVISO

    @classmethod
    def de(cls, s: ScoreRisco) -> "ScoreSaida":
        return cls(
            risco_composto=s.score_composto, faixa=s.faixa, risco_cadastral=s.score_cadastral,
            risco_contratual=s.score_contratual, risco_judicial=s.score_judicial,
            risco_sancoes=s.score_sancoes, data_calculo=s.data_calculo,
            versao_modelo_score=s.versao_modelo_score, hash_config_score=s.hash_config_score,
            **s.breakdown,
        )


class ContratoSaida(BaseModel):
    id: UUID
    tipo: str
    status: str
    erro_motivo: str | None
    data_upload: datetime
    partes: list[ParteSaida]
    campos: list[CampoSaida]
    clausulas: list[ClausulaSaida]
    score: ScoreSaida | None
    alertas: list[AlertaSaida]


def montar_contrato(
    c: Contrato, partes: list[tuple[Parte, ValidacaoCadastral | None]],
    campos: list[CampoExtraido], clausulas: list[AnaliseClausula], score: ScoreRisco | None,
    alertas: list[Alerta], dek: bytes | None,
) -> ContratoSaida:
    def abrir(blob: bytes | None) -> str | None:
        if blob is None or dek is None:
            return None
        return mascarar_cpf_em_texto(decifrar_texto(blob, dek))

    return ContratoSaida(
        id=c.id, tipo=c.tipo, status=c.status, erro_motivo=c.erro_motivo,
        data_upload=c.data_upload,
        partes=[
            ParteSaida(
                id=p.id, tipo_pessoa=p.tipo_pessoa,
                nome=p.nome_razao_social or abrir(p.nome_cifrado),
                documento=p.cnpj or p.cpf_mascarado, papel=p.papel_contrato,
                trecho_fonte=abrir(p.trecho_fonte), pagina=p.pagina, ancoragem=p.ancoragem,
                validacao=v and ValidacaoSaida(
                    fonte=v.fonte, situacao=v.situacao, data_consulta=v.data_consulta,
                    detalhes=v.resultado_bruto,
                ),
            )
            for p, v in partes
        ],
        campos=[
            CampoSaida(
                id=x.id, campo=x.campo,
                valor=abrir(x.valor_corrigido) or abrir(x.valor_extraido),
                trecho_fonte=abrir(x.trecho_fonte), pagina=x.pagina, ancoragem=x.ancoragem,
                conferencia=x.conferencia, revisado_por_humano=x.revisado_por_humano,
            )
            for x in campos
        ],
        clausulas=[
            ClausulaSaida(
                id=x.id, clausula_tipo=x.clausula_tipo,
                presente=x.presente_corrigido or x.presente,
                comentario_do_modelo=abrir(x.risco_detectado), trecho_fonte=abrir(x.trecho_fonte),
                pagina=x.pagina, ancoragem=x.ancoragem, revisado_por_humano=x.revisado_por_humano,
            )
            for x in clausulas
        ],
        score=score and ScoreSaida.de(score),
        alertas=[
            AlertaSaida(
                tipo=a.tipo, data_alvo=a.data_alvo, data_limite=a.data_limite,
                origem_prazo_aviso=a.origem_prazo_aviso, status=a.status,
            )
            for a in alertas
        ],
    )
