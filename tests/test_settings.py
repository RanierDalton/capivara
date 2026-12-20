from capivara.settings import Settings


def test_le_do_ambiente(monkeypatch):
    monkeypatch.setenv("BLOB_BUCKET", "outro")
    assert Settings(_env_file=None).blob_bucket == "outro"


def test_segredos_nao_vazam_no_repr(monkeypatch):
    for nome in ("CAPIVARA_KEK", "CPF_PEPPER", "ANTHROPIC_API_KEY", "GEMINI_API_KEY",
                 "PORTAL_TRANSPARENCIA_API_KEY", "BLOB_SECRET_KEY"):
        monkeypatch.setenv(nome, "valor-secreto")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:valor-secreto@h/db")
    assert "valor-secreto" not in repr(Settings(_env_file=None))


def test_chave_da_api_e_opcional(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert Settings(_env_file=None).anthropic_api_key is None


def test_chave_vazia_no_env_conta_como_ausente(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    assert Settings(_env_file=None).anthropic_api_key is None
