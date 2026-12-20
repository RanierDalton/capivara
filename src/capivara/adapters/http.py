"""Repetição comum às consultas públicas. Consulta não muda nada do outro lado, então repetir é seguro."""

from typing import Any

import httpx

TENTATIVAS = 2


def get_com_repeticao(cliente: httpx.Client, url: str, **opcoes: Any) -> httpx.Response:
    """Repete falha de rede e 5xx. Na última tentativa, devolve ou levanta o que acontecer."""
    for _ in range(TENTATIVAS - 1):
        try:
            resposta = cliente.get(url, **opcoes)
        except httpx.TransportError:  # inclui tempo esgotado
            continue
        # 4xx não muda se repetir; insistir num 429 só piora o limite.
        if resposta.status_code < 500:
            return resposta
    return cliente.get(url, **opcoes)
