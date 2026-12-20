"""Formato da extração. É o contrato com o modelo: vira o JSON Schema da chamada.

Nenhum campo tem valor padrão de propósito: assim todos são obrigatórios no schema,
e o modelo precisa declarar `null` em vez de simplesmente omitir.
"""

from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator


class TipoClausula(StrEnum):
    """O checklist de NDA (D7). Os pontos de cada uma ficam em config/score_nda.yaml."""

    DEFINICAO_CONFIDENCIAL = "definicao_confidencial"
    EXCECOES = "excecoes"
    VIGENCIA = "vigencia"
    RESCISAO = "rescisao"
    SIGILO_POS_TERMINO = "sigilo_pos_termino"
    DEVOLUCAO = "devolucao"
    PENALIDADE = "penalidade"
    FORO = "foro"
    CESSAO = "cessao"


class TipoCampo(StrEnum):
    VIGENCIA_INICIO = "vigencia_inicio"
    VIGENCIA_FIM = "vigencia_fim"
    VIGENCIA_MESES = "vigencia_meses"
    RENOVACAO_AUTOMATICA = "renovacao_automatica"
    PRAZO_SIGILO_MESES = "prazo_sigilo_meses"
    PRAZO_AVISO_DENUNCIA_DIAS = "prazo_aviso_denuncia_dias"
    VALOR_MULTA = "valor_multa"
    MULTA_TEM_TETO = "multa_tem_teto"


INDETERMINADO = "indeterminado"  # valor de CAMPOS_EM_MESES; null é "o documento não diz"
CAMPOS_EM_MESES = frozenset({TipoCampo.VIGENCIA_MESES, TipoCampo.PRAZO_SIGILO_MESES})


class ParteExtraida(BaseModel):
    tipo_pessoa: Literal["PJ", "PF"]
    nome_razao_social: str
    documento: str | None = Field(description="CNPJ ou CPF, só letras e dígitos, sem pontuação")
    papel_contrato: str = Field(description="Papel no contrato, por exemplo reveladora ou receptora")
    cep: str | None = Field(description="Oito dígitos, sem hífen")
    trecho_fonte: str = Field(description="Citação literal do documento")
    pagina: int


class CampoExtraidoLLM(BaseModel):
    campo: TipoCampo
    valor: str | None = Field(description="No formato pedido para o campo; null se não constar")
    trecho_fonte: str | None = Field(description="Citação literal que contém o valor")
    pagina: int | None


class ClausulaAvaliada(BaseModel):
    clausula_tipo: TipoClausula
    presente: Literal["presente", "ausente", "ambigua"]
    risco_detectado: str | None = Field(description="Uma frase sobre o risco; null se não houver")
    trecho_fonte: str | None = Field(description="Citação literal; null se a cláusula é ausente")
    pagina: int | None


class ExtracaoNDA(BaseModel):
    partes: list[ParteExtraida]
    campos: list[CampoExtraidoLLM]
    clausulas: list[ClausulaAvaliada]

    @model_validator(mode="after")
    def _checklist_completo(self) -> Self:
        # JSON Schema não expressa "um item de cada tipo", então a regra fica aqui.
        if sorted(c.campo for c in self.campos) != sorted(TipoCampo):
            raise ValueError("campos: esperado exatamente um item de cada tipo")
        if sorted(c.clausula_tipo for c in self.clausulas) != sorted(TipoClausula):
            raise ValueError("clausulas: esperado exatamente um item de cada tipo")
        return self
