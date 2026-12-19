"""Confere se o valor extraído está mesmo no trecho citado.

Complementa a ancoragem: ela prova que o trecho existe no documento, e isto prova que o
valor foi lido corretamente dele. "Multa de R$ 50.000,00" com valor 5000 ancora e diverge.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from capivara.llm.esquema import TipoCampo
from capivara.servicos.texto import normalizar

Conferencia = Literal["confere", "diverge", "nao_verificavel"]

_MESES = {m: n for n, m in enumerate(
    "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro"
    .split(), start=1)}
_NUMERAIS = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6,
    "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13,
    "quatorze": 14, "catorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18,
    "dezenove": 19, "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60,
    "setenta": 70, "oitenta": 80, "noventa": 90, "cem": 100, "cento": 100, "duzentos": 200,
    "trezentos": 300,
}
_NUMERAL = "|".join(sorted(_NUMERAIS, key=len, reverse=True))

# Todos rodam sobre texto normalizado: minúsculo, sem acento ("1º" vira "1o").
_DATA_NUMERICA = re.compile(r"(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?!\d)")
_DATA_EXTENSO = re.compile(rf"(?<!\d)(\d{{1,2}})o? de ({'|'.join(_MESES)}) de (\d{{4}})(?!\d)")
_PRAZO = re.compile(
    rf"(?<!\w)(\d+|(?:{_NUMERAL})(?: e (?:{_NUMERAL}))*)\)?(?: \([^)]*\))? (dia|mes|ano)(?:s|es)?\b"
)
_REAIS = re.compile(r"r\$ ?(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{2}))?(?![\d,]|\.\d)")
_PERCENTUAL = re.compile(r"(?<![\d.,])(\d+(?:,\d+)?) ?%")

_PARA_MESES = {"mes": 1, "ano": 12}
_PARA_DIAS = {"dia": 1, "mes": 30}


def _datas(texto: str) -> set[date]:
    partes = [(a, m, d) for d, m, a in _DATA_NUMERICA.findall(texto)]
    partes += [(a, _MESES[m], d) for d, m, a in _DATA_EXTENSO.findall(texto)]
    datas = set()
    for ano, mes, dia in partes:
        try:
            datas.add(date(int(ano), int(mes), int(dia)))
        except ValueError:
            pass  # data impossível no documento, como 31/02
    return datas


def _prazos(texto: str, fatores: dict[str, int]) -> set[int]:
    prazos = set()
    for numero, unidade in _PRAZO.findall(texto):
        if unidade in fatores:
            n = int(numero) if numero.isdigit() else sum(map(_NUMERAIS.get, numero.split(" e ")))
            prazos.add(n * fatores[unidade])
    return prazos


def formato_valido(campo: str, valor: str) -> bool:
    """Se o valor está no formato combinado para o campo. Não olha o contrato."""
    match campo:
        case TipoCampo.MULTA_TEM_TETO | TipoCampo.RENOVACAO_AUTOMATICA:
            return valor in ("true", "false")
        case TipoCampo.VIGENCIA_INICIO | TipoCampo.VIGENCIA_FIM:
            try:
                return date.fromisoformat(valor).isoformat() == valor
            except ValueError:
                return False
        case TipoCampo.VALOR_MULTA:
            return bool(re.fullmatch(r"[0-9]+(\.[0-9]+)?%?", valor))
    return bool(re.fullmatch(r"[0-9]{1,5}", valor))  # prazos, em meses ou dias


def _confere(campo: str, valor: str, texto: str) -> bool:
    match campo:
        case TipoCampo.VIGENCIA_INICIO | TipoCampo.VIGENCIA_FIM:
            return valor in {d.isoformat() for d in _datas(texto)}
        case TipoCampo.VIGENCIA_MESES | TipoCampo.PRAZO_SIGILO_MESES:
            return int(valor) in _prazos(texto, _PARA_MESES)
        case TipoCampo.PRAZO_AVISO_DENUNCIA_DIAS:
            return int(valor) in _prazos(texto, _PARA_DIAS)
        case TipoCampo.VALOR_MULTA:
            if valor.endswith("%"):
                achados = {Decimal(p.replace(",", ".")) for p in _PERCENTUAL.findall(texto)}
            else:
                achados = {
                    Decimal(f"{inteiro.replace('.', '')}.{centavos or '00'}")
                    for inteiro, centavos in _REAIS.findall(texto)
                }
            return Decimal(valor.rstrip("%")) in achados
    raise ValueError(f"campo sem regra de conferência: {campo}")


def conferir_valor(campo: str, valor: str | None, trecho: str | None) -> Conferencia:
    if valor is None:
        return "nao_verificavel"
    if not formato_valido(campo, valor):
        return "diverge"
    if campo in (TipoCampo.MULTA_TEM_TETO, TipoCampo.RENOVACAO_AUTOMATICA):
        return "nao_verificavel"  # depende de interpretar a frase
    return "confere" if _confere(campo, valor, normalizar(trecho or "")) else "diverge"
