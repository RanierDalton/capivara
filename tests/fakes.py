"""Implementações em memória dos Protocols, para testar sem rede."""

import base64
import json
from datetime import UTC, date, datetime
from decimal import Decimal

from pydantic import SecretStr

from capivara.adapters.blob import BlobNaoEncontrado
from capivara.adapters.brasilapi import CadastroIndisponivel, RespostaCep, RespostaCnpj
from capivara.adapters.extrator import ResultadoExtracao
from capivara.adapters.transparencia import ConsultaSancoes, Sancao
from capivara.crypto.keys import EnvKeyProvider
from capivara.llm.esquema import ExtracaoNDA
from capivara.llm.provedor import Limites
from capivara.servicos.pipeline import Deps
from capivara.servicos.score import carregar_config
from capivara.settings import Settings
from tests.fixtures import extracoes


class FakeBlobStore:
    def __init__(self) -> None:
        self._objetos: dict[str, bytes] = {}

    def put(self, chave: str, dados: bytes) -> None:
        self._objetos[chave] = dados

    def get(self, chave: str) -> bytes:
        try:
            return self._objetos[chave]
        except KeyError:
            raise BlobNaoEncontrado(chave) from None

    def delete(self, chave: str) -> None:
        self._objetos.pop(chave, None)

    def existe(self, chave: str) -> bool:
        return chave in self._objetos

    def vazio(self) -> bool:
        return not self._objetos


class ExtratorFake:
    """Devolve sempre o mesmo resultado e conta as chamadas."""

    def __init__(self, resultado: ResultadoExtracao) -> None:
        self._resultado = resultado
        self.chamadas = 0

    def extrair(self, pdf: bytes) -> ResultadoExtracao:
        self.chamadas += 1
        return self._resultado


class FakeCadastral:
    """Devolve as respostas dadas e anota o que foi consultado. `None` simula falha."""

    def __init__(self, cnpj: RespostaCnpj | None = None, cep: RespostaCep | None = None) -> None:
        self._cnpj, self._cep = cnpj, cep
        self.consultas: list[str] = []

    def cnpj(self, cnpj: str) -> RespostaCnpj:
        self.consultas.append(cnpj)
        return self._ou_falha(self._cnpj)

    def cep(self, cep: str) -> RespostaCep:
        self.consultas.append(cep)
        return self._ou_falha(self._cep)

    @staticmethod
    def _ou_falha(resposta):
        if resposta is None:
            raise CadastroIndisponivel("sem resposta no teste")
        return resposta


class FakeSancoes:
    """Devolve, por CNPJ, os registros dados. CNPJ que não está no dicionário não tem sanção."""

    def __init__(self, registros: dict[str, list[Sancao]] | None = None,
                 falha: str | None = None) -> None:
        self._registros, self._falha = registros or {}, falha
        self.consultas: list[str] = []

    def consultar(self, cnpj: str) -> ConsultaSancoes:
        self.consultas.append(cnpj)
        return ConsultaSancoes(datetime(2026, 12, 18, 15, tzinfo=UTC),
                               tuple(self._registros.get(cnpj, ())), self._falha)


def sancao(cnpj: str = "99777555000101", **troca) -> Sancao:
    return Sancao(**{
        "cadastro": "ceis", "cnpj": cnpj, "tipo": "Impedimento", "orgao": "Prefeitura Fictícia",
        "inicio": date(2026, 1, 10), "fim": date(2028, 1, 10), "link": "https://exemplo.invalid/do",
    } | troca)


def resultado_da_extracao(dados: dict) -> ResultadoExtracao:
    return ResultadoExtracao(
        extracao=ExtracaoNDA.model_validate(dados), tokens_entrada=1, tokens_saida=1,
        custo_usd=Decimal("0.01"), payload_bruto=json.dumps(dados), modelo="falso",
    )


class FakeOcr:
    """Devolve o texto combinado e anota as páginas pedidas (a primeira é 0)."""

    def __init__(self, texto: str) -> None:
        self.texto, self.pedidas = texto, []

    def ler(self, pdf, paginas):
        self.pedidas += paginas
        return [self.texto for _ in paginas]


def deps_de_teste(abrir_sessao, dados: dict | None = None) -> Deps:
    cadastro = RespostaCnpj(
        situacao="ativa", descricao_situacao="ATIVA", razao_social="ACME TECNOLOGIA LTDA",
        cep="01310100", municipio="SAO PAULO", uf="SP",
        consultado_em=datetime(2026, 12, 18, tzinfo=UTC),
    )
    chave = SecretStr(base64.b64encode(b"k" * 32).decode())
    return Deps(
        abrir_sessao=abrir_sessao,
        blob=FakeBlobStore(),
        extrator=ExtratorFake(resultado_da_extracao(dados or extracoes.nda_completo())),
        cadastro=FakeCadastral(cadastro),
        chaves=EnvKeyProvider(Settings(_env_file=None, capivara_kek=chave)),
        pepper=b"p" * 32,
        config_score=carregar_config("config/score_nda.yaml"),
        limites=Limites(bytes=200_000, paginas=3),
        hoje=lambda: date(2026, 12, 18),
    )
