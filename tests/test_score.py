"""Score de risco: 0 é limpo, 100 é o pior (D1)."""

import itertools
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from capivara.adapters.transparencia import ConsultaSancoes
from capivara.llm.esquema import CampoExtraidoLLM, ClausulaAvaliada, TipoClausula
from capivara.servicos.score import calcular, carregar_config, classificar
from capivara.servicos.validacao import ResultadoValidacao
from tests.fakes import sancao

CAMINHO = Path("config/score_nda.yaml")
CFG = carregar_config(CAMINHO)
AGORA = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def val(situacao="ativa", *divergencias, fonte="brasilapi", **bruto) -> ResultadoValidacao:
    return ResultadoValidacao(fonte, situacao, AGORA, list(divergencias), bruto)


def clausulas(ausentes=(), ambiguas=(), risco=None) -> list[ClausulaAvaliada]:
    def presenca(tipo):
        return "ausente" if tipo in ausentes else "ambigua" if tipo in ambiguas else "presente"

    return [
        ClausulaAvaliada(clausula_tipo=t, presente=presenca(t), risco_detectado=risco,
                         trecho_fonte="SEGREDO", pagina=1)
        for t in TipoClausula
    ]


def campos(multa_tem_teto="true") -> list[CampoExtraidoLLM]:
    return [CampoExtraidoLLM(campo="multa_tem_teto", valor=multa_tem_teto, trecho_fonte="SEGREDO",
                             pagina=1)]


def consulta(*registros, falha=None) -> ConsultaSancoes:
    return ConsultaSancoes(AGORA, registros, falha)


def score(validacoes=None, clausulas_=None, campos_=None, cfg=CFG, sancoes=()):
    return calcular(
        [val()] if validacoes is None else validacoes, clausulas_ or clausulas(),
        campos_ or campos(), cfg, sancoes,
    )


def test_contrato_limpo_tem_risco_zero_e_faixa_baixo():
    s = score()
    assert (s.risco_cadastral, s.risco_contratual, s.risco_composto) == (0, 0, 0)
    assert (s.faixa, s.bloqueio_critico, s.breakdown) == ("baixo", False, [])
    assert (s.risco_judicial, s.risco_sancoes) == (None, None)


# --- cadastral ---


@pytest.mark.parametrize("validacao, risco", [
    (val("irregular", descricao_situacao="BAIXADA"), 100),
    (val("invalida", fonte="algoritmo_local"), 100),
    (val("indeterminada", erro="tempo esgotado"), 25),
    (val("ativa", "razao_social"), 20),
    (val("ativa", "cep"), 15),
    (val("ativa", "razao_social", "cep"), 35),
    (val("irregular", "razao_social", "cep", descricao_situacao="BAIXADA"), 100),
])
def test_penalidades_cadastrais(validacao, risco):
    assert score([validacao]).risco_cadastral == risco


def test_com_varias_partes_vale_a_pior():
    # Somar faria um contrato com mais partes parecer mais arriscado só por isso.
    s = score([val("ativa", "cep"), val("indeterminada", erro="x"), val()])
    assert (s.risco_cadastral, s.parte_determinante) == (25, 1)
    assert [(p.parte, p.pontos) for p in s.breakdown] == [(0, 15), (1, 25)]


def test_cpf_valido_nao_soma_pontos_nem_cria_a_dimensao():  # D18 e D24
    cpf = val("indeterminada", fonte="algoritmo_local")
    for validacoes in ([], [None], [cpf], [cpf, None]):
        s = score(validacoes, clausulas(ausentes=["vigencia"]))
        assert s.risco_cadastral is None and s.parte_determinante is None
        assert s.dimensoes_ausentes == ["cadastral", "judicial", "sancoes"]
        assert s.risco_composto == s.risco_contratual == 20
        assert s.pesos_usados == {"contratual": 1}
    assert score([cpf, val("ativa", "cep")]).risco_cadastral == 15


# --- contratual ---


@pytest.mark.parametrize("tipo, pontos", [
    ("definicao_confidencial", 20), ("vigencia", 20), ("rescisao", 15), ("penalidade", 15),
    ("sigilo_pos_termino", 15), ("devolucao", 10), ("excecoes", 10), ("foro", 10), ("cessao", 5),
])
def test_clausula_ausente_cobra_a_tabela_e_ambigua_cobra_metade(tipo, pontos):
    assert score(clausulas_=clausulas(ausentes=[tipo])).risco_contratual == pontos
    assert score(clausulas_=clausulas(ambiguas=[tipo])).risco_contratual == pontos / 2


def test_ambiguas_tem_teto_agregado_de_30():
    s = score(clausulas_=clausulas(ambiguas=list(TipoClausula)))
    assert s.risco_contratual == 30


def test_teto_das_ambiguas_nao_limita_as_ausentes():
    ambiguas = [t for t in TipoClausula if t != "vigencia"]
    assert score(clausulas_=clausulas(["vigencia"], ambiguas)).risco_contratual == 50


@pytest.mark.parametrize("valor, risco", [("false", 20), ("False", 20), ("true", 0), (None, 0)])
def test_multa_sem_teto(valor, risco):
    assert score(campos_=campos(valor)).risco_contratual == risco


def test_dimensao_satura_em_100():
    s = score(clausulas_=clausulas(ausentes=list(TipoClausula)), campos_=campos("false"))
    assert s.risco_contratual == 100


# --- composto ---


def test_renormalizacao_dos_pesos():
    s = score([val("ativa", "cep")], clausulas(ausentes=["vigencia", "devolucao"]))
    assert s.risco_composto == 25.0  # (0,15 x 15 + 0,30 x 30) / 0,45
    assert s.pesos_usados == {"cadastral": 0.3333, "contratual": 0.6667}
    assert s.dimensoes_ausentes == ["judicial", "sancoes"]


@pytest.mark.parametrize("valor, faixa", [
    (0, "baixo"), (29.99, "baixo"), (30, "medio"), (60, "medio"), (60.01, "alto"),
    (85, "alto"), (85.01, "critico"), (100, "critico"),
])
def test_fronteiras_das_faixas(valor, faixa):
    assert classificar(valor, CFG) == faixa


def test_ruido_de_ponto_flutuante_nao_muda_a_faixa():
    # Dimensões iguais têm de dar composto igual a elas, inclusive em cima da fronteira.
    for r in (30, 60, 85):
        cfg = CFG.model_copy(deep=True)
        cfg.cadastral.cep_divergente = r
        cfg.contratual.multa_sem_teto = r
        s = score([val("ativa", "cep")], campos_=campos("false"), cfg=cfg)
        assert s.risco_composto == r and s.faixa == classificar(r, CFG)


@pytest.mark.parametrize("grave, regra", [
    (val("irregular", descricao_situacao="BAIXADA"), "cnpj_irregular"),
    (val("invalida", fonte="algoritmo_local"), "documento_invalido"),
])
def test_fator_grave_leva_a_faixa_minima_sem_mudar_a_nota(grave, regra):  # D26
    s = score([grave])
    assert (s.risco_composto, s.faixa, s.faixa_minima_por) == (33.33, "alto", regra)
    assert sum(p.pontos for p in s.breakdown) == s.risco_cadastral


def test_faixa_minima_vale_para_qualquer_parte():
    baixada = val("irregular", descricao_situacao="BAIXADA")
    assert score([val(), baixada]).faixa == score([baixada, val()]).faixa == "alto"


def test_faixa_minima_nunca_rebaixa():
    s = score([val("invalida", fonte="algoritmo_local")], clausulas(list(TipoClausula)))
    assert (s.faixa, s.faixa_minima_por) == ("critico", None)


def test_dado_nao_confirmado_nao_aciona_a_faixa_minima():
    s = score([val("indeterminada", erro="x")])
    assert (s.faixa, s.faixa_minima_por) == ("baixo", None)


def test_so_o_critico_bloqueia():
    ruim = score([val("invalida", fonte="algoritmo_local")], clausulas(list(TipoClausula)))
    assert (ruim.faixa, ruim.bloqueio_critico) == ("critico", True)


# --- sanções (D40) ---

ANTIGA = {"inicio": date(2015, 1, 1), "fim": date(2017, 1, 1)}
RECENTE = {"inicio": date(2022, 1, 1), "fim": date(2025, 1, 1)}


@pytest.mark.parametrize("registros, risco, regra", [
    ([sancao()], 60, "sancao_vigente"),
    ([sancao(cadastro="cnep")], 80, "sancao_vigente"),
    ([sancao(**RECENTE)], 60, "sancao_encerrada"),
    ([sancao(**ANTIGA)], 30, "sancao_encerrada_antiga"),
    ([sancao(cadastro="cnep", **ANTIGA)], 40, "sancao_encerrada_antiga"),
    # Vários registros do mesmo cadastro contam uma vez, pelo mais grave, em qualquer ordem.
    ([sancao(**ANTIGA), sancao(), sancao(**RECENTE)], 60, "sancao_vigente"),
    ([sancao(), sancao(cadastro="cnep")], 100, "sancao_vigente"),
])
def test_pontos_por_sancao(registros, risco, regra):
    s = score(sancoes=[consulta(*registros)])
    assert s.risco_sancoes == risco and s.breakdown[0].regra == regra
    assert sum(p.pontos for p in s.breakdown if p.dimensao == "sancoes") == risco
    assert s.dimensoes_ausentes == ["judicial"]


@pytest.mark.parametrize("fim, regra", [
    (None, "sancao_vigente"),
    (date(2026, 12, 18), "sancao_vigente"),  # o último dia ainda vale
    (date(2026, 12, 17), "sancao_encerrada"),
    (date(2021, 12, 18), "sancao_encerrada"),  # cinco anos exatos
    (date(2021, 12, 17), "sancao_encerrada_antiga"),
    (date(2020, 2, 29), "sancao_encerrada_antiga"),
])
def test_fronteiras_do_fim_da_sancao(fim, regra):
    assert score(sancoes=[consulta(sancao(fim=fim))]).breakdown[0].regra == regra


def test_sancao_vigente_leva_a_faixa_alta_mesmo_com_o_resto_limpo():
    s = score(sancoes=[consulta(sancao())])
    assert (s.risco_composto, s.faixa, s.faixa_minima_por) == (21.43, "alto", "sancao_vigente")
    assert s.pesos_usados == {"cadastral": 0.2143, "contratual": 0.4286, "sancoes": 0.3571}
    encerrada = score(sancoes=[consulta(sancao(**RECENTE))])
    assert (encerrada.faixa, encerrada.faixa_minima_por) == ("baixo", None)


def test_consulta_de_sancoes_nunca_reduz_a_nota():
    for ausentes in ([], ["foro"], ["vigencia", "rescisao"], list(TipoClausula)):
        sem = score(clausulas_=clausulas(ausentes))
        for c in (consulta(), consulta(sancao(**ANTIGA)), consulta(falha="CNEP: erro 500")):
            assert score(clausulas_=clausulas(ausentes), sancoes=[c]).risco_composto >= sem.risco_composto
    limpa = score(clausulas_=clausulas(list(TipoClausula)), sancoes=[consulta()])
    assert (limpa.risco_sancoes, limpa.faixa) == (0, "alto")
    assert "sancoes" not in limpa.pesos_usados and limpa.dimensoes_ausentes == ["judicial"]


def test_falha_na_consulta_de_sancoes_custa_pontos_e_nao_esconde_o_que_achou():
    s = score(sancoes=[consulta(falha="CEIS: tempo esgotado")])
    assert (s.risco_sancoes, s.faixa, s.faixa_minima_por) == (25, "baixo", None)
    assert "CEIS: tempo esgotado" in s.breakdown[0].fator and "2026-12-18T12:00" in s.breakdown[0].fator
    parcial = score(sancoes=[consulta(sancao(), falha="CNEP: erro 500")])
    assert (parcial.risco_sancoes, parcial.faixa) == (85, "alto")


def test_sancoes_de_varias_partes_vale_a_pior_e_parte_sem_consulta_nao_conta():
    s = score([val(), val()], sancoes=[consulta(sancao(**ANTIGA)), consulta(sancao()), None])
    assert s.risco_sancoes == 60
    assert [(p.parte, p.pontos) for p in s.breakdown] == [(0, 30), (1, 60)]
    assert score(sancoes=[None]).dimensoes_ausentes == ["judicial", "sancoes"]


# --- auditoria ---


def test_breakdown_cita_regra_fator_pontos_e_fonte():
    s = score([val("irregular", descricao_situacao="BAIXADA")], clausulas(ambiguas=["vigencia"]))
    cadastral, contratual = s.breakdown
    assert (cadastral.dimensao, cadastral.regra, cadastral.pontos, cadastral.fonte) == (
        "cadastral", "cnpj_irregular", 100, "brasilapi")
    assert "BAIXADA" in cadastral.fator
    assert (contratual.regra, contratual.pontos, contratual.fonte, contratual.parte) == (
        "clausula_ambigua", 10, "extracao", None)
    assert "vigencia" in contratual.fator


def test_dado_nao_confirmado_registra_motivo_e_horario():  # D9
    (p,) = score([val("indeterminada", erro="tempo esgotado na BrasilAPI")]).breakdown
    assert "tempo esgotado" in p.fator and "2026-12-18T12:00" in p.fator


def test_breakdown_sempre_soma_o_risco():
    # Quem audita precisa chegar ao número só somando as linhas, inclusive quando há teto.
    validacoes = [val(), val("ativa", "cep"), val("irregular", "razao_social", "cep")]
    listas = [[], ["vigencia"], list(TipoClausula)[:5], list(TipoClausula)]
    for v, ausentes, ambiguas, teto in itertools.product(
        validacoes, listas, listas, ("true", "false")
    ):
        s = score([v], clausulas(ausentes, ambiguas), campos(teto))
        for dimensao, risco in (("cadastral", s.risco_cadastral),
                                ("contratual", s.risco_contratual)):
            assert sum(p.pontos for p in s.breakdown if p.dimensao == dimensao) == risco


def test_breakdown_nao_leva_conteudo_do_contrato():  # ele fica em claro no banco
    s = score(clausulas_=clausulas(["vigencia"], ["foro"], "SEGREDO"), campos_=campos("false"))
    assert len(s.breakdown) == 3 and "SEGREDO" not in repr(s)


def test_texto_livre_e_ordem_do_modelo_nao_mudam_o_score():
    base = clausulas(["vigencia", "foro"], ["rescisao"])
    outra = list(reversed(clausulas(["vigencia", "foro"], ["rescisao"], risco="Muito arriscado!")))
    assert score(clausulas_=base) == score(clausulas_=outra)


def test_score_leva_versao_e_hash_do_config():
    s = score()
    assert s.versao_modelo_score == "fase0.2"
    assert s.hash_config_score == CFG.hash and len(CFG.hash) == 64


# --- config ---


def test_hash_muda_com_o_conteudo_e_nao_com_a_quebra_de_linha(tmp_path):
    # O Git no Windows pode trocar LF por CRLF, e a regra continua a mesma.
    unix = CAMINHO.read_bytes().replace(b"\r\n", b"\n")
    (tmp_path / "crlf.yaml").write_bytes(unix.replace(b"\n", b"\r\n"))
    (tmp_path / "outro.yaml").write_bytes(unix.replace(b"cep_divergente: 15", b"cep_divergente: 16"))
    assert carregar_config(tmp_path / "crlf.yaml").hash == CFG.hash
    outro = carregar_config(tmp_path / "outro.yaml")
    assert outro.hash != CFG.hash and outro.cadastral.cep_divergente == 16


@pytest.mark.parametrize("estragar", [
    lambda d: d["contratual"]["clausula_ausente"].pop("foro"),
    lambda d: d["contratual"]["clausula_ausente"].update(inventada=5),
    lambda d: d["cadastral"].update(cep_divergente=-15),
    lambda d: d["cadastral"].update(cep_divergnte=15),
    lambda d: d["pesos"].update(contratual=0),
    lambda d: d["sancoes"]["registro"].pop("cnep"),
    lambda d: d["faixas"].update(medio_a_partir_de=70),
    lambda d: d["faixa_minima"].update(cnpj_irregullar="alto"),
    lambda d: d["faixa_minima"].update(cnpj_irregular="altissimo"),
])
def test_config_errado_falha_ao_carregar(tmp_path, estragar):
    dados = yaml.safe_load(CAMINHO.read_text(encoding="utf-8"))
    estragar(dados)
    (tmp_path / "c.yaml").write_text(yaml.safe_dump(dados), encoding="utf-8")
    with pytest.raises(ValidationError):
        carregar_config(tmp_path / "c.yaml")
