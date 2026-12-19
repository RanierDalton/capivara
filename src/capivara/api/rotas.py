from dataclasses import asdict
from typing import Annotated, Literal
from uuid import UUID

import sqlalchemy as sa
from fastapi import (
    APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, Response, UploadFile,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from capivara.adapters.extrator import verificar_limites
from capivara.api.esquemas import (
    ContratoRecebido, ContratoSaida, RevisaoEntrada, ScoreSaida, montar_contrato,
)
from capivara.crypto.envelope import desembrulhar
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, Contrato, Parte, ScoreRisco, ValidacaoCadastral,
)
from capivara.db.semente import REVISOR_PADRAO
from capivara.llm.provedor import PdfGrandeDemais
from capivara.servicos.pipeline import Deps, processar, receber
from capivara.servicos.revisao import (
    ContratoInexistente, ContratoNaoRevisavel, ItemInvalido, RevisaoIncompleta, revisar,
)
from capivara.servicos.texto import PdfInvalido

rotas = APIRouter()


def _deps(request: Request) -> Deps:
    return request.app.state.deps


DepsDaApp = Annotated[Deps, Depends(_deps)]


@rotas.post("/contratos", status_code=202)
def enviar_contrato(
    arquivo: UploadFile, tipo: Annotated[Literal["NDA"], Form()], tarefas: BackgroundTasks,
    resposta: Response, deps: DepsDaApp,
) -> ContratoRecebido:
    """Recebe o PDF e analisa em segundo plano. Consulte o resultado em `Location`."""
    pdf = arquivo.file.read(deps.limites.bytes + 1)
    # Tudo é conferido antes de gerar chave ou gravar: arquivo recusado não deixa rastro.
    if not pdf.startswith(b"%PDF-"):
        raise HTTPException(400, "o arquivo não é um PDF")
    try:
        verificar_limites(pdf, deps.limites)
    except PdfGrandeDemais as erro:
        raise HTTPException(413, str(erro)) from None
    except PdfInvalido as erro:
        raise HTTPException(400, str(erro)) from None
    contrato_id = receber(pdf, tipo, deps)
    tarefas.add_task(processar, contrato_id, deps)
    resposta.headers["Location"] = f"/contratos/{contrato_id}"
    return ContratoRecebido(id=contrato_id, status="recebido")


def _buscar(s: Session, contrato_id: UUID) -> Contrato:
    contrato = s.get(Contrato, contrato_id)
    if contrato is None:
        raise HTTPException(404, "contrato não encontrado")
    return contrato


def _score_atual(s: Session, contrato_id: UUID) -> ScoreRisco | None:
    return s.scalars(
        sa.select(ScoreRisco).where(ScoreRisco.contrato_id == contrato_id)
        .order_by(ScoreRisco.data_calculo.desc()).limit(1)
    ).one_or_none()


@rotas.get("/contratos/{contrato_id}")
def consultar_contrato(contrato_id: UUID, deps: DepsDaApp) -> ContratoSaida:
    with deps.abrir_sessao() as s:
        c = _buscar(s, contrato_id)

        def do_contrato(modelo, *ordem):
            return list(s.scalars(
                sa.select(modelo).where(modelo.contrato_id == contrato_id).order_by(*ordem)
            ))

        partes = s.execute(
            sa.select(Parte, ValidacaoCadastral)
            .outerjoin(ValidacaoCadastral, ValidacaoCadastral.parte_id == Parte.id)
            .where(Parte.contrato_id == contrato_id).order_by(Parte.ordem)
        )
        return montar_contrato(
            c, [(p, v) for p, v in partes],
            campos=do_contrato(CampoExtraido, CampoExtraido.campo),
            clausulas=do_contrato(AnaliseClausula, AnaliseClausula.clausula_tipo),
            score=_score_atual(s, contrato_id),
            alertas=do_contrato(Alerta, Alerta.data_alvo),
            dek=desembrulhar(c.dek_embrulhada, deps.chaves) if c.dek_embrulhada else None,
        )


@rotas.get("/contratos/{contrato_id}/score")
def consultar_score(contrato_id: UUID, deps: DepsDaApp) -> ScoreSaida:
    with deps.abrir_sessao() as s:
        contrato = _buscar(s, contrato_id)
        score = _score_atual(s, contrato_id)
        if score is None:
            raise HTTPException(404, f"contrato sem score (status: {contrato.status})")
        return ScoreSaida.de(score)


@rotas.post("/contratos/{contrato_id}/revisao")
def revisar_contrato(contrato_id: UUID, entrada: RevisaoEntrada, deps: DepsDaApp) -> ContratoSaida:
    """Confirma ou corrige itens. Todos os que têm `pendencia` precisam vir no mesmo pedido."""
    try:
        revisar(contrato_id, entrada.itens, REVISOR_PADRAO, deps)  # sem login, um só revisor (D13)
    except ContratoInexistente:
        raise HTTPException(404, "contrato não encontrado") from None
    except ContratoNaoRevisavel as erro:
        raise HTTPException(409, str(erro)) from None
    except ItemInvalido as erro:
        raise HTTPException(422, str(erro)) from None
    except RevisaoIncompleta as erro:
        detalhe = {"mensagem": str(erro),
                   "pendentes": [asdict(p) | {"objeto_id": str(p.objeto_id)} for p in erro.pendentes]}
        raise HTTPException(422, detalhe) from None
    return consultar_contrato(contrato_id, deps)


@rotas.get("/healthz")
def saude(deps: DepsDaApp) -> dict[str, str]:
    try:
        with deps.abrir_sessao() as s:
            s.execute(sa.text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "banco de dados indisponível") from None
    return {"status": "ok"}
