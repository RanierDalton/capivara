from logging.config import fileConfig

import sqlalchemy as sa
from alembic import context

from capivara.db import models  # noqa: F401  registra as tabelas no metadata
from capivara.db.base import Base
from capivara.settings import get_settings

config = context.config
if config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Os testes passam a URL do banco temporário em `attributes`.
engine = sa.create_engine(
    config.attributes.get("url") or get_settings().database_url, poolclass=sa.pool.NullPool
)
with engine.connect() as conexao:
    context.configure(connection=conexao, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
