"""Sanções das partes: quem é consultado e o que vale como vigente (D40)."""

from dataclasses import asdict
from datetime import UTC, date
from typing import Any, Literal
from zoneinfo import ZoneInfo

from capivara.adapters.transparencia import ClienteSancoes, ConsultaSancoes, Sancao
from capivara.db.models import ConsultaDeSancoes
from capivara.llm.esquema import ParteExtraida
from capivara.servicos.validacao import cnpj_valido, normalizar_documento

Estado = Literal["vigente", "encerrada", "encerrada_antiga"]


def consultar_sancoes(
    parte: ParteExtraida, cliente: ClienteSancoes | None
) -> tuple[str, ConsultaSancoes] | None:
    """O CNPJ consultado e a resposta. None se não houve consulta: sem chave, CPF ou inválido."""
    documento = normalizar_documento(parte.documento or "")
    if cliente is None or not cnpj_valido(documento):
        return None
    return documento, cliente.consultar(documento)


def dia_da_consulta(consulta: ConsultaSancoes) -> date:
    """A referência é o dia da consulta, e não hoje: refazer a conta depois dá o mesmo resultado."""
    return consulta.consultado_em.astimezone(ZoneInfo("America/Sao_Paulo")).date()


def estado(sancao: Sancao, em: date, anos_ate_reduzir: int) -> Estado:
    fim = sancao.fim
    if fim is None or fim >= em:  # sem data de fim, não dá para dizer que acabou
        return "vigente"
    # Compara ano, mês e dia à parte: 29 de fevereiro não existe cinco anos depois.
    antiga = (fim.year + anos_ate_reduzir, fim.month, fim.day) < (em.year, em.month, em.day)
    return "encerrada_antiga" if antiga else "encerrada"


def vigente(sancao: Sancao, em: date) -> bool:
    return estado(sancao, em, 0) == "vigente"


def para_linha(parte_id: Any, cnpj: str, consulta: ConsultaSancoes) -> ConsultaDeSancoes:
    def em_json(s: Sancao) -> dict[str, Any]:
        return asdict(s) | {"inicio": s.inicio and s.inicio.isoformat(),
                            "fim": s.fim and s.fim.isoformat()}

    return ConsultaDeSancoes(
        parte_id=parte_id, cnpj=cnpj, data_consulta=consulta.consultado_em,
        registros=[em_json(s) for s in consulta.registros], falha=consulta.falha,
    )


def da_linha(linha: ConsultaDeSancoes) -> ConsultaSancoes:
    def data(texto: str | None) -> date | None:
        return None if texto is None else date.fromisoformat(texto)

    return ConsultaSancoes(
        # O banco devolve no fuso da sessão, e o horário aparece no breakdown.
        consultado_em=linha.data_consulta.astimezone(UTC),
        registros=tuple(
            Sancao(**r | {"inicio": data(r["inicio"]), "fim": data(r["fim"])})
            for r in linha.registros
        ),
        falha=linha.falha,
    )
