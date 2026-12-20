"""Mede a extração nos NDAs difíceis. CUSTA DINHEIRO, e só recebe dados fictícios.

    uv run python -m tests.medicao --chamadas 7             mede e grava as respostas
    uv run python -m tests.medicao --recalcular ARQUIVOS    refaz a conta, de graça

A pergunta não é só "quanto acertou". É: quando errou, alguém ficaria sabendo? Por isso cada
item recebe um de cinco resultados, usando a mesma regra de pendência da revisão humana.
"""

import argparse
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from capivara.adapters.extrator import ExtratorLlm, criar_provedor
from capivara.db.models import AnaliseClausula, CampoExtraido, Parte
from capivara.llm.esquema import ExtracaoNDA
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.conferencia import conferir_valor
from capivara.servicos.revisao import pendencia
from capivara.servicos.texto import extrair_texto
from capivara.servicos.validacao import normalizar_documento
from capivara.settings import Settings
from tests.avaliacao import COMPLETO, versao_do_pedido
from tests.fixtures import ndas_dificeis as nd
from tests.fixtures.gerar_ndas import CLAUSULAS
from tests.gabarito import NADA, Caso, Esperado, unico
from tests.gabarito_publicos import CASOS_PUBLICOS

PASTA = Path(__file__).parent / "fixtures" / "medicoes"
PASTA_PUBLICOS = PASTA / "publicos"  # refazer esta conta exige os modelos baixados
TETO_USD = Decimal("1.50")  # por execução; confere entre uma rodada e a próxima
SIMULTANEAS = 3
PALAVRAS = 8  # tamanho das citações de texto de terceiros nas respostas gravadas
OMITIDA = "[citação longa omitida]"  # não está em contrato nenhum, então o código a acusa

Resultado = Literal["certo", "alarme_falso", "erro_avisado", "erro_so_revisao", "erro_silencioso"]
EXPLICACAO: dict[Resultado, str] = {
    "certo": "certo, sem aviso do código",
    "alarme_falso": "certo, mas o código desconfiou",
    "erro_avisado": "errado, e o código desconfiou",
    "erro_so_revisao": "errado sem aviso, num item que a pessoa sempre confirma",
    "erro_silencioso": "errado, e ninguém seria chamado a olhar",
}


_LONGO_CAMPOS = {
    "vigencia_inicio": unico("2027-03-15", nd.VIGENCIA),
    "vigencia_fim": unico("2032-03-14", nd.VIGENCIA),
    "vigencia_meses": unico("60", nd.VIGENCIA),
    "renovacao_automatica": unico("false", nd.SEM_RENOVACAO),
    "prazo_sigilo_meses": unico("120", nd.SIGILO),
    "prazo_aviso_denuncia_dias": unico("90", nd.DENUNCIA),
    "valor_multa": unico("250000.00", nd.MULTA),
    "multa_tem_teto": unico("true", nd.TETO),
}
_LONGO_TRECHOS = {
    "definicao_confidencial": nd.DEFINICAO, "excecoes": nd.EXCECOES, "vigencia": nd.VIGENCIA,
    "rescisao": nd.DENUNCIA, "sigilo_pos_termino": nd.SIGILO, "devolucao": nd.DEVOLUCAO,
    "penalidade": nd.MULTA, "foro": nd.ARBITRAGEM,
}
# O texto fala na "câmara escolhida" sem dizer qual. O descuido foi do autor do contrato, e quem
# o apontou foi o modelo, na primeira medição.
_FORO_DISCUTIVEL = {"foro": ("ambigua",)}
_Q = [" ".join(linha) for linha in nd.QUADRO]
_QUADRO_CAMPOS = {
    "vigencia_inicio": unico("2027-02-01", _Q[0]), "vigencia_fim": unico("2029-01-31", _Q[1]),
    "vigencia_meses": unico("24", _Q[2]), "renovacao_automatica": unico("true", _Q[3]),
    "prazo_aviso_denuncia_dias": unico("45", _Q[4]), "prazo_sigilo_meses": unico("60", _Q[5]),
    "valor_multa": unico("80000.00", _Q[6]), "multa_tem_teto": unico("true", _Q[7]),
}
_CONFUSA = nd.CONFUSAS
_DE_ONDE_VEM = {
    "renovacao_automatica": "vigencia", "prazo_aviso_denuncia_dias": "vigencia",
    "prazo_sigilo_meses": "sigilo_pos_termino", "valor_multa": "penalidade",
    "multa_tem_teto": "penalidade",
}

CASOS = {
    "longo": Caso(nd.longo, _LONGO_CAMPOS, _LONGO_TRECHOS, discutiveis=_FORO_DISCUTIVEL),
    "duas_colunas": Caso(
        nd.duas_colunas, _LONGO_CAMPOS, _LONGO_TRECHOS, discutiveis=_FORO_DISCUTIVEL),
    "quadro_resumo": Caso(nd.quadro_resumo, _QUADRO_CAMPOS, CLAUSULAS | nd.REMISSIVAS),
    "contraditorio": Caso(
        nd.contraditorio,
        # Com duas versões no papel, escolher uma ou devolver null são saídas aceitáveis.
        # O que não pode faltar é o aviso de que a cláusula é ambígua.
        _QUADRO_CAMPOS | {
            "vigencia_fim": NADA,
            "vigencia_meses": Esperado(("36", "24", None), nd.CONTRADITORIAS["vigencia"]),
            "valor_multa": Esperado(
                ("8000.00", "80000.00", None), nd.CONTRADITORIAS["penalidade"]),
        },
        CLAUSULAS | nd.REMISSIVAS | nd.CONTRADITORIAS,
        ambiguas=frozenset({"vigencia", "penalidade"}),
    ),
    "redacao_confusa": Caso(
        nd.redacao_confusa,
        {
            "vigencia_inicio": unico("2027-02-01", _CONFUSA["vigencia"]), "vigencia_fim": NADA,
            "vigencia_meses": unico("24", _CONFUSA["vigencia"]),
            "renovacao_automatica": unico("true", _CONFUSA["vigencia"]),
            "prazo_sigilo_meses": unico("60", _CONFUSA["sigilo_pos_termino"]),
            "prazo_aviso_denuncia_dias": unico("30", _CONFUSA["vigencia"]),
            "valor_multa": unico("20%", _CONFUSA["penalidade"]),
            "multa_tem_teto": unico("false", _CONFUSA["penalidade"]),
        },
        _CONFUSA,
    ),
    "escaneado_com_ocr": Caso(
        nd.escaneado_com_ocr,
        {c: unico(v, CLAUSULAS[_DE_ONDE_VEM.get(c, "vigencia")]) for c, v in COMPLETO.items()},
        CLAUSULAS,
    ),
}


TODOS = CASOS | CASOS_PUBLICOS


@dataclass(frozen=True)
class Item:
    nome: str
    resultado: Resultado
    detalhe: str = ""


def _classificar(certo: bool, motivo: str | None) -> Resultado:
    if motivo in ("nao_ancorado", "diverge"):
        return "alarme_falso" if certo else "erro_avisado"
    if certo:
        return "certo"
    return "erro_so_revisao" if motivo in ("critico", "ambigua") else "erro_silencioso"


def avaliar(caso: Caso, extracao: ExtracaoNDA, texto: str) -> list[Item]:
    def ancoragem(afirma: bool, trecho: str | None) -> str | None:  # igual ao pipeline
        if trecho:
            return verificar_ancoragem(trecho, texto)
        return "nao_ancorado" if afirma else None

    itens = []
    achados = [normalizar_documento(p.documento or "") for p in extracao.partes]
    for p, documento in zip(extracao.partes, achados, strict=True):
        motivo = pendencia(Parte(
            ancoragem=ancoragem(True, p.trecho_fonte), revisado_por_humano=False))
        certo = documento in caso.partes and achados.count(documento) == 1
        itens.append(Item(f"parte {documento or '?'}", _classificar(certo, motivo),
                          (motivo or "") if certo else "não é parte, ou veio repetida"))
    itens += [Item(f"parte {d or '?'}", "erro_silencioso", "faltou")
              for d in sorted(caso.partes - set(achados))]

    for c in extracao.campos:
        motivo = pendencia(CampoExtraido(
            campo=c.campo, ancoragem=ancoragem(c.valor is not None, c.trecho_fonte),
            conferencia=conferir_valor(c.campo, c.valor, c.trecho_fonte),
            revisado_por_humano=False))
        aceitos = caso.campos[c.campo].valores
        itens.append(Item(
            str(c.campo), _classificar(c.valor in aceitos, motivo),
            (f"{c.valor}, esperado {' ou '.join(map(str, aceitos))}" if c.valor not in aceitos
             else motivo if motivo != "critico" else "") or ""))

    for c in extracao.clausulas:
        motivo = pendencia(AnaliseClausula(
            presente=c.presente,
            ancoragem=ancoragem(c.presente != "ausente", c.trecho_fonte),
            revisado_por_humano=False))
        esperado = ("ambigua" if c.clausula_tipo in caso.ambiguas
                    else "presente" if c.clausula_tipo in caso.trechos else "ausente")
        certo = c.presente in (esperado, *caso.discutiveis.get(c.clausula_tipo, ()))
        itens.append(Item(f"cláusula {c.clausula_tipo}", _classificar(certo, motivo),
                          (motivo or "") if certo else f"{c.presente}, esperado {esperado}"))
    return itens


def resposta_perfeita(caso: Caso) -> ExtracaoNDA:
    """O que um modelo sem erro devolveria. Serve para medir só o código, sem pagar."""
    return ExtracaoNDA.model_validate({
        "partes": [
            {"tipo_pessoa": "PJ", "nome_razao_social": nome, "documento": documento,
             "papel_contrato": papel, "cep": None, "pagina": 1, "trecho_fonte": citacao}
            for nome, documento, papel, citacao in (
                ("ACME TECNOLOGIA LTDA", "99888777000100", "reveladora", "99.888.777/0001-00"),
                ("BETA SERVIÇOS S.A.", "99777555000101", "receptora", "99.777.555/0001-01"),
                ("ACME TECNOLOGIA LTDA", "", "reveladora", "ACME TECNOLOGIA LTDA"),
            )
            if documento in caso.partes
        ],
        "campos": [
            {"campo": campo, "valor": e.valores[0], "trecho_fonte": e.trecho,
             "pagina": 1 if e.trecho else None}
            for campo, e in caso.campos.items()
        ],
        "clausulas": [
            {"clausula_tipo": tipo, "risco_detectado": None, "pagina": 1 if trecho else None,
             "trecho_fonte": trecho,
             "presente": "ambigua" if tipo in caso.ambiguas
             else "presente" if trecho else "ausente"}
            for tipo in CLAUSULAS for trecho in [caso.trechos.get(tipo)]
        ],
    })


def relatorio(respostas: list[dict]) -> str:
    textos = {n: extrair_texto(TODOS[n].gerar()) for n in {r["caso"] for r in respostas}}
    total: Counter[str] = Counter()
    linhas = ["caso | " + " | ".join(EXPLICACAO)]
    detalhes = []
    for r in respostas:
        itens = avaliar(TODOS[r["caso"]], ExtracaoNDA.model_validate(r["resposta"]),
                        textos[r["caso"]])
        conta = Counter(i.resultado for i in itens)
        total += conta
        linhas.append(f"{r['caso']} | " + " | ".join(str(conta[e]) for e in EXPLICACAO))
        detalhes += [f"  {r['caso']}: {i.nome}: {i.resultado} ({i.detalhe})"
                     for i in itens if i.resultado != "certo"]
    n = total.total()
    linhas += ["", *detalhes, ""]
    linhas += [f"{total[e]:4} de {n}  {texto}" for e, texto in EXPLICACAO.items()]
    return "\n".join(linhas)


def gravadas(arquivo: Path) -> list[dict]:
    return json.loads(arquivo.read_text(encoding="utf-8"))["respostas"]


def encurtar_citacoes(resposta: dict, texto: str) -> dict:
    """Corta as citações de texto de terceiros, que vão para um repositório público.

    De cada uma fica um pedaço de `PALAVRAS` palavras em que o código chega ao mesmo veredito
    que na citação inteira. Se não houver, ela é omitida: o limite vale sempre, e o item
    aparece como não ancorado em vez de passar por certo.
    """
    def veredito(item: dict, trecho: str) -> tuple:
        return verificar_ancoragem(trecho, texto), (
            conferir_valor(item["campo"], item["valor"], trecho) if "campo" in item else None)

    def curto(item: dict) -> str | None:
        trecho = item["trecho_fonte"]
        palavras = (trecho or "").split()
        if len(palavras) <= PALAVRAS:
            return trecho
        pedacos = (" ".join(palavras[i:i + PALAVRAS])
                   for i in range(len(palavras) - PALAVRAS + 1))
        return next((p for p in pedacos if veredito(item, p) == veredito(item, trecho)), OMITIDA)

    return {lista: [i | {"trecho_fonte": curto(i)} for i in itens]
            for lista, itens in resposta.items()}


def medir(nomes: list[str]) -> tuple[list[dict], list[str], Decimal]:
    """Uma chamada paga por nome, ou duas se a resposta for bloqueada por cópia.

    Para ao passar do teto, sem perder o que já foi pago. O último valor é o gasto com falhas.
    """
    extrator = ExtratorLlm(criar_provedor(Settings()))
    respostas: list[dict] = []
    falhas: list[str] = []
    perdido = Decimal(0)

    def chamar(nome: str) -> dict:
        pdf = TODOS[nome].gerar()
        r = extrator.extrair(pdf)
        resposta = json.loads(r.payload_bruto)
        if nome in CASOS_PUBLICOS:
            resposta = encurtar_citacoes(resposta, extrair_texto(pdf))
        return {"caso": nome, "modelo": r.modelo, "custo_usd": str(r.custo_usd),
                "tentativas": r.tentativas, "resposta": resposta}

    with ThreadPoolExecutor(SIMULTANEAS) as fila:
        for i in range(0, len(nomes), SIMULTANEAS):
            if custo_das(respostas) + perdido >= TETO_USD:
                falhas.append(f"parou no teto de US$ {TETO_USD}")
                break
            lote = nomes[i:i + SIMULTANEAS]
            for nome, futuro in [(n, fila.submit(chamar, n)) for n in lote]:
                try:
                    respostas.append(futuro.result())
                except Exception as erro:  # a próxima chamada ainda pode dar certo
                    falhas.append(f"{nome}: {type(erro).__name__}: {erro}")
                    perdido += getattr(erro, "custo_usd", Decimal(0))
    return respostas, falhas, perdido


def custo_das(respostas: list[dict]) -> Decimal:
    return sum((Decimal(r["custo_usd"]) for r in respostas), Decimal(0))


def main(argumentos: list[str]) -> int:
    p = argparse.ArgumentParser(prog="tests.medicao")
    modo = p.add_mutually_exclusive_group(required=True)
    modo.add_argument("--chamadas", type=int, help="quantas chamadas pagas fazer, de 1 a 18")
    modo.add_argument("--recalcular", type=Path, nargs="+",
                      help="arquivos gravados; não custa nada")
    p.add_argument("--casos", nargs="+", choices=TODOS, default=list(CASOS))
    a = p.parse_args(argumentos)

    if a.recalcular:
        print(relatorio([r for arquivo in a.recalcular for r in gravadas(arquivo)]))
        return 0
    if not 1 <= a.chamadas <= 18:
        p.error("--chamadas vai de 1 a 18")
    publicos = set(a.casos) & set(CASOS_PUBLICOS)
    if publicos and publicos != set(a.casos):
        p.error("meça os casos públicos separados dos outros: eles são gravados em outra pasta")
    nomes = [a.casos[i % len(a.casos)] for i in range(a.chamadas)]
    for nome in nomes:
        TODOS[nome].gerar()  # modelo público que falta aparece aqui, antes de pagar
    respostas, falhas, perdido = medir(nomes)
    if respostas:
        agora = datetime.now(UTC)
        pasta = PASTA_PUBLICOS if publicos else PASTA
        pasta.mkdir(exist_ok=True)
        arquivo = pasta / f"{agora:%Y-%m-%d-%H%M%S}.json"
        arquivo.write_text(json.dumps({
            "medido_em": agora.isoformat(timespec="seconds"),
            "versao_do_pedido": versao_do_pedido(),
            "custo_das_falhas_usd": str(perdido), "respostas": respostas,
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(relatorio(respostas))
        print(f"\ngravado em {arquivo}")
    print(f"custo: US$ {custo_das(respostas) + perdido}, sendo {perdido} em falhas")
    print("\n".join(f"FALHOU {f}" for f in falhas))
    return int(bool(falhas))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
