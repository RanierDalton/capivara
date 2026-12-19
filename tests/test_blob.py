"""O mesmo contrato é exigido do fake e do MinIO real.

Sem isso, um fake que se comporta diferente faria os testes do pipeline mentirem.
"""

from uuid import uuid4

import boto3
import pytest
from botocore.exceptions import ClientError

from capivara.adapters.blob import BlobNaoEncontrado, S3BlobStore
from capivara.crypto.envelope import cifrar, decifrar, gerar_dek
from capivara.settings import Settings
from tests.fakes import FakeBlobStore


@pytest.fixture(scope="module")
def s3():
    """Cliente próprio do teste, para olhar o bucket sem passar pelo adapter."""
    s = Settings()
    return boto3.client(
        "s3", endpoint_url=s.blob_endpoint, region_name="us-east-1",
        aws_access_key_id=s.blob_access_key,
        aws_secret_access_key=s.blob_secret_key.get_secret_value(),
    )


@pytest.fixture(scope="module")
def settings_de_teste(s3):
    """Bucket temporário com nome único; o de desenvolvimento nunca é tocado."""
    settings = Settings(blob_bucket=f"capivara-teste-{uuid4().hex[:12]}")
    yield settings
    try:
        objetos = s3.list_objects_v2(Bucket=settings.blob_bucket).get("Contents", [])
    except s3.exceptions.NoSuchBucket:
        return
    for objeto in objetos:
        s3.delete_object(Bucket=settings.blob_bucket, Key=objeto["Key"])
    s3.delete_bucket(Bucket=settings.blob_bucket)


@pytest.fixture
def blob_store_real(settings_de_teste):
    return S3BlobStore(settings_de_teste)


@pytest.fixture(params=["fake", pytest.param("minio", marks=pytest.mark.integracao)])
def blob_store(request):
    if request.param == "fake":
        return FakeBlobStore()
    return request.getfixturevalue("blob_store_real")


@pytest.fixture
def chave():
    return f"contratos/{uuid4()}"


@pytest.mark.parametrize("dados", [b"", b"\x00\xff" * 100, bytes(12 * 1024**2)],
                         ids=["vazio", "binario", "12MB"])
def test_put_e_get_devolvem_os_mesmos_bytes(blob_store, chave, dados):
    blob_store.put(chave, dados)
    assert blob_store.existe(chave)
    assert blob_store.get(chave) == dados


def test_put_na_mesma_chave_substitui(blob_store, chave):
    blob_store.put(chave, b"a")
    blob_store.put(chave, b"b")
    assert blob_store.get(chave) == b"b"


def test_chave_inexistente(blob_store, chave):
    assert not blob_store.existe(chave)
    with pytest.raises(BlobNaoEncontrado):
        blob_store.get(chave)


def test_delete_remove_e_e_idempotente(blob_store, chave):
    blob_store.put(chave, b"x")
    blob_store.delete(chave)
    blob_store.delete(chave)
    assert not blob_store.existe(chave)


@pytest.mark.integracao
def test_objeto_no_bucket_nao_contem_texto_claro(blob_store_real, settings_de_teste, s3, chave):
    dek = gerar_dek()
    blob_store_real.put(chave, cifrar(b"INFORMACAO CONFIDENCIAL", dek))
    crus = s3.get_object(Bucket=settings_de_teste.blob_bucket, Key=chave)["Body"].read()
    assert b"CONFIDENCIAL" not in crus
    assert decifrar(crus, dek) == b"INFORMACAO CONFIDENCIAL"


@pytest.mark.integracao
def test_abrir_de_novo_preserva_o_bucket(settings_de_teste, chave):
    S3BlobStore(settings_de_teste).put(chave, b"x")
    assert S3BlobStore(settings_de_teste).get(chave) == b"x"


@pytest.mark.integracao
def test_credencial_errada_nao_parece_blob_ausente(settings_de_teste, blob_store_real):
    # "Sem acesso" virar "não existe" faria o expurgo declarar apagado o que continua lá.
    errado = settings_de_teste.model_copy(update={"blob_access_key": "intruso"})
    with pytest.raises(ClientError):
        S3BlobStore(errado)
