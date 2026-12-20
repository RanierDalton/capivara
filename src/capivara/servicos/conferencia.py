"""Confere se o valor extraído está mesmo no trecho citado.

Complementa a ancoragem: ela prova que o trecho existe no documento, e isto prova que o
valor foi lido corretamente dele. "Multa de R$ 50.000,00" com valor 5000 ancora e diverge.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Literal

from capivara.llm.esquema import CAMPOS_EM_MESES, INDETERMINADO, TipoCampo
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
    "trezentos": 300, "quatrocentos": 400, "quinhentos": 500, "seiscentos": 600,
    "setecentos": 700, "oitocentos": 800, "novecentos": 900,
}
_NUMERAL = "|".join(sorted(_NUMERAIS, key=len, reverse=True))


def _numeros_por_extenso() -> dict[str, int]:
    """Dias, percentuais e anos como se escrevem: "vinte e um", "dois mil e vinte e sete"."""
    nomes: dict[int, list[str]] = {}
    for nome, n in _NUMERAIS.items():
        if n <= 100 and nome not in ("uma", "duas", "cento"):
            nomes.setdefault(n, []).append(nome)
    for n in range(21, 100):
        if n % 10:
            nomes[n] = [f"{dezena} e {unidade}"
                        for dezena in nomes[n - n % 10] for unidade in nomes[n % 10]]
    numeros = {nome: n for n, variantes in nomes.items() for nome in variantes}
    anos = {f"dois mil {e}{nome}": 2000 + n
            for nome, n in numeros.items() if n < 100 for e in ("e ", "")}
    return numeros | anos | {"dois mil": 2000, "primeiro": 1}


_POR_EXTENSO = _numeros_por_extenso()
# Captura a sequência inteira de palavras de número, inclusive as que não sabemos somar. O que
# não estiver em `_POR_EXTENSO` é ignorado: ler só o fim de "dez virgula cinco" daria 5.
# O limite de repetições evita que um trecho hostil, só com números, trave a conferência.
_PALAVRA = rf"(?:{_NUMERAL}|mil|meio|virgula)"
_SEQUENCIA = rf"{_PALAVRA}(?: (?:e )?{_PALAVRA}){{0,8}}"

# Todos rodam sobre texto normalizado: minúsculo, sem acento ("1º" vira "1o").
_DATA_NUMERICA = re.compile(r"(?<!\d)(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})(?!\d)")
_DATA_EXTENSO = re.compile(
    rf"(?<!\w)(\d{{1,2}}(?=o? )|primeiro|{_SEQUENCIA})o?(?: dias?)?(?: do mes)? de "
    rf"({'|'.join(_MESES)}) (?:de|do ano de) (\d{{4}}|{_SEQUENCIA})(?!\w)"
)
_PRAZO = re.compile(
    rf"(?<!\w)(\d+|(?:{_NUMERAL})(?: e (?:{_NUMERAL})){{0,8}})\)?(?: \([^)]*\))? (dia|mes|ano)(?:s|es)?\b"
)
_REAIS = re.compile(r"r\$ ?(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{2}))?(?![\d,]|\.\d)")
_PERCENTUAL = re.compile(r"(?<![\d.,])(\d+(?:,\d+)?) ?(?:%|por cento\b)")
_PERCENTUAL_EXTENSO = re.compile(rf"(?<!\w)({_SEQUENCIA}) por cento\b")
# Prazo sem fim. "Perpétuo" e parecidos só valem ligados ao sigilo ou ao prazo, porque um NDA
# também pode trazer "licença perpétua". Entre os dois só entram as palavras de `_LIGACAO`: o
# que não estiver aqui, até um "não", deixa a conferência em dúvida e chama uma pessoa.
_DURA = (
    r"(?:sigilo|segredo|confidencialidade|obrigac(?:ao|oes)|dever(?:es)?"
    r"|prazo|tempo|periodo|duracao|vigencia)"
)
_LIGACAO = (
    r"(?:e|sao|sera|serao|de|em|por|com|tem|tera|terao|carater|natureza|forma|modo|deste|desta"
    r"|neste|nesta|acordo|termo|contrato|instrumento|previst[oa]s?|estabelecid[oa]s?"
    r"|(?:subsist|perdur|permanec|persist|vigor|dur)\w{1,6})"
)
_SEM_FIM = re.compile(
    r"\b(?:(?:prazo|tempo|periodo|duracao|vigencia) (?:indeterminad|indefinid)[oa]"
    r"|sem prazo (?:determinado|definido)"
    rf"|{_DURA}(?: {_LIGACAO}){{0,8}} "
    r"(?:perpetu(?:[oa]s?|amente)|vitalici[oa]s?|indeterminadamente|indefinidamente)"
    rf"|perpetuidade d(?:e|o|a|os|as) {_DURA})\b"
)

_PARA_MESES = {"mes": 1, "ano": 12}
_PARA_DIAS = {"dia": 1, "mes": 30}


def _numero(texto: str) -> int:
    """Zero quando não se sabe ler, o que não forma data nenhuma."""
    return int(texto) if texto.isdigit() else _POR_EXTENSO.get(texto, 0)


def _datas(texto: str) -> set[date]:
    partes = [(int(a), int(m), int(d)) for d, m, a in _DATA_NUMERICA.findall(texto)]
    partes += [(_numero(a), _MESES[m], _numero(d)) for d, m, a in _DATA_EXTENSO.findall(texto)]
    datas = set()
    for ano, mes, dia in partes:
        try:
            datas.add(date(ano, mes, dia))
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
    if campo in CAMPOS_EM_MESES and valor == INDETERMINADO:
        return True
    return bool(re.fullmatch(r"[0-9]{1,5}", valor))  # prazos, em meses ou dias


def _confere(campo: str, valor: str, texto: str) -> bool:
    match campo:
        case TipoCampo.VIGENCIA_INICIO | TipoCampo.VIGENCIA_FIM:
            return valor in {d.isoformat() for d in _datas(texto)}
        case TipoCampo.VIGENCIA_MESES | TipoCampo.PRAZO_SIGILO_MESES:
            if valor == INDETERMINADO:
                return bool(_SEM_FIM.search(texto))
            return int(valor) in _prazos(texto, _PARA_MESES)
        case TipoCampo.PRAZO_AVISO_DENUNCIA_DIAS:
            return int(valor) in _prazos(texto, _PARA_DIAS)
        case TipoCampo.VALOR_MULTA:
            if valor.endswith("%"):
                achados = {Decimal(p.replace(",", ".")) for p in _PERCENTUAL.findall(texto)}
                achados |= {Decimal(_POR_EXTENSO[p]) for p in _PERCENTUAL_EXTENSO.findall(texto)
                            if p in _POR_EXTENSO}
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
