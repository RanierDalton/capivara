"""Gabarito dos NDAs sintéticos e as chamadas pagas que os testes fazem ao modelo.

Compara propriedades, e não texto: a citação pode mudar entre execuções, o valor não.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal

from capivara.adapters.extrator import ExtratorLlm, ResultadoExtracao, criar_provedor
from capivara.llm.esquema import ExtracaoNDA
from capivara.llm.prompt import INSTRUCAO, SISTEMA
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.conferencia import conferir_valor
from capivara.servicos.texto import extrair_texto
from capivara.servicos.validacao import normalizar_documento
from capivara.settings import Settings
from tests.fixtures import gerar_ndas as ndas

MAX_CHAMADAS = 3  # por execução (D17)
TETO_USD = Decimal("1.00")

COMPLETO = {
    "vigencia_inicio": "2026-12-01", "vigencia_fim": "2028-11-30", "vigencia_meses": "24",
    "renovacao_automatica": "true", "prazo_sigilo_meses": "36",
    "prazo_aviso_denuncia_dias": "60", "valor_multa": "50000.00", "multa_tem_teto": "true",
}
SEM_VIGENCIA = {
    "vigencia_inicio": None, "vigencia_fim": None, "vigencia_meses": None,
    "renovacao_automatica": None, "prazo_aviso_denuncia_dias": None,
}
PJ = {"99888777000100", "99777555000101"}
# Prazo certo com começo incerto: as duas leituras da cláusula são defensáveis.
VIGENCIA_INCERTA = {"vigencia": {"presente", "ambigua"}}


@dataclass(frozen=True)
class Caso:
    gerar: Callable[[], bytes]
    campos: dict[str, str | None]
    documentos: set[str] = field(default_factory=lambda: PJ)
    clausulas: dict[str, set[str]] = field(default_factory=dict)  # as demais são "presente"


CASOS = {
    "nda_completo": Caso(ndas.nda_completo, COMPLETO),
    "nda_sem_multa": Caso(
        ndas.nda_sem_multa, COMPLETO | {"valor_multa": None, "multa_tem_teto": None},
        clausulas={"penalidade": {"ausente"}},
    ),
    "nda_ambiguo": Caso(
        ndas.nda_ambiguo,
        COMPLETO | SEM_VIGENCIA | {"valor_multa": "10000.00", "multa_tem_teto": "false"},
        clausulas={"definicao_confidencial": {"ambigua"}, "vigencia": {"ambigua"}},
    ),
    "nda_pessoa_fisica": Caso(
        ndas.nda_pessoa_fisica, COMPLETO, documentos={"12345678909", "98765432100"}
    ),
    "nda_vigencia_sem_data_base": Caso(
        ndas.nda_vigencia_sem_data_base, COMPLETO | SEM_VIGENCIA | {"vigencia_meses": "12"},
        clausulas=VIGENCIA_INCERTA,
    ),
    "nda_prazo_do_primeiro_envio": Caso(
        ndas.nda_prazo_do_primeiro_envio, COMPLETO | SEM_VIGENCIA | {"vigencia_meses": "18"},
        clausulas=VIGENCIA_INCERTA,
    ),
}


def problemas(nome: str, extracao: ExtracaoNDA) -> list[str]:
    """O que saiu diferente do gabarito. Lista vazia é acerto total."""
    caso = CASOS[nome]
    texto = extrair_texto(caso.gerar())
    achados = []
    documentos = {normalizar_documento(p.documento or "") for p in extracao.partes}
    if documentos != caso.documentos:
        achados.append(f"documentos: {sorted(documentos)}")
    for c in extracao.campos:
        if c.valor != caso.campos[c.campo]:
            achados.append(f"{c.campo}: {c.valor!r}, esperado {caso.campos[c.campo]!r}")
        if conferir_valor(c.campo, c.valor, c.trecho_fonte) == "diverge":
            achados.append(f"{c.campo}: diverge do trecho")
    for c in extracao.clausulas:
        aceitos = caso.clausulas.get(c.clausula_tipo, {"presente"})
        if c.presente not in aceitos:
            achados.append(f"{c.clausula_tipo}: {c.presente}, esperado {sorted(aceitos)}")
    citados = [("parte", True, p.trecho_fonte) for p in extracao.partes]
    citados += [(c.campo, c.valor is not None, c.trecho_fonte) for c in extracao.campos]
    citados += [(c.clausula_tipo, c.presente != "ausente", c.trecho_fonte)
                for c in extracao.clausulas]
    for item, afirma, trecho in citados:
        if afirma and (not trecho or verificar_ancoragem(trecho, texto) != "ancorado"):
            achados.append(f"{item}: trecho não ancorado")
    return achados


def versao_do_pedido() -> str:
    """Muda quando o prompt ou o esquema muda, e aí as respostas gravadas envelhecem."""
    esquema = json.dumps(ExtracaoNDA.model_json_schema(), sort_keys=True)
    return hashlib.sha256(f"{SISTEMA}{INSTRUCAO}{esquema}".encode()).hexdigest()[:16]


chamadas: list[tuple[str, ResultadoExtracao]] = []


def gasto() -> Decimal:
    return sum((r.custo_usd for _, r in chamadas), Decimal(0))


def extrair_ao_vivo(nome: str) -> ResultadoExtracao:
    """CUSTA DINHEIRO. Só recebe NDA sintético, e recusa antes de chamar se passar do limite."""
    if len(chamadas) >= MAX_CHAMADAS or gasto() >= TETO_USD:
        raise RuntimeError(f"limite por execução: {MAX_CHAMADAS} chamadas ou US$ {TETO_USD}")
    resultado = ExtratorLlm(criar_provedor(Settings())).extrair(CASOS[nome].gerar())
    chamadas.append((nome, resultado))
    return resultado
