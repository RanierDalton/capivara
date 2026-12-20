"""Sanções administrativas no Portal da Transparência: CEIS e CNEP (D40).

O CEIS lista quem foi impedido de contratar com o poder público; o CNEP, quem foi punido pela Lei
Anticorrupção. Só CNPJ é consultado. O texto da publicação, que pode citar pessoas, é descartado.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal, Protocol, get_args

import httpx
from pydantic import SecretStr

from capivara.adapters.http import get_com_repeticao

URL_BASE = "https://api.portaldatransparencia.gov.br/api-de-dados"
VALIDADE_DO_CACHE = timedelta(hours=24)
MAXIMO_DE_PAGINAS = 5

Cadastro = Literal["ceis", "cnep"]


@dataclass(frozen=True)
class Sancao:
    cadastro: Cadastro
    cnpj: str  # pode ser de outro estabelecimento da mesma empresa
    tipo: str
    orgao: str
    inicio: date | None
    fim: date | None  # None: o portal não informa o fim
    link: str | None


@dataclass(frozen=True)
class ConsultaSancoes:
    """Sem registro só quer dizer "nada encontrado" quando `falha` também é None.

    Uma falha parcial não apaga o que já foi achado: CEIS com sanção e CNEP fora do ar traz os dois.
    """

    consultado_em: datetime
    registros: tuple[Sancao, ...] = ()
    falha: str | None = None


class ClienteSancoes(Protocol):
    def consultar(self, cnpj: str) -> ConsultaSancoes: ...


class _Falha(Exception):
    pass


class PortalTransparencia:
    def __init__(
        self, chave: SecretStr, relogio: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._http = httpx.Client(
            timeout=5, headers={"chave-api-dados": chave.get_secret_value()}
        )
        self._relogio = relogio
        self._cache: dict[str, ConsultaSancoes] = {}

    def consultar(self, cnpj: str) -> ConsultaSancoes:
        agora = self._relogio()
        guardada = self._cache.get(cnpj)
        if guardada and agora - guardada.consultado_em < VALIDADE_DO_CACHE:
            return guardada
        registros: list[Sancao] = []
        falhas = []
        for cadastro in get_args(Cadastro):
            try:
                self._ler_cadastro(cadastro, cnpj, registros)
            except _Falha as erro:
                falhas.append(f"{cadastro.upper()}: {erro}")
        consulta = ConsultaSancoes(agora, tuple(registros), "; ".join(falhas) or None)
        if not falhas:  # falha guardada duraria 24h
            self._cache[cnpj] = consulta
        return consulta

    def _ler_cadastro(self, cadastro: Cadastro, cnpj: str, registros: list[Sancao]) -> None:
        """Acrescenta a `registros` página por página, para uma falha no meio não perder o resto."""
        vistos: set[int] = set()
        for pagina in range(1, MAXIMO_DE_PAGINAS + 1):
            corpo = self._pagina(cadastro, cnpj, pagina)
            try:
                novos = {r["id"]: _ler(cadastro, cnpj, r) for r in corpo if r["id"] not in vistos}
            except (ValueError, KeyError, TypeError, AttributeError):
                raise _Falha("resposta em formato inesperado") from None
            if not novos:  # a API não diz quantas páginas há
                return
            vistos |= novos.keys()
            registros += novos.values()
        raise _Falha("há mais registros do que o limite de leitura")

    def _pagina(self, cadastro: Cadastro, cnpj: str, pagina: int) -> list[dict[str, Any]]:
        try:
            resposta = get_com_repeticao(
                self._http, f"{URL_BASE}/{cadastro}",
                params={"codigoSancionado": cnpj, "pagina": pagina},
            )
        except httpx.TimeoutException:
            raise _Falha("tempo esgotado") from None
        except httpx.TransportError:
            raise _Falha("falha de conexão") from None
        if resposta.status_code in (401, 403):
            raise _Falha("a chave da API foi recusada")
        if resposta.status_code == 429:
            raise _Falha("limite de consultas atingido")
        if resposta.status_code != 200:
            raise _Falha(f"erro {resposta.status_code}")
        try:
            corpo = resposta.json()
        except ValueError:
            corpo = None
        if not isinstance(corpo, list):  # um objeto de erro com 200 não pode virar "nada consta"
            raise _Falha("resposta em formato inesperado")
        return corpo


def _ler(cadastro: Cadastro, cnpj: str, r: dict[str, Any]) -> Sancao:
    encontrado = re.sub(r"[^0-9A-Z]", "", r["sancionado"]["codigoFormatado"].upper())
    # Os 8 primeiros caracteres são a empresa; o resto, a matriz ou a filial. Outra empresa aqui
    # significa que o filtro foi ignorado, e a lista inteira seria atribuída a esta parte.
    if len(encontrado) != 14 or encontrado[:8] != cnpj[:8]:
        raise ValueError("registro de outro CNPJ")
    link = r["linkPublicacao"] or ""
    return Sancao(
        cadastro=cadastro, cnpj=encontrado,
        tipo=r["tipoSancao"]["descricaoResumida"] or "tipo não informado",
        orgao=r["orgaoSancionador"]["nome"] or "órgão não informado",
        inicio=_data(r["dataInicioSancao"]), fim=_data(r["dataFimSancao"]),
        link=link if re.match(r"https?://", link) else None,
    )


def _data(texto: str | None) -> date | None:
    """Campo vazio ou por extenso ("Sem informação") é None. Data em outro formato é erro."""
    if not texto or not re.search(r"\d", texto):
        return None
    return datetime.strptime(texto, "%d/%m/%Y").date()
