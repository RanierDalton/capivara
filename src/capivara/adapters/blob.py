"""Armazenamento de arquivos (D16).

O store guarda bytes opacos. Quem cifra é o pipeline, antes de chamar `put`: a
chave do contrato nunca chega aqui.
"""

from typing import Protocol

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from capivara.settings import Settings


class BlobNaoEncontrado(Exception):
    """Não há objeto com essa chave."""


class BlobStore(Protocol):
    def put(self, chave: str, dados: bytes) -> None: ...

    def get(self, chave: str) -> bytes: ...

    def delete(self, chave: str) -> None:
        """Remove o objeto; não falha se ele já não existir."""
        ...

    def existe(self, chave: str) -> bool: ...


def _codigo(erro: ClientError) -> str:
    return erro.response.get("Error", {}).get("Code", "")


class S3BlobStore:
    """Serve para MinIO e S3. Cria o bucket se ele não existir."""

    def __init__(self, settings: Settings) -> None:
        self._bucket = settings.blob_bucket
        self._s3 = boto3.client(
            "s3",
            endpoint_url=settings.blob_endpoint,
            region_name="us-east-1",
            aws_access_key_id=settings.blob_access_key,
            aws_secret_access_key=settings.blob_secret_key.get_secret_value(),
            config=Config(connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 3}),
        )
        self._garantir_bucket()

    def _garantir_bucket(self) -> None:
        # HEAD não tem corpo, então o código de erro é o status HTTP. Só 404
        # significa ausência; 403 (credencial errada) precisa subir.
        try:
            self._s3.head_bucket(Bucket=self._bucket)
        except ClientError as erro:
            if _codigo(erro) != "404":
                raise
            try:
                self._s3.create_bucket(Bucket=self._bucket)
            except self._s3.exceptions.BucketAlreadyOwnedByYou:
                pass  # outro processo criou entre as duas chamadas

    def put(self, chave: str, dados: bytes) -> None:
        self._s3.put_object(Bucket=self._bucket, Key=chave, Body=dados)

    def get(self, chave: str) -> bytes:
        try:
            return self._s3.get_object(Bucket=self._bucket, Key=chave)["Body"].read()
        except self._s3.exceptions.NoSuchKey:
            raise BlobNaoEncontrado(chave) from None

    def delete(self, chave: str) -> None:
        self._s3.delete_object(Bucket=self._bucket, Key=chave)

    def existe(self, chave: str) -> bool:
        try:
            self._s3.head_object(Bucket=self._bucket, Key=chave)
        except ClientError as erro:
            if _codigo(erro) == "404":
                return False
            raise
        return True
