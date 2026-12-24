"""Do PDF recebido à análise gravada (spec §7).

`receber` roda dentro da requisição e é rápido. `processar` roda depois, em segundo plano,
e chama serviços lentos: por isso nunca segura uma transação aberta enquanto espera.
"""

import logging
import traceback
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from capivara.adapters.blob import BlobStore, S3BlobStore
from capivara.adapters.brasilapi import BrasilApi, ClienteCadastral
from capivara.adapters.extrator import Extrator, ExtratorLlm, criar_provedor
from capivara.adapters.ocr import FalhaDeOcr, LeitorOcr, localizar_tesseract
from capivara.adapters.transparencia import ClienteSancoes, ConsultaSancoes, PortalTransparencia
from capivara.crypto.envelope import (
    cifrar, cifrar_texto, decifrar, desembrulhar, embrulhar, gerar_dek,
)
from capivara.crypto.keys import EnvKeyProvider, KeyProvider
from capivara.crypto.pii import (
    carregar_pepper, hash_cpf, marca_do_arquivo, mascarar_cpf, mascarar_cpf_em_texto, parte_ref,
)
from capivara.db.base import get_engine
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, Contrato, Parte, ScoreRisco, ValidacaoCadastral,
)
from capivara.db.semente import ORGANIZACAO_PADRAO
from capivara.llm.esquema import ExtracaoNDA, ParteExtraida
from capivara.llm.provedor import FalhaDeExtracao, Limites, PdfGrandeDemais
from capivara.servicos.alertas import derivar_alertas
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.conferencia import conferir_valor
from capivara.servicos.sancoes import consultar_sancoes, para_linha
from capivara.servicos.score import ConfigScore, Score, calcular, carregar_config
from capivara.servicos.texto import PdfInvalido, SemCamadaDeTexto, ler_texto
from capivara.servicos.validacao import (
    ResultadoValidacao, cnpj_valido, normalizar_documento, validar_parte,
)
from capivara.settings import Settings

log = logging.getLogger(__name__)

# As mensagens destas exceções nunca trazem conteúdo do contrato, então podem ir para o banco.
FALHAS_ESPERADAS = (PdfInvalido, SemCamadaDeTexto, FalhaDeOcr, PdfGrandeDemais, FalhaDeExtracao)


def _hoje_no_brasil() -> date:
    # À noite já é amanhã em UTC, e o alerta sairia com um dia de diferença.
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()


@dataclass(frozen=True)
class Deps:
    """Tudo que o pipeline usa de fora. Os testes trocam peças aqui."""

    abrir_sessao: sessionmaker[Session]
    blob: BlobStore
    extrator: Extrator
    cadastro: ClienteCadastral
    chaves: KeyProvider
    pepper: bytes
    config_score: ConfigScore
    limites: Limites
    hoje: Callable[[], date] = _hoje_no_brasil
    sancoes: ClienteSancoes | None = None  # None: sem chave, não consulta
    retencao_dias: int | None = None  # None: contrato novo fica sem prazo
    ocr: LeitorOcr | None = None  # None: PDF digitalizado termina em erro


def montar_deps(settings: Settings) -> Deps:
    """Falha aqui, na subida, se faltar chave ou se o arquivo de regras estiver errado."""
    provedor = criar_provedor(settings)
    chave_do_portal = settings.portal_transparencia_api_key
    return Deps(
        abrir_sessao=sessionmaker(get_engine()),
        blob=S3BlobStore(settings),
        extrator=ExtratorLlm(provedor),
        cadastro=BrasilApi(),
        chaves=EnvKeyProvider(settings),
        pepper=carregar_pepper(settings),
        config_score=carregar_config(settings.score_config_path),
        limites=provedor.limites,
        sancoes=PortalTransparencia(chave_do_portal) if chave_do_portal else None,
        retencao_dias=settings.retencao_dias,
        ocr=localizar_tesseract(settings.tesseract_cmd),
    )


class JaRecebido(Exception):
    """O mesmo arquivo já tem uma análise, em andamento ou pronta. Nada foi gravado (D42)."""

    def __init__(self, contrato_id: UUID, status: str) -> None:
        super().__init__("este arquivo já foi enviado")
        self.contrato_id, self.status = contrato_id, status


def _ja_recebido(s: Session, marca: str) -> JaRecebido | None:
    linha = s.execute(
        sa.select(Contrato.id, Contrato.status).where(
            Contrato.organizacao_id == ORGANIZACAO_PADRAO, Contrato.marca_arquivo == marca,
            Contrato.status != "erro")
    ).one_or_none()
    return linha and JaRecebido(*linha)


def receber(pdf: bytes, tipo: str, deps: Deps) -> UUID:
    """Cifra e guarda um PDF já validado. Devolve o id do contrato em `recebido`.

    Levanta `JaRecebido` se o mesmo arquivo já tiver análise: pagar o modelo de novo daria,
    no máximo, outra opinião sobre o mesmo texto.
    """
    marca = marca_do_arquivo(pdf, deps.pepper)
    with deps.abrir_sessao() as s:
        if repetido := _ja_recebido(s, marca):
            raise repetido
    contrato_id, chave, dek = uuid4(), f"contratos/{uuid4().hex}", gerar_dek()
    # Blob antes do banco: se o processo cair no meio, sobra um arquivo que ninguém decifra,
    # porque a DEK não foi gravada. Na ordem inversa, sobraria um contrato sem arquivo.
    deps.blob.put(chave, cifrar(pdf, dek))
    try:
        with deps.abrir_sessao() as s, s.begin():
            s.add(Contrato(
                id=contrato_id, organizacao_id=ORGANIZACAO_PADRAO, tipo=tipo, arquivo_url=chave,
                dek_embrulhada=embrulhar(dek, deps.chaves), marca_arquivo=marca,
                retencao_ate=deps.retencao_dias and deps.hoje() + timedelta(deps.retencao_dias),
            ))
    except IntegrityError:
        deps.blob.delete(chave)
        # Dois envios ao mesmo tempo: o outro gravou primeiro, e o índice barrou este.
        with deps.abrir_sessao() as s:
            if repetido := _ja_recebido(s, marca):
                raise repetido from None
        raise
    except Exception:
        deps.blob.delete(chave)
        raise
    return contrato_id


def processar(contrato_id: UUID, deps: Deps) -> None:
    """Analisa o contrato uma única vez. Nunca levanta: toda falha vira `status = erro`."""
    with deps.abrir_sessao() as s, s.begin():
        # Pega o contrato num só comando: duas execuções simultâneas não passam as duas.
        contrato = s.execute(
            sa.update(Contrato)
            .where(Contrato.id == contrato_id, Contrato.status == "recebido")
            .values(status="processando")
            .returning(Contrato.arquivo_url, Contrato.dek_embrulhada)
        ).one_or_none()
    if contrato is None:
        return
    try:
        _analisar(contrato_id, contrato.arquivo_url, contrato.dek_embrulhada, deps)
    except FALHAS_ESPERADAS as erro:
        _encerrar_com_erro(contrato_id, str(erro), deps)
    except Exception as erro:
        # Sem a mensagem original, que pode trazer trecho do contrato.
        log.error("falha na análise de %s: %s\n%s", contrato_id, type(erro).__name__,
                  "".join(traceback.format_tb(erro.__traceback__)))
        _encerrar_com_erro(contrato_id, "erro interno durante a análise", deps)


def encerrar_interrompidos(deps: Deps) -> None:
    """Na subida, marca o que ficou pela metade. Supõe um só processo (spec §6.4).

    Não recomeça sozinho: uma análise que derruba o processo faria isso para sempre, e cada
    tentativa paga o modelo de novo.
    """
    with deps.abrir_sessao() as s, s.begin():
        s.execute(
            sa.update(Contrato).where(Contrato.status.in_(("recebido", "processando")))
            .values(status="erro", erro_motivo="análise interrompida; envie o arquivo de novo")
        )


def _atualizar_em_andamento(s: Session, contrato_id: UUID, **valores) -> bool:
    """Só altera um contrato ainda em análise. Se ele foi expurgado no meio, devolve False."""
    return s.execute(
        sa.update(Contrato)
        .where(Contrato.id == contrato_id, Contrato.status == "processando").values(**valores)
    ).rowcount == 1


def _encerrar_com_erro(contrato_id: UUID, motivo: str, deps: Deps) -> None:
    with deps.abrir_sessao() as s, s.begin():
        _atualizar_em_andamento(s, contrato_id, status="erro", erro_motivo=motivo)


def _analisar(contrato_id: UUID, chave: str, dek_embrulhada: bytes, deps: Deps) -> None:
    dek = desembrulhar(dek_embrulhada, deps.chaves)
    pdf = decifrar(deps.blob.get(chave), dek)
    # Antes do LLM: PDF que não dá para conferir não gasta token.
    texto, paginas_ocr, paginas_nao_lidas = ler_texto(pdf, deps.ocr)
    resultado = deps.extrator.extrair(pdf)
    with deps.abrir_sessao() as s, s.begin():
        # Gravado à parte: a resposta já foi paga, e não se perde se algo adiante falhar.
        if not _atualizar_em_andamento(
            s, contrato_id, texto_gabarito=cifrar_texto(texto, dek),
            paginas_ocr=paginas_ocr, paginas_nao_lidas=paginas_nao_lidas,
            payload_llm=cifrar_texto(resultado.payload_bruto, dek),
        ):
            return

    extracao = resultado.extracao
    validacoes = [validar_parte(p, deps.cadastro) for p in extracao.partes]
    sancoes = [consultar_sancoes(p, deps.sancoes) for p in extracao.partes]
    score = calcular(
        validacoes, extracao.clausulas, extracao.campos, deps.config_score,
        sancoes=[c and c[1] for c in sancoes],
    )
    with deps.abrir_sessao() as s, s.begin():
        # D6: vigência, renovação e multa sempre passam por uma pessoa.
        if _atualizar_em_andamento(s, contrato_id, status="aguardando_revisao"):
            _gravar(s, contrato_id, extracao, validacoes, sancoes, score, texto, dek, deps)


def _gravar(
    s: Session, contrato_id: UUID, extracao: ExtracaoNDA,
    validacoes: list[ResultadoValidacao | None],
    sancoes: list[tuple[str, ConsultaSancoes] | None], score: Score, texto: str, dek: bytes,
    deps: Deps,
) -> None:
    def cifrado(valor: str | None) -> bytes | None:
        return None if valor is None else cifrar_texto(valor, dek)

    def ancoragem(afirma_algo: bool, trecho: str | None) -> str | None:
        if trecho:
            return verificar_ancoragem(trecho, texto)
        return "nao_ancorado" if afirma_algo else None  # valor sem citação não tem evidência

    partes = [
        _parte(contrato_id, i, p, texto, cifrado, deps.pepper)
        for i, p in enumerate(extracao.partes)
    ]
    s.add_all(partes)
    s.flush()  # gera os ids usados abaixo
    s.add_all(
        linha_de_validacao(parte.id, v)
        for parte, v in zip(partes, validacoes, strict=True) if v is not None
    )
    s.add_all(
        para_linha(parte.id, *c) for parte, c in zip(partes, sancoes, strict=True) if c is not None
    )
    s.add_all(
        CampoExtraido(
            contrato_id=contrato_id, campo=c.campo, valor_extraido=cifrado(c.valor),
            trecho_fonte=cifrado(c.trecho_fonte), pagina=c.pagina,
            ancoragem=ancoragem(c.valor is not None, c.trecho_fonte),
            conferencia=conferir_valor(c.campo, c.valor, c.trecho_fonte),
        )
        for c in extracao.campos
    )
    s.add_all(
        AnaliseClausula(
            contrato_id=contrato_id, clausula_tipo=c.clausula_tipo, presente=c.presente,
            risco_detectado=cifrado(c.risco_detectado), trecho_fonte=cifrado(c.trecho_fonte),
            pagina=c.pagina, ancoragem=ancoragem(c.presente != "ausente", c.trecho_fonte),
        )
        for c in extracao.clausulas
    )
    determinante = score.parte_determinante
    s.add(linha_de_score(
        contrato_id, None if determinante is None else partes[determinante].id, score
    ))
    s.add_all(
        Alerta(contrato_id=contrato_id, **asdict(a))
        for a in derivar_alertas(extracao.campos, revisados=False, hoje=deps.hoje())
    )


def linha_de_validacao(parte_id: UUID, v: ResultadoValidacao) -> ValidacaoCadastral:
    return ValidacaoCadastral(
        parte_id=parte_id, fonte=v.fonte, situacao=v.situacao, data_consulta=v.data_consulta,
        resultado_bruto=v.resultado_bruto | {"divergencias": v.divergencias},
    )


def linha_de_score(contrato_id: UUID, parte_id: UUID | None, score: Score) -> ScoreRisco:
    return ScoreRisco(
        contrato_id=contrato_id, parte_id=parte_id,
        score_cadastral=score.risco_cadastral, score_judicial=score.risco_judicial,
        score_sancoes=score.risco_sancoes, score_contratual=score.risco_contratual,
        score_composto=score.risco_composto, faixa=score.faixa,
        breakdown={
            "penalidades": [asdict(p) for p in score.breakdown],
            "pesos_usados": score.pesos_usados,
            "dimensoes_ausentes": score.dimensoes_ausentes,
            "faixa_minima_por": score.faixa_minima_por,
            "bloqueio_critico": score.bloqueio_critico,
        },
        versao_modelo_score=score.versao_modelo_score, hash_config_score=score.hash_config_score,
    )


def _parte(
    contrato_id: UUID, ordem: int, p: ParteExtraida, texto: str,
    cifrado: Callable[[str | None], bytes | None], pepper: bytes,
) -> Parte:
    ancorado = verificar_ancoragem(p.trecho_fonte, texto) == "ancorado" and (
        normalizar_documento(p.documento or "") in normalizar_documento(texto)
    )
    return Parte(
        contrato_id=contrato_id, ordem=ordem, **identidade(p, cifrado, pepper),
        papel_contrato=mascarar_cpf_em_texto(p.papel_contrato),
        trecho_fonte=cifrado(p.trecho_fonte), pagina=p.pagina,
        ancoragem="ancorado" if ancorado else "nao_ancorado",
    )


def identidade(
    p: ParteExtraida, cifrado: Callable[[str | None], bytes | None], pepper: bytes
) -> dict[str, str | bytes | None]:
    """As colunas de `partes` que dizem quem ela é, sem CPF nem nome de pessoa em claro."""
    # O tamanho do documento decide, e não o tipo que o modelo informou: um CPF numa parte
    # marcada como PJ iria em claro para a coluna de CNPJ.
    documento = normalizar_documento(p.documento or "")
    cpf = documento if len(documento) == 11 and documento.isdecimal() else None
    # Nome só fica em claro quando é, com certeza, de empresa.
    empresa = p.tipo_pessoa == "PJ" and cnpj_valido(documento)
    return {
        "tipo_pessoa": p.tipo_pessoa,
        "nome_razao_social": mascarar_cpf_em_texto(p.nome_razao_social) if empresa else None,
        "nome_cifrado": None if empresa else cifrado(p.nome_razao_social),
        "cnpj": documento if len(documento) == 14 else None,
        "cpf_mascarado": mascarar_cpf(cpf) if cpf else None,
        "cpf_hash": hash_cpf(cpf, pepper) if cpf else None,
        "parte_ref": parte_ref(documento, pepper) if documento else None,
    }
