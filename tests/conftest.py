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
