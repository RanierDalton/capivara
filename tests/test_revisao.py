"""Revisão humana: correção, trilha de auditoria e novo score (D6 e D14)."""

from dataclasses import replace
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
import sqlalchemy as sa
from pydantic import ValidationError
from sqlalchemy.orm import sessionmaker

from capivara.crypto.envelope import decifrar_texto, desembrulhar
from capivara.crypto.pii import parte_ref
from capivara.db.models import Alerta, AnaliseClausula, CampoExtraido, Parte, Revisao, ScoreRisco
from capivara.db.semente import REVISOR_PADRAO
from capivara.servicos.pipeline import receber
from capivara.servicos.revisao import (
    ContratoNaoRevisavel, ItemInvalido, ItemRevisao, RevisaoIncompleta, reconsultar, revisar,
)
from tests.fakes import FakeCadastral, FakeSancoes, deps_de_teste, sancao
from tests.fixtures import extracoes
from tests.fixtures import gerar_ndas as ndas
from tests.test_api import cliente_de, enviar
from tests.test_pipeline import analisar, contrato, ler

pytestmark = pytest.mark.integracao

CRITICOS = {"vigencia_inicio", "vigencia_fim", "vigencia_meses", "renovacao_automatica",
            "valor_multa", "multa_tem_teto"}


def itens(deps, cid, **correcoes) -> list[ItemRevisao]:
    """Um veredito para cada campo e cláusula; `correcoes` traz os valores novos por nome."""
    linhas = [("campo", x.campo, x.id) for x in ler(deps, CampoExtraido, cid)]
    linhas += [("clausula", x.clausula_tipo, x.id) for x in ler(deps, AnaliseClausula, cid)]
    return [
        ItemRevisao(objeto_tipo=tipo, objeto_id=id_, veredito="corrigido",
                    valor_novo=correcoes[nome])
        if nome in correcoes
        else ItemRevisao(objeto_tipo=tipo, objeto_id=id_, veredito="confirmado")
        for tipo, nome, id_ in linhas
    ]


def revisar_tudo(deps, cid, **correcoes):
    return revisar(cid, itens(deps, cid, **correcoes), REVISOR_PADRAO, deps)


def scores(deps, cid) -> list[ScoreRisco]:
    return sorted(ler(deps, ScoreRisco, cid), key=lambda s: s.data_calculo)


def campo(deps, cid, nome) -> CampoExtraido:
    return next(x for x in ler(deps, CampoExtraido, cid) if x.campo == nome)


def abrir(deps, cid, blob):
    return None if blob is None else decifrar_texto(
        blob, desembrulhar(contrato(deps, cid).dek_embrulhada, deps.chaves))


# --- correção e auditoria ---


def test_correcao_guarda_valor_novo_sem_perder_o_extraido(deps):
    cid = analisar(deps)
    revisar_tudo(deps, cid, valor_multa="25000.00")
    multa = campo(deps, cid, "valor_multa")
    assert abrir(deps, cid, multa.valor_extraido) == "50000.00"
    assert abrir(deps, cid, multa.valor_corrigido) == "25000.00"
    assert multa.revisado_por_humano and multa.revisor_id == REVISOR_PADRAO and multa.revisado_em


def test_todo_veredito_gera_linha_de_auditoria(deps):
    cid = analisar(deps)
    revisar_tudo(deps, cid, valor_multa="25000.00", foro="ausente")
    linhas = {r.objeto_id: r for r in ler(deps, Revisao, cid)}
    assert len(linhas) == 17 and {r.usuario_id for r in linhas.values()} == {REVISOR_PADRAO}

    def antes_e_depois(objeto):
        r = linhas[objeto.id]
        return abrir(deps, cid, r.valor_antes), abrir(deps, cid, r.valor_depois)

    foro = next(x for x in ler(deps, AnaliseClausula, cid) if x.clausula_tipo == "foro")
    assert antes_e_depois(campo(deps, cid, "valor_multa")) == ("50000.00", "25000.00")
    assert antes_e_depois(foro) == ("presente", "ausente")
    assert (foro.presente, foro.presente_corrigido) == ("presente", "ausente")
    assert antes_e_depois(campo(deps, cid, "vigencia_fim")) == ("2028-11-30", "2028-11-30")


def test_valor_inventado_pode_ser_corrigido_para_nao_consta(deps):
    with cliente_de(deps) as c:
        local = enviar(c).headers["location"]
        cid = c.get(local).json()["id"]
        revisar_tudo(deps, cid, valor_multa=None)
        multa = next(x for x in c.get(local).json()["campos"] if x["campo"] == "valor_multa")
    assert (multa["valor"], multa["valor_extraido"]) == (None, "50000.00")


# --- score ---


def test_correcao_gera_score_novo_e_mantem_o_antigo(deps):
    cid = analisar(deps)
    (antigo,) = scores(deps, cid)
    devolvido = revisar_tudo(deps, cid, multa_tem_teto="false", foro="ausente")
    primeiro, atual = scores(deps, cid)
    assert (primeiro.id, primeiro.score_composto, primeiro.breakdown) == (
        antigo.id, antigo.score_composto, antigo.breakdown)
    assert atual.score_contratual == devolvido.risco_contratual == 30  # sem teto 20 + foro 10
    assert atual.score_cadastral == antigo.score_cadastral
    assert atual.hash_config_score == deps.config_score.hash


def test_confirmar_tudo_repete_o_mesmo_score(abrir_sessao, engine_migrado):
    # Consulta sem resposta põe o horário no breakdown, e o fuso do banco não pode mudá-lo.
    outro_fuso = sa.create_engine(
        engine_migrado.url, poolclass=sa.NullPool,
        connect_args={"options": "-c timezone=America/Sao_Paulo"},
    )
    for cadastro in (None, FakeCadastral(cnpj=None)):
        deps = deps_de_teste(abrir_sessao)
        deps = replace(deps, cadastro=cadastro) if cadastro else deps
        cid = analisar(deps)
        revisar_tudo(replace(deps, abrir_sessao=sessionmaker(outro_fuso)), cid)
        antes, depois = scores(deps, cid)
        assert depois.breakdown == antes.breakdown and depois.parte_id == antes.parte_id
        assert depois.score_composto == antes.score_composto


def test_nenhum_update_em_scores_risco(deps):
    cid = analisar(deps)
    comandos = []
    engine = deps.abrir_sessao.kw["bind"]

    def espiar(con, cur, sql, *resto):
        comandos.append(sql.lower())

    sa.event.listen(engine, "before_cursor_execute", espiar)
    try:
        revisar_tudo(deps, cid, valor_multa="1.00")
    finally:
        sa.event.remove(engine, "before_cursor_execute", espiar)
    sobre_scores = [c for c in comandos if "scores_risco" in c]
    assert sobre_scores and all(c.startswith("insert") for c in sobre_scores)


# --- o que é obrigatório ---


def test_revisao_completa_leva_a_concluido_e_ativa_os_alertas(deps):
    cid = analisar(deps)
    revisar_tudo(deps, cid, vigencia_fim="2029-11-30")
    assert contrato(deps, cid).status == "concluido"
    alertas = ler(deps, Alerta, cid)
    assert {a.status for a in alertas} == {"ativo"}
    assert {a.data_limite for a in alertas} == {date(2029, 11, 30), date(2029, 10, 1)}


def test_bastam_os_campos_criticos_quando_nada_mais_tem_problema(deps):
    cid = analisar(deps)
    criticos = {x.id for x in ler(deps, CampoExtraido, cid) if x.campo in CRITICOS}
    revisar(cid, [i for i in itens(deps, cid) if i.objeto_id in criticos], REVISOR_PADRAO, deps)
    assert contrato(deps, cid).status == "concluido"


def test_revisao_parcial_nao_grava_nada_e_lista_o_que_falta(deps):
    cid = analisar(deps)
    multa = campo(deps, cid, "valor_multa")
    parcial = [i for i in itens(deps, cid, valor_multa="1.00") if i.objeto_id == multa.id]
    with pytest.raises(RevisaoIncompleta) as erro:
        revisar(cid, parcial, REVISOR_PADRAO, deps)
    assert {p.nome for p in erro.value.pendentes} == CRITICOS - {"valor_multa"}
    assert contrato(deps, cid).status == "aguardando_revisao"
    assert campo(deps, cid, "valor_multa").valor_corrigido is None
    assert ler(deps, Revisao, cid) == [] and len(scores(deps, cid)) == 1


def test_item_sem_evidencia_ou_divergente_tambem_e_obrigatorio(abrir_sessao):
    dados = extracoes.nda_completo()
    dados["campos"][4]["trecho_fonte"] = "sigilo por 36 meses, frase inventada"
    dados["campos"][5]["valor"] = "6"  # o trecho diz 60
    dados["clausulas"][0]["trecho_fonte"] = "cláusula que não está no documento"
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps)
    criticos = {x.id for x in ler(deps, CampoExtraido, cid) if x.campo in CRITICOS}
    with pytest.raises(RevisaoIncompleta) as erro:
        revisar(cid, [i for i in itens(deps, cid) if i.objeto_id in criticos],
                REVISOR_PADRAO, deps)
    assert {(p.nome, p.motivo) for p in erro.value.pendentes} == {
        ("prazo_sigilo_meses", "nao_ancorado"), ("prazo_aviso_denuncia_dias", "diverge"),
        (dados["clausulas"][0]["clausula_tipo"], "nao_ancorado"),
    }


def test_clausula_ambigua_e_obrigatoria_ate_alguem_decidir(abrir_sessao):
    # "ambigua" pesa no score, e o modelo muda de opinião entre execuções (D33).
    dados = extracoes.nda_completo()
    next(c for c in dados["clausulas"] if c["clausula_tipo"] == "foro")["presente"] = "ambigua"
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps)
    so_campos = [i for i in itens(deps, cid) if i.objeto_tipo == "campo"]
    with pytest.raises(RevisaoIncompleta) as erro:
        revisar(cid, so_campos, REVISOR_PADRAO, deps)
    assert [(p.nome, p.motivo) for p in erro.value.pendentes] == [("foro", "ambigua")]

    # Confirmar que é ambígua também é decidir.
    revisar_tudo(deps, cid)
    assert contrato(deps, cid).status == "concluido"


def test_contrato_concluido_aceita_correcao_avulsa(deps):
    cid = analisar(deps)
    revisar_tudo(deps, cid, valor_multa="25000.00")
    multa = campo(deps, cid, "valor_multa")
    revisar(cid, [ItemRevisao(objeto_tipo="campo", objeto_id=multa.id, veredito="corrigido",
                              valor_novo="30000.00")], REVISOR_PADRAO, deps)
    ultima = max((r for r in ler(deps, Revisao, cid) if r.objeto_id == multa.id),
                 key=lambda r: r.criado_em)
    assert abrir(deps, cid, ultima.valor_antes) == "25000.00"  # o valor vigente, não o do modelo
    assert len(scores(deps, cid)) == 3


# --- partes ---

BB = "00000000000191"  # CNPJ público, do Banco do Brasil: válido e ausente do NDA
BETA = "99777555000101"


def com_cnpj_trocado(abrir_sessao, documento=BB):
    """O modelo leu outro documento para a segunda parte."""
    dados = extracoes.nda_completo()
    dados["partes"][1]["documento"] = documento
    deps = deps_de_teste(abrir_sessao, dados)
    return deps, analisar(deps)


def revisar_parte(deps, cid, **veredito):
    parte = max(ler(deps, Parte, cid), key=lambda p: p.ordem)
    item = ItemRevisao(objeto_tipo="parte", objeto_id=parte.id, **veredito)
    return revisar(cid, [*itens(deps, cid), item], REVISOR_PADRAO, deps)


def test_parte_nao_ancorada_impede_a_conclusao(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    with pytest.raises(RevisaoIncompleta) as erro:
        revisar_tudo(deps, cid)
    assert [(p.objeto_tipo, p.nome, p.motivo) for p in erro.value.pendentes] == [
        ("parte", "parte_2", "nao_ancorado")]
    revisar_parte(deps, cid, veredito="confirmado")
    assert contrato(deps, cid).status == "concluido"


def test_corrigir_cnpj_consulta_de_novo_e_muda_o_score(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    # A resposta nova vem do cache, com data mais antiga que a da consulta errada.
    em_cache = replace(deps.cadastro._cnpj, situacao="irregular", descricao_situacao="BAIXADA",
                       razao_social="BETA SERVIÇOS S.A.", consultado_em=datetime(2026, 12, 17, tzinfo=UTC))
    deps = replace(deps, cadastro=FakeCadastral(em_cache))
    score = revisar_parte(deps, cid, veredito="corrigido", valor_novo="99.777.555/0001-01")
    assert deps.cadastro.consultas == [BETA]  # só a parte corrigida volta à rede
    parte = max(ler(deps, Parte, cid), key=lambda p: p.ordem)
    assert parte.cnpj == BETA and parte.nome_razao_social == "BETA SERVIÇOS S.A."
    assert parte.parte_ref == parte_ref(BETA, deps.pepper)
    assert score.risco_cadastral == 100 and score.parte_determinante == 1
    (linha,) = [r for r in ler(deps, Revisao, cid) if r.objeto_tipo == "parte"]
    assert [abrir(deps, cid, x) for x in (linha.valor_antes, linha.valor_depois)] == [BB, BETA]
    with cliente_de(deps) as c:
        saida = c.get(f"/contratos/{cid}").json()["partes"]
    assert len(saida) == 2 and saida[1]["validacao"]["situacao"] == "irregular"


def test_corrigir_para_cpf_nao_grava_cpf_nem_nome_em_claro(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    consultas = len(deps.cadastro.consultas)
    revisar_parte(deps, cid, veredito="corrigido", valor_novo="123.456.789-09")
    parte = max(ler(deps, Parte, cid), key=lambda p: p.ordem)
    assert (parte.tipo_pessoa, parte.cnpj, parte.nome_razao_social) == ("PF", None, None)
    assert parte.cpf_mascarado == "***.***.789-09" and parte.cpf_hash
    (linha,) = [r for r in ler(deps, Revisao, cid) if r.objeto_tipo == "parte"]
    assert abrir(deps, cid, linha.valor_depois) == "***.***.789-09"
    assert len(deps.cadastro.consultas) == consultas  # CPF não sai para a BrasilAPI


def test_documento_que_nao_consta_tira_a_validacao_antiga(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao, "11111111111111")
    assert scores(deps, cid)[0].score_cadastral == 100  # documento inválido
    score = revisar_parte(deps, cid, veredito="corrigido", valor_novo=None)
    assert score.risco_cadastral == 0  # sobra só a primeira parte, regular
    assert max(ler(deps, Parte, cid), key=lambda p: p.ordem).parte_ref is None


def test_documento_digitado_errado_e_recusado(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    with pytest.raises(ItemInvalido) as erro:
        revisar_parte(deps, cid, veredito="corrigido", valor_novo="99777555000102")
    assert "99777555" not in str(erro.value)
    assert contrato(deps, cid).status == "aguardando_revisao"


def trilha(deps, cid) -> dict:
    return {r.atributo: (abrir(deps, cid, r.valor_antes), abrir(deps, cid, r.valor_depois))
            for r in ler(deps, Revisao, cid) if r.objeto_tipo == "parte"}


def test_corrigir_nome_refaz_a_comparacao_sem_ir_a_rede(abrir_sessao):
    dados = extracoes.nda_completo()
    dados["partes"][0]["nome_razao_social"] = "BETA SERVIÇOS S.A."  # o cadastro simulado é um só
    dados["partes"][1]["nome_razao_social"] = "GAMA LTDA"
    deps = deps_de_teste(abrir_sessao, dados)
    deps = replace(deps, cadastro=FakeCadastral(
        replace(deps.cadastro._cnpj, razao_social="BETA SERVIÇOS S.A.")))
    cid = analisar(deps)
    consultas = list(deps.cadastro.consultas)

    def validacao():
        with cliente_de(deps) as c:
            return c.get(f"/contratos/{cid}").json()["partes"][1]["validacao"]

    antes = validacao()
    assert antes["detalhes"]["divergencias"] == ["razao_social"]
    revisar_parte(deps, cid, veredito="corrigido", nome=" Beta Serviços SA ", papel="receptora única")
    depois = validacao()
    assert depois["detalhes"]["divergencias"] == []
    assert depois["data_consulta"] == antes["data_consulta"]
    assert deps.cadastro.consultas == consultas
    assert scores(deps, cid)[0].score_cadastral > scores(deps, cid)[1].score_cadastral == 0
    parte = max(ler(deps, Parte, cid), key=lambda p: p.ordem)
    assert (parte.nome_razao_social, parte.papel_contrato, parte.cnpj) == (
        "Beta Serviços SA", "receptora única", BETA)
    assert trilha(deps, cid) == {
        None: (BETA, BETA), "nome": ("GAMA LTDA", "Beta Serviços SA"),
        "papel": ("receptora", "receptora única")}


def test_corrigir_o_documento_depois_nao_traz_o_nome_antigo_de_volta(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    revisar_parte(deps, cid, veredito="corrigido", nome="BETA NOVA S.A.")
    revisar_parte(deps, cid, veredito="corrigido", valor_novo=BETA)
    parte = max(ler(deps, Parte, cid), key=lambda p: p.ordem)
    assert (parte.nome_razao_social, parte.cnpj) == ("BETA NOVA S.A.", BETA)


def test_nome_de_pessoa_corrigido_continua_cifrado(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    revisar_parte(deps, cid, veredito="corrigido", valor_novo="12345678909")
    revisar_parte(deps, cid, veredito="corrigido", nome="Maria 123.456.789-09")
    parte = max(ler(deps, Parte, cid), key=lambda p: p.ordem)
    assert parte.nome_razao_social is None and parte.cpf_mascarado == "***.***.789-09"
    assert abrir(deps, cid, parte.nome_cifrado).startswith("Maria")
    assert trilha(deps, cid)["nome"][1] == "Maria ***.***.789-09"


def test_revisao_reusa_as_sancoes_e_so_consulta_o_documento_corrigido(abrir_sessao):
    deps, _ = com_cnpj_trocado(abrir_sessao)
    deps = replace(deps, sancoes=FakeSancoes({BB: [sancao(BB)]}))
    cid = analisar(deps)
    assert scores(deps, cid)[0].score_sancoes == 60
    deps.sancoes.consultas.clear()
    score = revisar_parte(deps, cid, veredito="corrigido", valor_novo=BETA)
    assert deps.sancoes.consultas == [BETA]
    assert (score.risco_sancoes, score.faixa_minima_por) == (0, None)
    with cliente_de(deps) as c:
        saida = c.get(f"/contratos/{cid}").json()["partes"]
    assert [p["sancoes"]["registros"] for p in saida] == [[], []]


@pytest.mark.parametrize("novo", ["123.456.789-09", None, BETA])
def test_sancao_do_documento_antigo_nao_fica_com_a_parte(abrir_sessao, novo):
    deps, _ = com_cnpj_trocado(abrir_sessao)
    cid = analisar(replace(deps, sancoes=FakeSancoes({BB: [sancao(BB)]})))
    # Sem cliente agora: a parte fica sem consulta, e não com a consulta do CNPJ errado.
    score = revisar_parte(deps, cid, veredito="corrigido", valor_novo=novo)
    assert score.risco_sancoes == 0  # só a primeira parte, limpa
    with cliente_de(deps) as c:
        assert c.get(f"/contratos/{cid}").json()["partes"][1]["sancoes"] is None


def test_confirmar_tudo_repete_o_score_com_sancoes(deps):
    deps = replace(deps, sancoes=FakeSancoes({BETA: [sancao()]}, falha="CNEP: erro 500"))
    cid = analisar(deps)
    revisar_tudo(deps, cid)
    antes, depois = scores(deps, cid)
    assert antes.score_sancoes == 85 and depois.breakdown == antes.breakdown


# --- consultar de novo (D46) ---


def partes_na_api(deps, cid) -> list[dict]:
    with cliente_de(deps) as c:
        return c.get(f"/contratos/{cid}").json()["partes"]


def test_reconsulta_substitui_a_falha_e_so_mexe_no_score(deps):
    fora_do_ar = replace(deps, cadastro=FakeCadastral(None), sancoes=FakeSancoes(falha="CEIS: erro"))
    cid = analisar(fora_do_ar)
    deps = replace(deps, sancoes=FakeSancoes({BETA: [sancao()]}))
    with cliente_de(deps) as c:
        antes = c.get(f"/contratos/{cid}").json()
        r = c.post(f"/contratos/{cid}/consultas")
    assert r.status_code == 200 and r.json()["sem_resposta"] == []
    depois = r.json()["contrato"]
    assert [p["validacao"]["situacao"] for p in antes["partes"]] == ["indeterminada"] * 2
    assert [p["validacao"]["situacao"] for p in depois["partes"]] == ["ativa"] * 2
    assert [len(p["sancoes"]["registros"]) for p in depois["partes"]] == [0, 1]
    for igual in ("status", "campos", "clausulas", "alertas"):
        assert depois[igual] == antes[igual]
    assert len(scores(deps, cid)) == 2 and ler(deps, Revisao, cid) == []
    assert deps.extrator.chamadas == 1  # só a da análise: o modelo não é pago de novo


def test_falha_nova_nao_apaga_a_resposta_que_ja_existia(deps):
    deps = replace(deps, sancoes=FakeSancoes({BETA: [sancao()]}, falha="CNEP: erro"))
    cid = analisar(deps)
    antes = partes_na_api(deps, cid)
    fora_do_ar = replace(deps, cadastro=FakeCadastral(None), sancoes=FakeSancoes(falha="CEIS: erro"))
    assert reconsultar(cid, fora_do_ar) == ["cadastro", "sancoes"]
    # A Beta tinha uma sanção achada; a Acme só tinha uma falha, que a falha nova substitui.
    depois = partes_na_api(deps, cid)
    assert [p["validacao"] for p in depois] == [p["validacao"] for p in antes]
    assert depois[1]["sancoes"] == antes[1]["sancoes"]
    assert depois[0]["sancoes"]["falha"] == "CEIS: erro"


def test_resposta_repetida_do_cache_nao_gera_score_novo(deps):
    deps = replace(deps, sancoes=FakeSancoes())
    cid = analisar(deps)
    assert reconsultar(cid, deps) == [] and len(scores(deps, cid)) == 1
    mais_novo = replace(deps.cadastro._cnpj, situacao="irregular",
                        consultado_em=datetime(2026, 12, 20, tzinfo=UTC))
    reconsultar(cid, replace(deps, cadastro=FakeCadastral(mais_novo)))
    assert [s.score_cadastral for s in scores(deps, cid)][-1] == 100


def test_reconsulta_usa_o_documento_e_o_nome_corrigidos(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao)
    revisar_parte(deps, cid, veredito="corrigido", valor_novo=BETA, nome="ACME TECNOLOGIA LTDA")
    mais_novo = replace(deps.cadastro._cnpj, consultado_em=datetime(2026, 12, 20, tzinfo=UTC))
    deps = replace(deps, cadastro=FakeCadastral(mais_novo), sancoes=FakeSancoes())
    reconsultar(cid, deps)
    assert BETA in deps.cadastro.consultas and BB not in deps.cadastro.consultas
    assert partes_na_api(deps, cid)[1]["validacao"]["detalhes"]["divergencias"] == []
    assert contrato(deps, cid).status == "concluido"
    # Sem consulta antes, porque não havia chave: agora há.
    assert sorted(deps.sancoes.consultas) == sorted(p["documento"] for p in partes_na_api(deps, cid))


@pytest.mark.parametrize("correcao", [{"valor_novo": BETA}, {"nome": "ACME TECNOLOGIA LTDA"}])
def test_correcao_feita_durante_a_consulta_prevalece(abrir_sessao, correcao):
    deps, cid = com_cnpj_trocado(abrir_sessao)

    class CorrigeNoMeio(FakeSancoes):
        def consultar(self, cnpj):
            if cnpj == BB:
                revisar_parte(deps, cid, veredito="corrigido", **correcao)
            return super().consultar(cnpj)

    mais_novo = replace(deps.cadastro._cnpj, situacao="irregular",
                        consultado_em=datetime(2026, 12, 20, tzinfo=UTC))
    reconsultar(cid, replace(deps, cadastro=FakeCadastral(mais_novo),
                             sancoes=CorrigeNoMeio({BB: [sancao(BB)]})))
    segunda = partes_na_api(deps, cid)[1]
    if "nome" in correcao:
        assert segunda["validacao"]["detalhes"]["divergencias"] == []
        assert segunda["validacao"]["situacao"] == "irregular"
    else:  # a resposta era do CNPJ antigo
        assert (segunda["validacao"]["situacao"], segunda["sancoes"]) == ("ativa", None)


def test_cpf_nao_e_consultado_de_novo(abrir_sessao):
    deps, cid = com_cnpj_trocado(abrir_sessao, "12345678909")
    deps = replace(deps, cadastro=FakeCadastral(None), sancoes=FakeSancoes())
    reconsultar(cid, deps)
    assert len(deps.cadastro.consultas) == len(deps.sancoes.consultas) == 1


def test_rota_de_reconsulta_recusa_contrato_sem_analise(deps):
    with cliente_de(deps) as c:
        local = enviar(c, ndas.pdf_escaneado_sem_texto()).headers["location"]
        assert c.post(f"{local}/consultas").status_code == 409
        assert c.post(f"/contratos/{uuid4()}/consultas").status_code == 404


# --- entradas recusadas ---


@pytest.mark.parametrize(("nome", "valor"), [
    ("valor_multa", "50 mil"), ("vigencia_fim", "30/11/2028"), ("vigencia_fim", "2028-02-31"),
    ("vigencia_meses", "24 meses"), ("vigencia_meses", "²"), ("vigencia_meses", "Indeterminado"),
    ("prazo_aviso_denuncia_dias", "indeterminado"), ("renovacao_automatica", "sim"),
    ("multa_tem_teto", ""), ("foro", "talvez"), ("foro", None),
])
def test_valor_em_formato_errado_e_recusado(deps, nome, valor):
    # Sem isso, uma data mal escrita apagaria os alertas em silêncio.
    cid = analisar(deps)
    with pytest.raises(ItemInvalido):
        revisar_tudo(deps, cid, **{nome: valor})
    assert contrato(deps, cid).status == "aguardando_revisao" and not ler(deps, Revisao, cid)


def test_prazo_indeterminado_e_diferente_de_nao_consta(abrir_sessao):
    dados = extracoes.nda_completo()
    sigilo = next(x for x in dados["campos"] if x["campo"] == "prazo_sigilo_meses")
    sigilo |= {"valor": "indeterminado", "trecho_fonte": "permanecerão por tempo indeterminado"}
    deps = deps_de_teste(abrir_sessao, dados)
    pdf = ndas.nda_sigilo_indeterminado()
    cid = analisar(deps, pdf)
    extraido = campo(deps, cid, "prazo_sigilo_meses")
    assert abrir(deps, cid, extraido.valor_extraido) == "indeterminado"
    assert (extraido.ancoragem, extraido.conferencia) == ("ancorado", "confere")
    # Sem data de fim, um prazo indeterminado não pode gerar alerta nem derrubar a conta.
    revisar_tudo(deps, cid, vigencia_meses="indeterminado", vigencia_fim=None)
    vigencia = campo(deps, cid, "vigencia_meses")
    assert abrir(deps, cid, vigencia.valor_corrigido) == "indeterminado"
    assert contrato(deps, cid).status == "concluido" and not ler(deps, Alerta, cid)


def test_item_repetido_ou_de_outro_contrato_e_recusado(deps):
    cid, outro = analisar(deps), analisar(deps)
    for lista in (itens(deps, cid) + itens(deps, cid)[:1], itens(deps, cid) + itens(deps, outro)):
        with pytest.raises(ItemInvalido):
            revisar(cid, lista, REVISOR_PADRAO, deps)


def test_so_revisa_contrato_ja_analisado(deps):
    cid = receber(ndas.nda_completo(), "NDA", deps)
    with pytest.raises(ContratoNaoRevisavel):
        revisar(cid, [], REVISOR_PADRAO, deps)


def test_item_ambiguo_e_recusado_na_entrada():
    base = {"objeto_tipo": "campo", "objeto_id": uuid4()}
    with pytest.raises(ValidationError):  # corrigir sem dizer para quê
        ItemRevisao(**base, veredito="corrigido")
    with pytest.raises(ValidationError):  # confirmar trazendo outro valor
        ItemRevisao(**base, veredito="confirmado", valor_novo="1")
    with pytest.raises(ValidationError):  # campo não tem nome
        ItemRevisao(**base, veredito="corrigido", valor_novo="1", nome="X")
    parte = {"objeto_tipo": "parte", "objeto_id": uuid4()}
    for errado in ({"veredito": "confirmado", "nome": "X"}, {"veredito": "corrigido", "nome": " "},
                   {"veredito": "corrigido", "papel": None}):
        with pytest.raises(ValidationError):
            ItemRevisao(**parte, **errado)


# --- rota ---


def test_rota_de_revisao_do_inicio_ao_fim(deps):
    with cliente_de(deps) as c:
        local = enviar(c).headers["location"]
        antes = c.get(local).json()
        pendentes = [x for x in antes["campos"] + antes["clausulas"] if x["pendencia"]]
        assert {x["campo"] for x in pendentes} == CRITICOS
        corpo = {"itens": [
            {"objeto_tipo": "campo", "objeto_id": x["id"], "veredito": "confirmado"}
            for x in pendentes
        ]}

        r = c.post(f"{local}/revisao", json={"itens": corpo["itens"][:1]})
        assert r.status_code == 422 and len(r.json()["detail"]["pendentes"]) == 5

        corpo["itens"][0] |= {"veredito": "corrigido", "valor_novo": "formato errado"}
        r = c.post(f"{local}/revisao", json=corpo)
        assert r.status_code == 422 and isinstance(r.json()["detail"], str)

        corpo["itens"][0] = {"objeto_tipo": "campo", "objeto_id": pendentes[0]["id"],
                             "veredito": "confirmado"}
        r = c.post(f"{local}/revisao", json=corpo)
        assert r.status_code == 200 and r.json()["status"] == "concluido"
        assert not any(x["pendencia"] for x in r.json()["campos"])
        assert r.json() == c.get(local).json()
        assert c.post(f"/contratos/{uuid4()}/revisao", json=corpo).status_code == 404


def test_rota_recusa_contrato_com_erro(deps):
    with cliente_de(deps) as c:
        local = enviar(c, ndas.pdf_escaneado_sem_texto()).headers["location"]
        assert c.post(f"{local}/revisao", json={"itens": []}).status_code == 409
