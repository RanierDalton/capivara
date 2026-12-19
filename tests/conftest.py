"""Fixtures de banco.

Cada execução cria bancos temporários com nome único no Postgres do compose e os
apaga no fim. O banco de desenvolvimento nunca é tocado.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from capivara.settings import Settings

RAIZ = Path(__file__).resolve().parents[1]


def pytest_collection_modifyitems(config, items):
    # `-m "not integracao"` também selecionaria os testes pagos: eles exigem pedido explícito.
    if "live" not in config.option.markexpr:
        for item in items:
            if item.get_closest_marker("live"):
                item.add_marker(pytest.mark.skip(reason="custa dinheiro; rode com -m live"))


def pytest_terminal_summary(terminalreporter):
    from tests.avaliacao import chamadas, gasto

    for nome, r in chamadas:
        terminalreporter.write_line(
            f"{nome}: {r.modelo}, {r.tokens_entrada}+{r.tokens_saida} tokens, US$ {r.custo_usd}")
    if chamadas:
        terminalreporter.write_line(f"custo total: US$ {gasto()}")


def config_alembic(engine: sa.Engine) -> Config:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.attributes["url"] = engine.url
    return cfg


@contextmanager
def banco_temporario() -> Iterator[sa.Engine]:
    url = sa.make_url(Settings().database_url)
    nome = f"capivara_teste_{uuid4().hex[:12]}"
    admin = sa.create_engine(
        url, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 5}
    )
    with admin.connect() as con:
        con.execute(sa.text(f'CREATE DATABASE "{nome}"'))
    engine = sa.create_engine(url.set(database=nome))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as con:
            con.execute(sa.text(f'DROP DATABASE "{nome}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def engine_migrado() -> Iterator[sa.Engine]:
    with banco_temporario() as engine:
        command.upgrade(config_alembic(engine), "head")
        yield engine


@pytest.fixture
def engine_descartavel() -> Iterator[sa.Engine]:
    """Banco só deste teste, para os que alteram o schema."""
    with banco_temporario() as engine:
        command.upgrade(config_alembic(engine), "head")
        yield engine


@pytest.fixture
def sessao(engine_migrado):
    """Sessão cujo conteúdo é sempre desfeito no fim do teste."""
    from sqlalchemy.orm import Session

    with engine_migrado.connect() as con:
        transacao = con.begin()
        with Session(con, join_transaction_mode="create_savepoint") as s:
            yield s
        transacao.rollback()


@pytest.fixture
def abrir_sessao(engine_migrado):
    """Sessões com commit de verdade, para código que abre as suas. Limpa tudo no fim."""
    from sqlalchemy.orm import sessionmaker

    yield sessionmaker(engine_migrado)
    with engine_migrado.begin() as con:
        con.execute(sa.text("TRUNCATE contratos CASCADE"))


@pytest.fixture
def deps(abrir_sessao):
    """Pipeline completo com banco real e o resto simulado."""
    from tests.fakes import deps_de_teste

    return deps_de_teste(abrir_sessao)
