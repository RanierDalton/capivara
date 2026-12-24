"""Validação cadastral das partes: dígito verificador local e consulta pública (D3, D9, D24)."""

import re
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Literal

from capivara.adapters.brasilapi import CadastroIndisponivel, ClienteCadastral
from capivara.llm.esquema import ParteExtraida
from capivara.servicos.texto import normalizar

Divergencia = Literal["razao_social", "cep"]


@dataclass(frozen=True)
class ResultadoValidacao:
    fonte: Literal["brasilapi", "algoritmo_local"]
    situacao: Literal["ativa", "irregular", "invalida", "indeterminada"]
    data_consulta: datetime
    divergencias: list[Divergencia] = field(default_factory=list)
    resultado_bruto: dict[str, Any] = field(default_factory=dict)  # vai em claro para o banco


def normalizar_documento(doc: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", doc.upper())


def _digito(corpo: str, pesos: list[int]) -> str:
    # ord(c) - 48 dá 0 a 9 para os algarismos e 17 a 42 para A a Z: é a regra do CNPJ
    # alfanumérico, e a numérica é o caso particular dela.
    resto = sum((ord(c) - 48) * p for c, p in zip(corpo, pesos, strict=True)) % 11
    return "0" if resto < 2 else str(11 - resto)


def _confere_digitos(doc: str, pesos: list[int]) -> bool:
    if len(set(doc)) == 1:  # 111.111.111-11 passa no cálculo e não existe
        return False
    corpo = doc[:-2]
    primeiro = _digito(corpo, pesos[1:])
    return doc[-2:] == primeiro + _digito(corpo + primeiro, pesos)


def cnpj_valido(cnpj: str) -> bool:
    doc = normalizar_documento(cnpj)
    return bool(re.fullmatch(r"[0-9A-Z]{12}[0-9]{2}", doc)) and _confere_digitos(
        doc, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    )


def cpf_valido(cpf: str) -> bool:
    doc = normalizar_documento(cpf)
    return bool(re.fullmatch(r"[0-9]{11}", doc)) and _confere_digitos(doc, list(range(11, 1, -1)))


_ABREVIACOES = {"limitada": "ltda", "companhia": "cia"}


# Empresário individual: o CPF do titular, inteiro ou em parte coberto, vem no fim do nome.
_CPF_NO_FIM = re.compile(r"\s+[\d*][\d*.\-]{9,12}[\d*]\s*$")


def _razao_comparavel(nome: str) -> str:
    texto = normalizar(_CPF_NO_FIM.sub("", nome)).replace("&", " e ").replace("sociedade anonima", "sa")
    palavras = [_ABREVIACOES.get(p, p) for p in re.findall(r"\w+", re.sub(r"[./]", "", texto))]
    if palavras and palavras[-1] in ("me", "epp"):  # porte, não faz parte do nome
        palavras.pop()
    return "".join(palavras)


def razoes_equivalentes(a: str, b: str) -> bool:
    """Ignora grafia e abreviações usuais; qualquer palavra a mais ou a menos é diferença."""
    return _razao_comparavel(a) == _razao_comparavel(b)


def validar_parte(parte: ParteExtraida, cliente: ClienteCadastral) -> ResultadoValidacao | None:
    """None quando a parte não tem documento: não há o que validar (D18)."""
    documento = normalizar_documento(parte.documento or "")
    if not documento:
        return None

    agora = datetime.now(UTC)
    valido = (cnpj_valido if parte.tipo_pessoa == "PJ" else cpf_valido)(documento)
    if not valido or parte.tipo_pessoa == "PF":
        # CPF com dígito certo continua indeterminado: não há fonte pública que o confirme.
        return ResultadoValidacao(
            fonte="algoritmo_local",
            situacao="indeterminada" if valido else "invalida",
            data_consulta=agora,
            resultado_bruto={"digito_valido": valido, "situacao_cadastral": None},
        )

    try:
        cadastro = cliente.cnpj(documento)
    except CadastroIndisponivel as erro:
        return ResultadoValidacao(
            fonte="brasilapi", situacao="indeterminada", data_consulta=agora,
            resultado_bruto={"erro": str(erro)},
        )

    bruto = asdict(cadastro)
    del bruto["consultado_em"]  # vai em data_consulta; datetime não cabe em JSON
    bruto["razao_social"] = _CPF_NO_FIM.sub("", cadastro.razao_social)
    divergencias: list[Divergencia] = []
    if not razoes_equivalentes(parte.nome_razao_social, cadastro.razao_social):
        divergencias.append("razao_social")
    cep = re.sub(r"[^0-9]", "", parte.cep or "")
    if cep and cadastro.cep and cep != cadastro.cep:
        divergencias.append("cep")
        bruto["cep_contrato"] = _local_do_cep(cep, cliente)
    return ResultadoValidacao(
        fonte="brasilapi", situacao=cadastro.situacao, data_consulta=cadastro.consultado_em,
        divergencias=divergencias, resultado_bruto=bruto,
    )


def com_outro_nome(v: ResultadoValidacao, nome: str) -> ResultadoValidacao:
    """Refaz só a comparação do nome, com a razão social já consultada."""
    razao = v.resultado_bruto.get("razao_social")
    if razao is None:  # não houve resposta da Receita para comparar
        return v
    outras = [d for d in v.divergencias if d != "razao_social"]
    nome_diverge: list[Divergencia] = [] if razoes_equivalentes(nome, razao) else ["razao_social"]
    return replace(v, divergencias=nome_diverge + outras)


def _local_do_cep(cep: str, cliente: ClienteCadastral) -> dict[str, Any]:
    """Ajuda o revisor a ver se é outra cidade ou só outra rua. Falhar aqui não muda o score."""
    try:
        return asdict(cliente.cep(cep))
    except CadastroIndisponivel as erro:
        return {"erro": str(erro)}
