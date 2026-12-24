"""Formato das respostas. Todo texto que sai daqui passa pela máscara de CPF (D15)."""

from dataclasses import asdict
from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from capivara.crypto.envelope import decifrar_texto
from capivara.crypto.pii import mascarar_cpf_em_texto
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, ConsultaDeSancoes, Contrato, Parte, ScoreRisco,
    ValidacaoCadastral,
)
from capivara.servicos.revisao import Fonte, ItemRevisao, Motivo, pendencia, valor_vigente
from capivara.servicos.sancoes import da_linha, dia_da_consulta, vigente

AVISO = (
    "Triagem automatizada: aponta pontos de atenção e não substitui avaliação jurídica."  # D10
)


class ContratoRecebido(BaseModel):
    id: UUID
    status: str
    ja_existia: bool = False  # o mesmo PDF já tinha análise, e ela foi devolvida (D42)


class ContratoResumo(BaseModel):
    id: UUID
    status: str
    data_upload: datetime
    partes: list[str]  # empresa pelo nome; pessoa física, nunca
    risco_composto: float | None
    faixa: str | None


class RevisaoEntrada(BaseModel):
    itens: list[ItemRevisao]


class ValidacaoSaida(BaseModel):
    fonte: str
    situacao: str
    data_consulta: datetime
    detalhes: dict[str, Any]


class SancaoSaida(BaseModel):
    cadastro: str
    cnpj: str
    tipo: str
    orgao: str
    inicio: date | None
    fim: date | None
    link: str | None
    vigente: bool  # no dia da consulta


class SancoesSaida(BaseModel):
    """Lista vazia só significa "nada encontrado" se `falha` for nula. Não é certidão negativa."""

    data_consulta: datetime
    registros: list[SancaoSaida]
    falha: str | None

    @classmethod
    def de(cls, linha: ConsultaDeSancoes) -> "SancoesSaida":
        consulta = da_linha(linha)
        dia = dia_da_consulta(consulta)
        return cls(
            data_consulta=consulta.consultado_em, falha=consulta.falha,
            registros=[SancaoSaida(**asdict(r), vigente=vigente(r, dia))
                       for r in consulta.registros],
        )


class ParteSaida(BaseModel):
    id: UUID
    tipo_pessoa: str
    nome: str | None
    documento: str | None
    papel: str | None
    trecho_fonte: str | None
    pagina: int | None
    ancoragem: str | None
    revisado_por_humano: bool
    pendencia: Motivo | None
    validacao: ValidacaoSaida | None
    sancoes: SancoesSaida | None  # nula: não consultada


class CampoSaida(BaseModel):
    id: UUID
    campo: str
    valor: str | None  # o vigente: corrigido, se houve correção
    valor_extraido: str | None  # o que o modelo disse
    trecho_fonte: str | None
    pagina: int | None
    ancoragem: str | None
    conferencia: str | None
    revisado_por_humano: bool
    pendencia: Motivo | None  # preenchida: a revisão precisa trazer este item


class ClausulaSaida(BaseModel):
    id: UUID
    clausula_tipo: str
    presente: str
    presente_extraido: str
    comentario_do_modelo: str | None  # não entra no score (D25)
    trecho_fonte: str | None
    pagina: int | None
    ancoragem: str | None
    revisado_por_humano: bool
    pendencia: Motivo | None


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
    paginas_ocr: list[int]  # nelas, o texto que confere as citações veio de OCR
    paginas_nao_lidas: list[int]  # digitalizadas, sem OCR: nada nelas foi conferido
    partes: list[ParteSaida]
    campos: list[CampoSaida]
    clausulas: list[ClausulaSaida]
    score: ScoreSaida | None
    alertas: list[AlertaSaida]


class ReconsultaSaida(BaseModel):
    sem_resposta: list[Fonte]  # nelas, uma resposta anterior continua valendo
    contrato: ContratoSaida


def montar_contrato(
    c: Contrato,
    partes: list[tuple[Parte, ValidacaoCadastral | None, ConsultaDeSancoes | None]],
    campos: list[CampoExtraido], clausulas: list[AnaliseClausula], score: ScoreRisco | None,
    alertas: list[Alerta], dek: bytes | None,
) -> ContratoSaida:
    def mascarar(texto: str | None) -> str | None:
        return None if texto is None else mascarar_cpf_em_texto(texto)

    def abrir(blob: bytes | None) -> str | None:
        return None if blob is None or dek is None else mascarar(decifrar_texto(blob, dek))

    return ContratoSaida(
        id=c.id, tipo=c.tipo, status=c.status, erro_motivo=c.erro_motivo,
        data_upload=c.data_upload, paginas_ocr=c.paginas_ocr or [],
        paginas_nao_lidas=c.paginas_nao_lidas or [],
        partes=[
            ParteSaida(
                id=p.id, tipo_pessoa=p.tipo_pessoa,
                nome=p.nome_razao_social or abrir(p.nome_cifrado),
                documento=p.cnpj or p.cpf_mascarado, papel=p.papel_contrato,
                trecho_fonte=abrir(p.trecho_fonte), pagina=p.pagina, ancoragem=p.ancoragem,
                revisado_por_humano=p.revisado_por_humano, pendencia=pendencia(p),
                validacao=v and ValidacaoSaida(
                    fonte=v.fonte, situacao=v.situacao, data_consulta=v.data_consulta,
                    detalhes=v.resultado_bruto,
                ),
                sancoes=x and SancoesSaida.de(x),
            )
            for p, v, x in partes
        ],
        campos=[
            CampoSaida(
                id=x.id, campo=x.campo,
                valor=mascarar(valor_vigente(x, dek)) if dek else None,
                valor_extraido=abrir(x.valor_extraido),
                trecho_fonte=abrir(x.trecho_fonte), pagina=x.pagina, ancoragem=x.ancoragem,
                conferencia=x.conferencia, revisado_por_humano=x.revisado_por_humano,
                pendencia=pendencia(x),
            )
            for x in campos
        ],
        clausulas=[
            ClausulaSaida(
                id=x.id, clausula_tipo=x.clausula_tipo,
                presente=x.presente_corrigido or x.presente, presente_extraido=x.presente,
                comentario_do_modelo=abrir(x.risco_detectado), trecho_fonte=abrir(x.trecho_fonte),
                pagina=x.pagina, ancoragem=x.ancoragem, revisado_por_humano=x.revisado_por_humano,
                pendencia=pendencia(x),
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
