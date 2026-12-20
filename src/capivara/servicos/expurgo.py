"""Expurgo de um contrato: destrói a chave, apaga o arquivo e limpa o que identifica (D15).

As linhas ficam, para a trilha de auditoria, mas sem chave o conteúdo cifrado não abre mais.
"""

import logging
from uuid import UUID

import sqlalchemy as sa

from capivara.db.models import Alerta, ConsultaDeSancoes, Contrato, Parte, ValidacaoCadastral
from capivara.servicos.pipeline import Deps
from capivara.servicos.revisao import ContratoInexistente

log = logging.getLogger(__name__)


class ArquivoNaoApagado(Exception):
    """A chave já foi destruída, mas o arquivo cifrado continua no storage."""


def expurgar(contrato_id: UUID, deps: Deps) -> None:
    """Pode ser repetido: num contrato já expurgado, só tenta apagar o arquivo de novo."""
    with deps.abrir_sessao() as s, s.begin():
        # Trava a linha: espera uma análise ou revisão que esteja gravando neste momento.
        contrato = s.get(Contrato, contrato_id, with_for_update=True)
        if contrato is None:
            raise ContratoInexistente
        chave = contrato.arquivo_url
        contrato.dek_embrulhada = None
        contrato.marca_arquivo = None  # com o pepper, ainda reconheceria o arquivo
        contrato.status = "expurgado"
        # O que está em claro não depende da chave e precisa ser limpo à parte. O pseudônimo
        # também sai: com o pepper, ele volta a apontar para a pessoa.
        partes = sa.select(Parte.id).where(Parte.contrato_id == contrato_id)
        s.execute(sa.update(ValidacaoCadastral).where(ValidacaoCadastral.parte_id.in_(partes))
                  .values(resultado_bruto={}))
        s.execute(sa.update(ConsultaDeSancoes).where(ConsultaDeSancoes.parte_id.in_(partes))
                  .values(cnpj=None, registros=[]))
        s.execute(sa.update(Parte).where(Parte.contrato_id == contrato_id).values(
            nome_razao_social=None, papel_contrato=None, cnpj=None, cpf_mascarado=None,
            cpf_hash=None, parte_ref=None,
        ))
        s.execute(sa.delete(Alerta).where(Alerta.contrato_id == contrato_id))
    # Arquivo por último: se o storage falhar, o que sobra lá já não abre. Na ordem inversa,
    # uma falha no banco deixaria o contrato legível e sem o arquivo.
    try:
        deps.blob.delete(chave)
    except Exception as erro:
        log.error("arquivo do contrato %s não foi apagado: %s", contrato_id, type(erro).__name__)
        raise ArquivoNaoApagado(
            "o contrato já está ilegível, mas o arquivo cifrado não foi apagado; repita o pedido"
        ) from None
