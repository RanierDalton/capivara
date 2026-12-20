"""Revisão humana: confirma ou corrige o que o modelo extraiu (D6 e D14).

O que o modelo disse nunca é sobrescrito, e cada veredito deixa uma linha em `revisoes`.
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import UTC
from typing import Literal, Self, get_args
from uuid import UUID

import sqlalchemy as sa
from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session, aliased

from capivara.adapters.transparencia import ConsultaSancoes
from capivara.crypto.envelope import cifrar_texto, decifrar_texto, desembrulhar
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, ConsultaDeSancoes, Contrato, Parte, Revisao,
    ValidacaoCadastral,
)
from capivara.llm.esquema import (
    CampoExtraidoLLM, ClausulaAvaliada, ExtracaoNDA, ParteExtraida, TipoCampo,
)
from capivara.servicos.alertas import derivar_alertas
from capivara.servicos.conferencia import formato_valido
from capivara.servicos.pipeline import Deps, identidade, linha_de_score, linha_de_validacao
from capivara.servicos.sancoes import consultar_sancoes, da_linha, para_linha
from capivara.servicos.score import Score, calcular
from capivara.servicos.validacao import (
    ResultadoValidacao, cnpj_valido, cpf_valido, normalizar_documento, validar_parte,
)

# Vigência, renovação e multa (D6). Inclui os dois que o código não sabe conferir (D22).
CAMPOS_CRITICOS = frozenset({
    TipoCampo.VIGENCIA_INICIO, TipoCampo.VIGENCIA_FIM, TipoCampo.VIGENCIA_MESES,
    TipoCampo.RENOVACAO_AUTOMATICA, TipoCampo.VALOR_MULTA, TipoCampo.MULTA_TEM_TETO,
})
Motivo = Literal["critico", "nao_ancorado", "diverge", "ambigua"]
Presenca = Literal["presente", "ausente", "ambigua"]
TipoObjeto = Literal["campo", "clausula", "parte"]
Objeto = CampoExtraido | AnaliseClausula | Parte


class ItemRevisao(BaseModel):
    """Um veredito. Em `corrigido`, `valor_novo: null` quer dizer "não consta no contrato".

    Numa parte, o valor é o documento: CNPJ ou CPF.
    """

    model_config = ConfigDict(extra="forbid")

    objeto_tipo: TipoObjeto
    objeto_id: UUID
    veredito: Literal["confirmado", "corrigido"]
    valor_novo: str | None = None

    @model_validator(mode="after")
    def _valor_combina_com_o_veredito(self) -> Self:
        # Esquecer `valor_novo` não pode ser lido como "não consta".
        if self.veredito == "corrigido" and "valor_novo" not in self.model_fields_set:
            raise ValueError("item corrigido precisa de valor_novo")
        if self.veredito == "confirmado" and self.valor_novo is not None:
            raise ValueError("item confirmado não aceita valor_novo")
        return self


@dataclass(frozen=True)
class Pendencia:
    objeto_tipo: TipoObjeto
    objeto_id: UUID
    nome: str
    motivo: Motivo


class ContratoInexistente(Exception):
    pass


class ContratoNaoRevisavel(Exception):
    """O contrato ainda não foi analisado, falhou ou já foi expurgado."""


class ItemInvalido(Exception):
    """O item não é deste contrato, está repetido ou tem valor em formato errado."""


class RevisaoIncompleta(Exception):
    def __init__(self, pendentes: list[Pendencia]) -> None:
        super().__init__("faltam itens obrigatórios")
        self.pendentes = pendentes


def pendencia(objeto: Objeto) -> Motivo | None:
    """Por que o item ainda precisa de uma pessoa, ou None se não precisa."""
    if objeto.revisado_por_humano:
        return None
    if objeto.ancoragem == "nao_ancorado":
        return "nao_ancorado"
    if isinstance(objeto, CampoExtraido):
        if objeto.conferencia == "diverge":
            return "diverge"
        if objeto.campo in CAMPOS_CRITICOS:
            return "critico"
    if isinstance(objeto, AnaliseClausula) and objeto.presente == "ambigua":
        return "ambigua"  # pesa no score, e o modelo oscila entre execuções (D33)
    return None


def revisar(
    contrato_id: UUID, itens: Sequence[ItemRevisao], usuario_id: UUID, deps: Deps
) -> Score:
    """Aplica os vereditos, recalcula score e alertas e conclui. Ou faz tudo, ou nada."""
    partes_novas = _consultar_partes(contrato_id, itens, deps)
    with deps.abrir_sessao() as s, s.begin():
        # Trava a linha: duas revisões ao mesmo tempo misturariam o "antes" uma da outra.
        contrato = s.get(Contrato, contrato_id, with_for_update=True)
        if contrato is None:
            raise ContratoInexistente
        if contrato.status not in ("aguardando_revisao", "concluido"):
            raise ContratoNaoRevisavel(f"contrato não pode ser revisado ({contrato.status})")
        dek = desembrulhar(contrato.dek_embrulhada, deps.chaves)
        campos = _do_contrato(s, CampoExtraido, contrato_id)
        clausulas = _do_contrato(s, AnaliseClausula, contrato_id)

        partes = _do_contrato(s, Parte, contrato_id)

        _aplicar(s, contrato_id, itens, [*campos, *clausulas, *partes], usuario_id, dek,
                 partes_novas, deps.pepper)
        pendentes = [
            Pendencia(_tipo(o), o.id, _nome(o), motivo)
            for o in (*campos, *clausulas, *partes) if (motivo := pendencia(o))
        ]
        if pendentes:
            raise RevisaoIncompleta(pendentes)

        vigentes = [
            CampoExtraidoLLM(campo=c.campo, valor=_valor(c, dek), trecho_fonte=None, pagina=None)
            for c in campos
        ]
        score = _recalcular(s, contrato_id, vigentes, clausulas, deps)
        s.execute(sa.delete(Alerta).where(Alerta.contrato_id == contrato_id))
        s.add_all(
            Alerta(contrato_id=contrato_id, **asdict(a))
            for a in derivar_alertas(vigentes, revisados=True, hoje=deps.hoje())
        )
        contrato.status = "concluido"
    return score


PartesNovas = dict[
    UUID, tuple[ParteExtraida, ResultadoValidacao | None, tuple[str, ConsultaSancoes] | None]
]


def _consultar_partes(
    contrato_id: UUID, itens: Sequence[ItemRevisao], deps: Deps
) -> PartesNovas:
    """Valida os documentos corrigidos antes de abrir a transação, porque vai à rede."""
    corrigidas = {i.objeto_id: i.valor_novo for i in itens
                  if i.objeto_tipo == "parte" and i.veredito == "corrigido"}
    if not corrigidas:
        return {}
    with deps.abrir_sessao() as s:
        contrato = s.get(Contrato, contrato_id)
        if contrato is None or contrato.dek_embrulhada is None or contrato.payload_llm is None:
            return {}  # `revisar` recusa com o motivo certo
        # Nome e CEP vêm da extração original: o CEP não tem coluna.
        original = ExtracaoNDA.model_validate_json(decifrar_texto(
            contrato.payload_llm, desembrulhar(contrato.dek_embrulhada, deps.chaves)))
        ordens = {p.id: p.ordem for p in _do_contrato(s, Parte, contrato_id) if p.id in corrigidas}
    novas = {
        id_: _com_documento(original.partes[ordem], corrigidas[id_], f"parte_{ordem + 1}")
        for id_, ordem in ordens.items()
    }
    return {
        id_: (p, validar_parte(p, deps.cadastro), consultar_sancoes(p, deps.sancoes))
        for id_, p in novas.items()
    }


def _com_documento(parte: ParteExtraida, documento: str | None, nome: str) -> ParteExtraida:
    if documento is None:
        return parte.model_copy(update={"documento": None})
    # Exige dígito verificador certo: pega erro de digitação de quem corrige.
    if cnpj_valido(documento):
        tipo = "PJ"
    elif cpf_valido(documento):
        tipo = "PF"
    else:
        raise ItemInvalido(f"{nome}: documento inválido")
    return parte.model_copy(
        update={"documento": normalizar_documento(documento), "tipo_pessoa": tipo})


def _aplicar(
    s: Session, contrato_id: UUID, itens: Sequence[ItemRevisao], objetos: Sequence[Objeto],
    usuario_id: UUID, dek: bytes, partes_novas: PartesNovas, pepper: bytes,
) -> None:
    por_id = {(_tipo(o), o.id): o for o in objetos}
    for item in itens:
        # `pop`: o mesmo item duas vezes no pedido cai aqui, em vez de valer o último.
        objeto = por_id.pop((item.objeto_tipo, item.objeto_id), None)
        if objeto is None:
            raise ItemInvalido(f"item repetido ou de outro contrato: {item.objeto_id}")
        antes = _valor(objeto, dek)
        if item.veredito == "corrigido":
            if isinstance(objeto, Parte):
                _trocar_documento(s, objeto, *partes_novas[objeto.id], dek, pepper)
            else:
                _corrigir(objeto, item.valor_novo, dek)
        depois = _valor(objeto, dek)
        objeto.revisado_por_humano = True
        objeto.revisor_id = usuario_id
        objeto.revisado_em = sa.func.now()
        s.add(Revisao(
            contrato_id=contrato_id, usuario_id=usuario_id, objeto_tipo=item.objeto_tipo,
            objeto_id=objeto.id,
            valor_antes=None if antes is None else cifrar_texto(antes, dek),
            valor_depois=None if depois is None else cifrar_texto(depois, dek),
        ))


def _corrigir(objeto: CampoExtraido | AnaliseClausula, valor: str | None, dek: bytes) -> None:
    # A mensagem não repete o valor recebido, só o nome do item.
    if isinstance(objeto, AnaliseClausula):
        if valor not in get_args(Presenca):
            raise ItemInvalido(f"{objeto.clausula_tipo}: use presente, ausente ou ambigua")
        objeto.presente_corrigido = valor
        return
    if valor is not None and not formato_valido(objeto.campo, valor):
        raise ItemInvalido(f"{objeto.campo}: valor em formato inválido")
    # Vazio cifrado é "corrigido para não consta"; coluna nula é "nunca corrigido".
    objeto.valor_corrigido = cifrar_texto(valor or "", dek)


def _trocar_documento(
    s: Session, parte: Parte, nova: ParteExtraida, validacao: ResultadoValidacao | None,
    sancoes: tuple[str, ConsultaSancoes] | None, dek: bytes, pepper: bytes,
) -> None:
    """O documento antigo fica em `revisoes` e, como o modelo o leu, em `payload_llm`."""
    for coluna, valor in identidade(nova, lambda t: t and cifrar_texto(t, dek), pepper).items():
        setattr(parte, coluna, valor)
    if validacao is not None:
        s.add(linha_de_validacao(parte.id, validacao))
    if sancoes is not None:
        s.add(para_linha(parte.id, *sancoes))


def _valor(objeto: Objeto, dek: bytes) -> str | None:
    if isinstance(objeto, Parte):
        return objeto.cnpj or objeto.cpf_mascarado  # o CPF inteiro não é guardado (D15)
    if isinstance(objeto, AnaliseClausula):
        return objeto.presente_corrigido or objeto.presente
    return valor_vigente(objeto, dek)


def valor_vigente(campo: CampoExtraido, dek: bytes) -> str | None:
    """O valor corrigido, se houve correção; senão, o que o modelo extraiu."""
    if campo.valor_corrigido is not None:
        return decifrar_texto(campo.valor_corrigido, dek) or None
    return None if campo.valor_extraido is None else decifrar_texto(campo.valor_extraido, dek)


def _recalcular(
    s: Session, contrato_id: UUID, campos: list[CampoExtraidoLLM],
    clausulas: list[AnaliseClausula], deps: Deps,
) -> Score:
    partes = partes_com_consultas(s, contrato_id)
    score = calcular(
        [v and _validacao(v) for _, v, _ in partes],
        [
            ClausulaAvaliada(
                clausula_tipo=c.clausula_tipo, presente=c.presente_corrigido or c.presente,
                risco_detectado=None, trecho_fonte=None, pagina=None,
            )
            for c in clausulas
        ],
        campos, deps.config_score, sancoes=[c and da_linha(c) for _, _, c in partes],
    )
    i = score.parte_determinante
    s.add(linha_de_score(contrato_id, None if i is None else partes[i][0].id, score))
    return score


def partes_com_consultas(
    s: Session, contrato_id: UUID
) -> list[tuple[Parte, ValidacaoCadastral | None, ConsultaDeSancoes | None]]:
    """As partes na ordem da extração, cada uma com as consultas do documento atual."""
    V, C = ValidacaoCadastral, ConsultaDeSancoes
    atual = aliased(V, sa.select(V).ext(distinct_on(V.parte_id))
                    .order_by(V.parte_id, V.criado_em.desc()).subquery())
    # Pelo CNPJ: a consulta do documento antigo fica gravada, mas não é desta parte.
    sancoes = aliased(C, sa.select(C).ext(distinct_on(C.parte_id, C.cnpj))
                      .order_by(C.parte_id, C.cnpj, C.criado_em.desc()).subquery())
    linhas = s.execute(
        sa.select(Parte, atual, sancoes).outerjoin(atual, atual.parte_id == Parte.id)
        .outerjoin(sancoes, (sancoes.parte_id == Parte.id) & (sancoes.cnpj == Parte.cnpj))
        .where(Parte.contrato_id == contrato_id).order_by(Parte.ordem)
    )
    # Documento corrigido para "não consta": a validação antiga era de outro documento.
    return [(p, v if p.parte_ref else None, c) for p, v, c in linhas]


def _validacao(v: ValidacaoCadastral) -> ResultadoValidacao:
    """Reusa a consulta gravada: só documento corrigido volta à rede."""
    return ResultadoValidacao(
        fonte=v.fonte, situacao=v.situacao,
        # O banco devolve no fuso da sessão, e o horário aparece no breakdown.
        data_consulta=v.data_consulta.astimezone(UTC),
        divergencias=v.resultado_bruto["divergencias"], resultado_bruto=v.resultado_bruto,
    )


def _do_contrato(s: Session, modelo, contrato_id: UUID) -> list:
    return list(s.scalars(sa.select(modelo).where(modelo.contrato_id == contrato_id)))


def _tipo(objeto: Objeto) -> TipoObjeto:
    if isinstance(objeto, Parte):
        return "parte"
    return "campo" if isinstance(objeto, CampoExtraido) else "clausula"


def _nome(objeto: Objeto) -> str:
    if isinstance(objeto, Parte):
        return f"parte_{objeto.ordem + 1}"
    return objeto.campo if isinstance(objeto, CampoExtraido) else objeto.clausula_tipo
