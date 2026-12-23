"""Configuração da aplicação, lida do ambiente ou de um `.env` na raiz."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: `CAPIVARA_KEK=` no .env equivale a não definir a variável.
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    # A URL carrega senha, por isso fica fora do repr.
    database_url: str = Field(
        default="postgresql+psycopg://capivara:capivara@127.0.0.1:5432/capivara", repr=False
    )

    blob_endpoint: str = "http://127.0.0.1:9000"
    blob_bucket: str = "capivara"
    blob_access_key: str = "capivara"
    blob_secret_key: SecretStr = SecretStr("capivara-dev")

    # Sem padrão de propósito: quem precisa delas falha explicitamente se faltarem.
    capivara_kek: SecretStr | None = None
    cpf_pepper: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    # Opcional: sem ela, sanções não são consultadas e o score declara a dimensão como ausente.
    portal_transparencia_api_key: SecretStr | None = None

    llm_provider: Literal["anthropic", "gemini"] = "anthropic"
    llm_modelo: str | None = None  # vazio usa o padrão do provedor

    # Opcional: caminho do Tesseract, se ele não estiver no PATH. Sem ele, não há OCR.
    tesseract_cmd: str | None = None

    # Dias de guarda a partir do envio. Vazio: o contrato fica sem prazo.
    retencao_dias: int | None = Field(default=None, ge=1, le=36500)

    score_config_path: str = "config/score_nda.yaml"


@lru_cache
def get_settings() -> Settings:
    return Settings()
