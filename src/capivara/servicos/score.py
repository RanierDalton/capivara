"""Score de risco auditável: regra fixa, sem modelo estatístico e sem LLM.

Nenhum ponto, peso ou limite fica aqui; tudo vem de config/score_nda.yaml. O breakdown é
gravado em claro, então nenhum `fator` pode levar texto do contrato.
"""

import hashlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Self, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from capivara.adapters.transparencia import Cadastro, ConsultaSancoes
from capivara.llm.esquema import CampoExtraidoLLM, ClausulaAvaliada, TipoCampo, TipoClausula
from capivara.servicos.sancoes import Estado, dia_da_consulta, estado
from capivara.servicos.validacao import ResultadoValidacao

RISCO_MAXIMO = 100  # fim da escala, não é uma regra ajustável

Pontos = Annotated[float, Field(ge=0, le=RISCO_MAXIMO)]
Dimensao = Literal["cadastral", "contratual", "sancoes"]
Faixa = Literal["baixo", "medio", "alto", "critico"]
_ORDEM: tuple[Faixa, ...] = get_args(Faixa)  # da melhor para a pior


class _Config(BaseModel):
    model_config = ConfigDict(extra="forbid")  # erro de digitação não pode virar regra ignorada


class Pesos(_Config):
    cadastral: float = Field(gt=0)
    contratual: float = Field(gt=0)
    sancoes: float = Field(gt=0)


class RegrasCadastrais(_Config):
    cnpj_irregular: Pontos
    documento_invalido: Pontos
    razao_social_divergente: Pontos
    cep_divergente: Pontos
    dado_nao_confirmado: Pontos


class RegrasSancoes(_Config):
    registro: dict[Cadastro, Pontos]
    anos_ate_reduzir: int = Field(ge=0)
    fracao_da_antiga: float = Field(ge=0, le=1)
    sancao_nao_confirmada: Pontos

    @model_validator(mode="after")
    def _todos_os_cadastros(self) -> Self:
        if faltando := set(get_args(Cadastro)) - set(self.registro):
            raise ValueError(f"cadastros sem pontuação: {sorted(faltando)}")
        return self


class RegraAmbigua(_Config):
    fracao_da_ausente: float = Field(ge=0, le=1)
    teto: Pontos


class RegrasContratuais(_Config):
    clausula_ausente: dict[TipoClausula, Pontos]
    clausula_ambigua: RegraAmbigua
    multa_sem_teto: Pontos

    @model_validator(mode="after")
    def _todas_as_clausulas(self) -> Self:
        if faltando := set(TipoClausula) - set(self.clausula_ausente):
            raise ValueError(f"cláusulas sem pontuação: {sorted(faltando)}")
        return self


class Faixas(_Config):
    medio_a_partir_de: Pontos
    alto_acima_de: Pontos
    critico_acima_de: Pontos

    @model_validator(mode="after")
    def _em_ordem(self) -> Self:
        if not self.medio_a_partir_de < self.alto_acima_de < self.critico_acima_de:
            raise ValueError("os limites das faixas precisam ser crescentes")
        return self


class ConfigScore(_Config):
    versao_modelo_score: str
    pesos: Pesos
    cadastral: RegrasCadastrais
    contratual: RegrasContratuais
    sancoes: RegrasSancoes
    faixas: Faixas
    faixa_minima: dict[
        Literal["cnpj_irregular", "documento_invalido", "sancao_vigente"], Faixa
    ]
    hash: str


@dataclass(frozen=True)
class Penalidade:
    dimensao: Dimensao
    regra: str  # nome da regra no YAML
    fator: str  # o que aconteceu neste contrato
    pontos: float  # negativo só nas linhas de ajuste por teto
    fonte: str
    parte: int | None = None  # posição da parte na extração; nula na dimensão contratual


@dataclass(frozen=True)
class Score:
    risco_cadastral: float | None
    risco_contratual: float
    risco_judicial: None
    risco_sancoes: float | None
    risco_composto: float
    faixa: Faixa
    faixa_minima_por: str | None  # regra que elevou a faixa acima do que a nota daria
    bloqueio_critico: bool
    parte_determinante: int | None  # a da dimensão cadastral
    dimensoes_ausentes: list[str]
    pesos_usados: dict[str, float]
    breakdown: list[Penalidade]
    versao_modelo_score: str
    hash_config_score: str


def carregar_config(caminho: str | Path) -> ConfigScore:
    # Sem CR: o Git pode trocar a quebra de linha entre máquinas, e a regra é a mesma.
    conteudo = Path(caminho).read_bytes().replace(b"\r\n", b"\n")
    return ConfigScore(**yaml.safe_load(conteudo), hash=hashlib.sha256(conteudo).hexdigest())


def classificar(risco: float, config: ConfigScore) -> Faixa:
    if risco > config.faixas.critico_acima_de:
        return "critico"
    if risco > config.faixas.alto_acima_de:
        return "alto"
    return "medio" if risco >= config.faixas.medio_a_partir_de else "baixo"


def calcular(
    validacoes: Sequence[ResultadoValidacao | None],
    clausulas: Iterable[ClausulaAvaliada],
    campos: Iterable[CampoExtraidoLLM],
    config: ConfigScore,
    sancoes: Sequence[ConsultaSancoes | None] = (),
) -> Score:
    """`validacoes` e `sancoes` seguem a ordem das partes; None é parte sem consulta."""
    por_parte = {
        i: _cadastral(i, v, config.cadastral)
        for i, v in enumerate(validacoes) if v is not None and _tem_sinal_cadastral(v)
    }
    contratual = _contratual(clausulas, campos, config.contratual)

    riscos: dict[Dimensao, float] = {}
    determinante = None
    if por_parte:
        # Vale a pior parte, e não a soma: ter mais partes não é, por si, mais risco.
        determinante = max(por_parte, key=lambda i: _soma(por_parte[i]))
        riscos["cadastral"] = _soma(por_parte[determinante])
    riscos["contratual"] = _soma(contratual)

    composto, pesos = _media(riscos, config.pesos)

    sancoes_por_parte = [_sancoes(i, c, config.sancoes) for i, c in enumerate(sancoes) if c]
    if sancoes_por_parte:
        riscos["sancoes"] = max(map(_soma, sancoes_por_parte))
        # Só entra na média se aumentar a nota. Não estar numa lista de punidos não compensa
        # cláusula que falta, e a média simples daria esse desconto (D40).
        com_sancoes = _media(riscos, config.pesos)
        if com_sancoes[0] > composto:
            composto, pesos = com_sancoes
    breakdown = [p for linhas in (*por_parte.values(), *sancoes_por_parte) for p in linhas]
    breakdown += contratual
    faixa, faixa_minima_por = classificar(composto, config), None
    for p in breakdown:
        minima = config.faixa_minima.get(p.regra, "baixo")
        if _ORDEM.index(minima) > _ORDEM.index(faixa):
            faixa, faixa_minima_por = minima, p.regra
    return Score(
        risco_cadastral=riscos.get("cadastral"),
        risco_contratual=riscos["contratual"],
        risco_judicial=None,
        risco_sancoes=riscos.get("sancoes"),
        risco_composto=composto,
        faixa=faixa,
        faixa_minima_por=faixa_minima_por,
        bloqueio_critico=faixa == "critico",
        parte_determinante=determinante,
        dimensoes_ausentes=[
            d for d in ("cadastral", "contratual", "judicial", "sancoes") if d not in riscos
        ],
        pesos_usados={d: round(p, 4) for d, p in pesos.items()},
        breakdown=breakdown,
        versao_modelo_score=config.versao_modelo_score,
        hash_config_score=config.hash,
    )


def _media(riscos: dict[Dimensao, float], pesos: Pesos) -> tuple[float, dict[Dimensao, float]]:
    """A média ponderada e os pesos usados, renormalizados entre as dimensões presentes."""
    total = sum(getattr(pesos, d) for d in riscos)
    usados = {d: getattr(pesos, d) / total for d in riscos}
    # Arredonda antes de classificar: senão 60 sai como 60,00000000000001 e vira "alto", e a
    # faixa discordaria do número mostrado.
    return round(sum(riscos[d] * usados[d] for d in riscos), 2), usados


def _soma(penalidades: Iterable[Penalidade]) -> float:
    return sum(p.pontos for p in penalidades)


def _limitar(linhas: list[Penalidade], teto: float, regra: str) -> list[Penalidade]:
    """Aplica o teto como uma linha de desconto, para o breakdown sempre fechar a conta."""
    excesso = _soma(linhas) - teto
    if excesso <= 0:
        return linhas
    p = linhas[0]
    return [*linhas, Penalidade(p.dimensao, regra, f"soma limitada a {teto:g}", -excesso,
                                "config", p.parte)]


def _tem_sinal_cadastral(v: ResultadoValidacao) -> bool:
    # CPF com dígito certo não confirma nem desmente nada (D24).
    return not (v.fonte == "algoritmo_local" and v.situacao == "indeterminada")


def _cadastral(i: int, v: ResultadoValidacao, regras: RegrasCadastrais) -> list[Penalidade]:
    aplicadas: list[tuple[str, str]] = []
    if v.situacao == "irregular":
        situacao = v.resultado_bruto.get("descricao_situacao", "não ativa")
        aplicadas.append(("cnpj_irregular", f"situação cadastral {situacao}"))
    elif v.situacao == "invalida":
        aplicadas.append(("documento_invalido", "dígito verificador não confere"))
    elif v.situacao == "indeterminada":
        motivo = v.resultado_bruto.get("erro", "motivo não informado")
        quando = v.data_consulta.isoformat(timespec="minutes")
        aplicadas.append(("dado_nao_confirmado", f"{motivo}, em {quando}"))
    if "razao_social" in v.divergencias:
        aplicadas.append(("razao_social_divergente", "razão social difere da Receita"))
    if "cep" in v.divergencias:
        aplicadas.append(("cep_divergente", "CEP difere do endereço na Receita"))
    linhas = [
        Penalidade("cadastral", regra, fator, getattr(regras, regra), v.fonte, i)
        for regra, fator in aplicadas
    ]
    return _limitar(linhas, RISCO_MAXIMO, "teto_da_dimensao")


def _sancoes(i: int, consulta: ConsultaSancoes, regras: RegrasSancoes) -> list[Penalidade]:
    """Uma linha por cadastro, pela sanção mais grave: o mesmo fato costuma gerar vários registros."""
    dia = dia_da_consulta(consulta)
    linhas = []
    for cadastro in get_args(Cadastro):
        estados = [estado(r, dia, regras.anos_ate_reduzir)
                   for r in consulta.registros if r.cadastro == cadastro]
        if not estados:
            continue
        pior = min(estados, key=get_args(Estado).index)
        fracao = regras.fracao_da_antiga if pior == "encerrada_antiga" else 1
        total = "1 registro" if len(estados) == 1 else f"{len(estados)} registros"
        linhas.append(Penalidade(
            "sancoes", f"sancao_{pior}",
            f"{total} no {cadastro.upper()}, {estados.count('vigente') or 'nenhum'} em vigor",
            regras.registro[cadastro] * fracao, "portal_transparencia", i))
    if consulta.falha:
        quando = consulta.consultado_em.isoformat(timespec="minutes")
        linhas.append(Penalidade(
            "sancoes", "sancao_nao_confirmada", f"{consulta.falha}, em {quando}",
            regras.sancao_nao_confirmada, "portal_transparencia", i))
    return _limitar(linhas, RISCO_MAXIMO, "teto_da_dimensao")


def _contratual(
    clausulas: Iterable[ClausulaAvaliada], campos: Iterable[CampoExtraidoLLM],
    regras: RegrasContratuais,
) -> list[Penalidade]:
    # `risco_detectado` fica de fora de propósito: o texto do modelo varia entre execuções.
    presenca = {c.clausula_tipo: c.presente for c in clausulas}
    ausentes, ambiguas = [], []
    for tipo in TipoClausula:  # ordem fixa, e não a da resposta do modelo
        pontos = regras.clausula_ausente[tipo]
        if presenca[tipo] == "ausente":
            ausentes.append(Penalidade(
                "contratual", "clausula_ausente", f"{tipo} ausente", pontos, "extracao"))
        elif presenca[tipo] == "ambigua":
            ambiguas.append(Penalidade(
                "contratual", "clausula_ambigua", f"{tipo} ambígua",
                pontos * regras.clausula_ambigua.fracao_da_ausente, "extracao"))
    linhas = ausentes + _limitar(ambiguas, regras.clausula_ambigua.teto, "teto_das_ambiguas")
    if any(c.campo == TipoCampo.MULTA_TEM_TETO and (c.valor or "").lower() == "false"
           for c in campos):
        linhas.append(Penalidade(
            "contratual", "multa_sem_teto", "multa sem limite", regras.multa_sem_teto, "extracao"))
    return _limitar(linhas, RISCO_MAXIMO, "teto_da_dimensao")
