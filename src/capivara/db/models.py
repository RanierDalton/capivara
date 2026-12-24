"""As onze tabelas da Fase 0 (spec §10).

Colunas `LargeBinary` guardam conteúdo cifrado com a DEK do contrato (D15).
As colunas `score_*` guardam risco: 0 é limpo, 100 é o pior caso (D1).
"""

from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from capivara.db.base import Base

Cifrado = Annotated[bytes, mapped_column(sa.LargeBinary)]
Momento = Annotated[datetime, mapped_column(sa.DateTime(timezone=True))]
ChavePrimaria = Annotated[
    UUID, mapped_column(primary_key=True, server_default=sa.text("gen_random_uuid()"))
]

StatusContrato = sa.Enum(
    "recebido", "processando", "aguardando_revisao", "concluido", "erro", "expurgado",
    name="status_contrato",
)
TipoPessoa = sa.Enum("PJ", "PF", name="tipo_pessoa")
Ancoragem = sa.Enum("ancorado", "nao_ancorado", name="ancoragem")
Conferencia = sa.Enum("confere", "diverge", "nao_verificavel", name="conferencia_valor")
Presenca = sa.Enum("presente", "ausente", "ambigua", name="presenca_clausula")
FonteValidacao = sa.Enum("brasilapi", "algoritmo_local", name="fonte_validacao")
SituacaoCadastral = sa.Enum(
    "ativa", "irregular", "invalida", "indeterminada", name="situacao_cadastral"
)
Faixa = sa.Enum("baixo", "medio", "alto", "critico", name="faixa_risco")
TipoAlerta = sa.Enum("vigencia_fim", "janela_denuncia", name="tipo_alerta")
OrigemPrazoAviso = sa.Enum("contrato", "padrao", name="origem_prazo_aviso")
StatusAlerta = sa.Enum("provisorio", "ativo", name="status_alerta")
ObjetoRevisado = sa.Enum("campo", "clausula", "parte", name="objeto_revisado")


def fk(alvo: str, **kw: Any) -> Any:
    # O Postgres não indexa chave estrangeira sozinho.
    return mapped_column(sa.ForeignKey(f"{alvo}.id"), index=True, **kw)


class Organizacao(Base):
    __tablename__ = "organizacoes"

    id: Mapped[ChavePrimaria]
    nome: Mapped[str]
    cnpj: Mapped[str | None]


class Usuario(Base):
    __tablename__ = "usuarios"

    id: Mapped[ChavePrimaria]
    organizacao_id: Mapped[UUID] = fk("organizacoes")
    nome: Mapped[str]
    email: Mapped[str] = mapped_column(unique=True)
    papel: Mapped[str]


class Contrato(Base):
    __tablename__ = "contratos"
    __table_args__ = (
        # Um arquivo só tem uma análise valendo. A que terminou em erro sai do índice e pode
        # ser refeita; a expurgada perde a marca.
        sa.Index("uq_contratos_marca_arquivo", "organizacao_id", "marca_arquivo", unique=True,
                 postgresql_where=sa.text("marca_arquivo IS NOT NULL AND status <> 'erro'")),
    )

    id: Mapped[ChavePrimaria]
    organizacao_id: Mapped[UUID] = fk("organizacoes")
    tipo: Mapped[str]
    arquivo_url: Mapped[str | None]  # chave opaca do blob, não URL (D16)
    data_upload: Mapped[Momento] = mapped_column(server_default=sa.func.now())
    status: Mapped[str] = mapped_column(StatusContrato, server_default="recebido")
    erro_motivo: Mapped[str | None]  # em claro: nunca incluir conteúdo do documento
    retencao_ate: Mapped[date | None]
    dek_embrulhada: Mapped[Cifrado | None]  # nula depois do expurgo
    texto_gabarito: Mapped[Cifrado | None]
    paginas_ocr: Mapped[list[int] | None] = mapped_column(JSONB)  # lidas por OCR (D44)
    paginas_nao_lidas: Mapped[list[int] | None] = mapped_column(JSONB)  # sem OCR, ou ele leu quase nada
    payload_llm: Mapped[Cifrado | None]
    marca_arquivo: Mapped[str | None]  # HMAC do PDF; nula depois do expurgo (D42)


class Parte(Base):
    __tablename__ = "partes"
    __table_args__ = (
        sa.CheckConstraint(
            "tipo_pessoa = 'PJ' OR nome_razao_social IS NULL", name="nome_pf_cifrado"
        ),
    )

    id: Mapped[ChavePrimaria]
    contrato_id: Mapped[UUID] = fk("contratos")
    ordem: Mapped[int]  # posição na extração; o breakdown do score aponta para ela
    tipo_pessoa: Mapped[str] = mapped_column(TipoPessoa)
    nome_razao_social: Mapped[str | None]  # só PJ
    nome_cifrado: Mapped[Cifrado | None]  # só PF
    papel_contrato: Mapped[str | None]
    cnpj: Mapped[str | None]
    cpf_mascarado: Mapped[str | None]
    cpf_hash: Mapped[str | None]
    parte_ref: Mapped[str | None] = mapped_column(index=True)
    trecho_fonte: Mapped[Cifrado | None]
    pagina: Mapped[int | None]
    ancoragem: Mapped[str | None] = mapped_column(Ancoragem)
    revisado_por_humano: Mapped[bool] = mapped_column(server_default=sa.false())
    revisor_id: Mapped[UUID | None] = fk("usuarios")
    revisado_em: Mapped[Momento | None]


class CampoExtraido(Base):
    __tablename__ = "campos_extraidos"

    id: Mapped[ChavePrimaria]
    contrato_id: Mapped[UUID] = fk("contratos")
    campo: Mapped[str]
    valor_extraido: Mapped[Cifrado | None]  # o que o modelo disse; nunca sobrescrito (D14)
    valor_corrigido: Mapped[Cifrado | None]
    trecho_fonte: Mapped[Cifrado | None]
    pagina: Mapped[int | None]
    ancoragem: Mapped[str | None] = mapped_column(Ancoragem)
    conferencia: Mapped[str | None] = mapped_column(Conferencia)  # valor contra o trecho (D22)
    revisado_por_humano: Mapped[bool] = mapped_column(server_default=sa.false())
    revisor_id: Mapped[UUID | None] = fk("usuarios")
    revisado_em: Mapped[Momento | None]


class ValidacaoCadastral(Base):
    """A mais recente por `criado_em` vale; as outras são de documento já corrigido."""

    __tablename__ = "validacoes_cadastrais"

    id: Mapped[ChavePrimaria]
    parte_id: Mapped[UUID] = fk("partes")
    fonte: Mapped[str] = mapped_column(FonteValidacao)
    situacao: Mapped[str] = mapped_column(SituacaoCadastral)
    data_consulta: Mapped[Momento]  # pode ser anterior a `criado_em`: a resposta tem cache
    resultado_bruto: Mapped[dict[str, Any]] = mapped_column(JSONB)
    criado_em: Mapped[Momento] = mapped_column(server_default=sa.func.clock_timestamp())


class ConsultaDeSancoes(Base):
    """Uma linha por consulta, e não por sanção: "nada encontrado" também é um resultado (D40)."""

    __tablename__ = "sancoes"

    id: Mapped[ChavePrimaria]
    parte_id: Mapped[UUID] = fk("partes")
    cnpj: Mapped[str | None]  # o consultado; só vale para a parte enquanto for o dela
    data_consulta: Mapped[Momento]
    registros: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    falha: Mapped[str | None]  # preenchida: a consulta ficou incompleta
    criado_em: Mapped[Momento] = mapped_column(server_default=sa.func.clock_timestamp())


class AnaliseClausula(Base):
    __tablename__ = "analises_clausulas"

    id: Mapped[ChavePrimaria]
    contrato_id: Mapped[UUID] = fk("contratos")
    clausula_tipo: Mapped[str]
    presente: Mapped[str] = mapped_column(Presenca)
    presente_corrigido: Mapped[str | None] = mapped_column(Presenca)
    risco_detectado: Mapped[Cifrado | None]
    trecho_fonte: Mapped[Cifrado | None]
    pagina: Mapped[int | None]
    ancoragem: Mapped[str | None] = mapped_column(Ancoragem)
    revisado_por_humano: Mapped[bool] = mapped_column(server_default=sa.false())
    revisor_id: Mapped[UUID | None] = fk("usuarios")
    revisado_em: Mapped[Momento | None]


class ScoreRisco(Base):
    """Append-only: correção insere linha nova, `UPDATE` aqui é bug (D14)."""

    __tablename__ = "scores_risco"

    id: Mapped[ChavePrimaria]
    contrato_id: Mapped[UUID] = fk("contratos")
    parte_id: Mapped[UUID | None] = fk("partes")
    score_cadastral: Mapped[float | None]
    score_judicial: Mapped[float | None]
    score_sancoes: Mapped[float | None]
    score_contratual: Mapped[float]
    score_composto: Mapped[float]
    faixa: Mapped[str] = mapped_column(Faixa)
    breakdown: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # clock_timestamp e não now(): now() congela no início da transação, e o
    # score corrente é definido como a linha mais recente.
    data_calculo: Mapped[Momento] = mapped_column(server_default=sa.func.clock_timestamp())
    valido_ate: Mapped[Momento | None]
    versao_modelo_score: Mapped[str]
    hash_config_score: Mapped[str]


class Alerta(Base):
    __tablename__ = "alertas"

    id: Mapped[ChavePrimaria]
    contrato_id: Mapped[UUID] = fk("contratos")
    tipo: Mapped[str] = mapped_column(TipoAlerta)
    data_alvo: Mapped[date]  # quando avisar
    data_limite: Mapped[date]  # o que vence
    origem_prazo_aviso: Mapped[str | None] = mapped_column(OrigemPrazoAviso)
    status: Mapped[str] = mapped_column(StatusAlerta)
    canal: Mapped[str] = mapped_column(server_default="nenhum")  # nada é despachado (D19)


class Revisao(Base):
    __tablename__ = "revisoes"

    id: Mapped[ChavePrimaria]
    contrato_id: Mapped[UUID] = fk("contratos")
    usuario_id: Mapped[UUID] = fk("usuarios")
    objeto_tipo: Mapped[str] = mapped_column(ObjetoRevisado)
    objeto_id: Mapped[UUID]  # aponta para campo, cláusula ou parte, por isso sem FK
    atributo: Mapped[str | None]  # "nome" ou "papel" da parte; nulo é o valor principal
    valor_antes: Mapped[Cifrado | None]
    valor_depois: Mapped[Cifrado | None]
    criado_em: Mapped[Momento] = mapped_column(server_default=sa.func.clock_timestamp())
