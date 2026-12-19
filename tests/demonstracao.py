"""Abre a tela com contratos fictícios já analisados. Não chama o LLM nem a BrasilAPI.

    uv run python -m tests.demonstracao

Usa respostas reais gravadas e um banco temporário, apagado ao sair com Ctrl+C. Encerrado à
força, deixa um banco `capivara_teste_*` para trás. Precisa do Postgres do compose. Enviar um
dos NDAs fictícios funciona; qualquer outro PDF é recusado.
"""

import hashlib
import sys
from dataclasses import replace

import uvicorn
from alembic import command
from sqlalchemy.orm import sessionmaker

from capivara.adapters.extrator import ResultadoExtracao
from capivara.llm.provedor import Limites, ProvedorIndisponivel
from capivara.main import criar_app
from capivara.servicos.pipeline import processar, receber
from tests import avaliacao, medicao
from tests.conftest import banco_temporario, config_alembic
from tests.fakes import deps_de_teste, resultado_da_extracao
from tests.fixtures.extracoes import gravacao

EXEMPLOS = ("escaneado_com_ocr", "redacao_confusa", "longo", "contraditorio")


class ExtratorGravado:
    """Responde pelo conteúdo do PDF, com o que o modelo respondeu quando foi pago."""

    def __init__(self) -> None:
        self._respostas: dict[str, dict] = {}
        for nome, caso in avaliacao.CASOS.items():
            self._guardar(caso.gerar(), gravacao(nome)["resposta"])
        for arquivo in sorted(medicao.PASTA.glob("*.json")):
            for r in medicao.gravadas(arquivo):
                self._guardar(medicao.CASOS[r["caso"]].gerar(), r["resposta"])

    def _guardar(self, pdf: bytes, resposta: dict) -> None:
        self._respostas.setdefault(hashlib.sha256(pdf).hexdigest(), resposta)

    def extrair(self, pdf: bytes) -> ResultadoExtracao:
        resposta = self._respostas.get(hashlib.sha256(pdf).hexdigest())
        if resposta is None:
            raise ProvedorIndisponivel("a demonstração só conhece os NDAs fictícios do projeto")
        return resultado_da_extracao(resposta)


def main(porta: int = 8766) -> None:
    with banco_temporario() as engine:
        command.upgrade(config_alembic(engine), "head")
        deps = replace(deps_de_teste(sessionmaker(engine)), extrator=ExtratorGravado(),
                       limites=Limites(bytes=5_000_000, paginas=100))
        for nome in EXEMPLOS:
            processar(receber(medicao.CASOS[nome].gerar(), "NDA", deps), deps)
        print(f"Abra http://127.0.0.1:{porta} (Ctrl+C encerra e apaga o banco)", flush=True)
        uvicorn.run(criar_app(deps), host="127.0.0.1", port=porta, log_level="warning")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:2]))
