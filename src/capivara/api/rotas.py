from dataclasses import asdict
from typing import Annotated, Literal
from uuid import UUID

import sqlalchemy as sa
from fastapi import (
    APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, Response, UploadFile,
)
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from capivara.adapters.extrator import verificar_limites
from capivara.api.esquemas import (
    ContratoRecebido, ContratoResumo, ContratoSaida, ReconsultaSaida, RevisaoEntrada, ScoreSaida,
    montar_contrato,
)
from capivara.adapters.blob import BlobNaoEncontrado
from capivara.crypto.envelope import decifrar, desembrulhar
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, Contrato, Parte, ScoreRisco,
)
from capivara.db.semente import REVISOR_PADRAO
from capivara.llm.provedor import PdfGrandeDemais
from capivara.servicos.expurgo import ArquivoNaoApagado, expurgar
from capivara.servicos.pipeline import Deps, JaRecebido, processar, receber
from capivara.servicos.revisao import (
    ContratoInexistente, ContratoNaoRevisavel, ItemInvalido, RevisaoIncompleta,
    partes_com_consultas, reconsultar, revisar,
)
from capivara.servicos.texto import PdfInvalido

rotas = APIRouter()

MAXIMO_NA_LISTA = 100


def _deps(request: Request) -> Deps:
    return request.app.state.deps


DepsDaApp = Annotated[Deps, Depends(_deps)]


@rotas.post("/contratos", status_code=202)
def enviar_contrato(
    arquivo: UploadFile, tipo: Annotated[Literal["NDA"], Form()], tarefas: BackgroundTasks,
    resposta: Response, deps: DepsDaApp,
) -> ContratoRecebido:
    """Recebe o PDF e analisa em segundo plano. Consulte o resultado em `Location`.

    O mesmo arquivo de novo responde 200 com a análise que já existe, sem pagar o modelo.
    """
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
    try:
        contrato_id = receber(pdf, tipo, deps)
    except JaRecebido as repetido:
        resposta.status_code = 200
        resposta.headers["Location"] = f"/contratos/{repetido.contrato_id}"
        return ContratoRecebido(id=repetido.contrato_id, status=repetido.status, ja_existia=True)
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


@rotas.get("/contratos")
def listar_contratos(deps: DepsDaApp) -> list[ContratoResumo]:
    """Os mais novos primeiro. Não decifra nada."""
    with deps.abrir_sessao() as s:
        contratos = s.scalars(
            sa.select(Contrato).order_by(Contrato.data_upload.desc()).limit(MAXIMO_NA_LISTA)
        ).all()
        ids = [c.id for c in contratos]
        nomes: dict[UUID, list[str]] = {i: [] for i in ids}
        partes = sa.select(Parte).where(Parte.contrato_id.in_(ids)).order_by(Parte.ordem)
        for p in s.scalars(partes):
            nomes[p.contrato_id].append(p.nome_razao_social or (
                "Pessoa física" if p.tipo_pessoa == "PF" else "Empresa sem nome"))
        scores = {x.contrato_id: x for x in s.scalars(
            sa.select(ScoreRisco).ext(distinct_on(ScoreRisco.contrato_id))
            .where(ScoreRisco.contrato_id.in_(ids))
            .order_by(ScoreRisco.contrato_id, ScoreRisco.data_calculo.desc())
        )}
        return [
            ContratoResumo(
                id=c.id, status=c.status, data_upload=c.data_upload,
                partes=[] if c.status == "expurgado" else nomes[c.id],
                risco_composto=scores[c.id].score_composto if c.id in scores else None,
                faixa=scores[c.id].faixa if c.id in scores else None,
            )
            for c in contratos
        ]


@rotas.get("/contratos/{contrato_id}/arquivo", response_class=Response)
def baixar_arquivo(contrato_id: UUID, deps: DepsDaApp) -> Response:
    """O PDF original, decifrado em memória. Traz o CPF inteiro, se o contrato trouxer."""
    with deps.abrir_sessao() as s:
        contrato = _buscar(s, contrato_id)
        if contrato.dek_embrulhada is None:
            raise HTTPException(410, "contrato expurgado")
        chave, dek = contrato.arquivo_url, desembrulhar(contrato.dek_embrulhada, deps.chaves)
    try:
        pdf = decifrar(deps.blob.get(chave), dek)
    except BlobNaoEncontrado:
        raise HTTPException(503, "o arquivo não está no storage") from None
    return Response(pdf, media_type="application/pdf", headers={
        "Content-Disposition": 'inline; filename="contrato.pdf"',
        "Content-Security-Policy": "frame-ancestors 'self'",
    })


@rotas.get("/contratos/{contrato_id}")
def consultar_contrato(contrato_id: UUID, deps: DepsDaApp) -> ContratoSaida:
    with deps.abrir_sessao() as s:
        c = _buscar(s, contrato_id)

        if c.status == "expurgado":
            # Sem a chave, cada item sairia com valor nulo, que aqui quer dizer "não consta".
            return montar_contrato(c, [], [], [], _score_atual(s, contrato_id), [], dek=None)

        def do_contrato(modelo, *ordem):
            return list(s.scalars(
                sa.select(modelo).where(modelo.contrato_id == contrato_id).order_by(*ordem)
            ))

        return montar_contrato(
            c, partes_com_consultas(s, contrato_id),
            campos=do_contrato(CampoExtraido, CampoExtraido.campo),
            clausulas=do_contrato(AnaliseClausula, AnaliseClausula.clausula_tipo),
            score=_score_atual(s, contrato_id),
            alertas=do_contrato(Alerta, Alerta.data_alvo),
            dek=desembrulhar(c.dek_embrulhada, deps.chaves),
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


@rotas.post("/contratos/{contrato_id}/consultas")
def consultar_fontes_de_novo(contrato_id: UUID, deps: DepsDaApp) -> ReconsultaSaida:
    """Refaz as consultas de cadastro e sanções e recalcula o score. Não chama o modelo."""
    try:
        sem_resposta = reconsultar(contrato_id, deps)
    except ContratoInexistente:
        raise HTTPException(404, "contrato não encontrado") from None
    except ContratoNaoRevisavel as erro:
        raise HTTPException(409, str(erro)) from None
    return ReconsultaSaida(sem_resposta=sem_resposta, contrato=consultar_contrato(contrato_id, deps))


@rotas.delete("/contratos/{contrato_id}", status_code=204)
def expurgar_contrato(contrato_id: UUID, deps: DepsDaApp) -> None:
    """Torna o contrato ilegível de forma definitiva. Não há como desfazer."""
    try:
        expurgar(contrato_id, deps)
    except ContratoInexistente:
        raise HTTPException(404, "contrato não encontrado") from None
    except ArquivoNaoApagado as erro:
        raise HTTPException(503, str(erro)) from None


@rotas.get("/healthz")
def saude(deps: DepsDaApp) -> dict[str, str]:
    try:
        with deps.abrir_sessao() as s:
            s.execute(sa.text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(503, "banco de dados indisponível") from None
    return {"status": "ok"}
