from functools import lru_cache

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Session

from capivara.settings import get_settings


class Base(DeclarativeBase):
    # Nomes previsíveis de constraint: sem isso, migração futura não tem como citá-las.
    metadata = sa.MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


@lru_cache
def get_engine() -> sa.Engine:
    # hide_parameters: sem isso, a mensagem de erro do SQL traz os valores gravados.
    return sa.create_engine(get_settings().database_url, hide_parameters=True)


def get_session() -> Session:
    """Abre uma sessão; quem chama fecha (`with get_session() as s:`)."""
    return Session(get_engine())
