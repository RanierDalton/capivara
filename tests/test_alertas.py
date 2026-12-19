"""Alertas de prazo (D19 e D27). `hoje` é sempre parâmetro: nenhum teste depende do relógio."""

from datetime import date

import pytest

from capivara.llm.esquema import CampoExtraidoLLM
from capivara.servicos.alertas import derivar_alertas, fim_do_prazo

HOJE = date(2026, 11, 30)
FIM = {"vigencia_fim": "2027-06-30"}
RENOVA = FIM | {"renovacao_automatica": "true"}


def derivar(valores, hoje=HOJE, revisados=True):
    campos = [
        CampoExtraidoLLM(campo=c, valor=v, trecho_fonte="t", pagina=1) for c, v in valores.items()
    ]
    return derivar_alertas(campos, revisados=revisados, hoje=hoje)


def datas(alertas, tipo):
    return [a.data_alvo for a in alertas if a.tipo == tipo]


def denuncia(valores, hoje=HOJE):
    (alerta,) = [a for a in derivar(valores, hoje) if a.tipo == "janela_denuncia"]
    return alerta


# --- fim da vigência ---


def test_vigencia_fim_gera_tres_gatilhos():
    alertas = derivar(FIM)
    # 90, 60 e 30 dias antes
    assert datas(alertas, "vigencia_fim") == [date(2027, 4, 1), date(2027, 5, 1), date(2027, 5, 31)]
    assert {a.data_limite for a in alertas} == {date(2027, 6, 30)}


def test_gatilho_no_passado_nao_e_criado_e_o_de_hoje_e():
    assert datas(derivar(FIM, hoje=date(2027, 5, 1)), "vigencia_fim") == [
        date(2027, 5, 1), date(2027, 5, 31)]


@pytest.mark.parametrize("hoje", [date(2027, 6, 1), date(2027, 6, 30)])
def test_contrato_enviado_em_cima_da_hora_alerta_hoje(hoje):
    # Todos os gatilhos passaram, mas o prazo não: é o caso mais urgente, não pode sumir.
    assert datas(derivar(FIM, hoje), "vigencia_fim") == [hoje]


def test_contrato_vencido_nao_gera_alerta():
    assert derivar(RENOVA, hoje=date(2027, 7, 1)) == []


# --- data de fim calculada ---


@pytest.mark.parametrize("inicio, meses, fim", [
    (date(2026, 12, 1), 24, date(2028, 11, 30)),  # igual ao que o NDA sintético declara
    (date(2026, 12, 15), 1, date(2027, 1, 14)),
    (date(2027, 1, 31), 1, date(2027, 2, 28)),  # não existe 31/02
    (date(2028, 1, 31), 1, date(2028, 2, 29)),
    (date(2028, 2, 29), 12, date(2029, 2, 28)),
    (date(2026, 10, 31), 2, date(2026, 12, 30)),
])
def test_fim_do_prazo(inicio, meses, fim):
    assert fim_do_prazo(inicio, meses) == fim


def test_fim_sai_do_inicio_mais_meses():
    alertas = derivar({"vigencia_inicio": "2026-12-01", "vigencia_meses": "24"})
    assert {a.data_limite for a in alertas} == {date(2028, 11, 30)}


def test_fim_declarado_vale_mais_que_o_calculado():
    alertas = derivar(FIM | {"vigencia_inicio": "2026-12-01", "vigencia_meses": "24"})
    assert {a.data_limite for a in alertas} == {date(2027, 6, 30)}


@pytest.mark.parametrize("valores", [
    {},
    {"vigencia_fim": None, "vigencia_inicio": None, "vigencia_meses": "12",
     "renovacao_automatica": "true"},  # Review Focus 4: não inventa data de assinatura
    {"vigencia_inicio": "2026-12-01"},
    {"vigencia_fim": "30/06/2027"},
    {"vigencia_fim": "2027-02-31"},
    {"vigencia_inicio": "2026-12-01", "vigencia_meses": "dois anos"},
    {"vigencia_inicio": "2026-12-01", "vigencia_meses": "0"},
    {"vigencia_inicio": "2026-12-01", "vigencia_meses": "999999999"},
])
def test_sem_data_confiavel_nao_ha_alerta(valores):
    assert derivar(valores) == []


# --- janela de denúncia ---


def test_janela_de_denuncia_usa_o_prazo_do_contrato():
    a = denuncia(RENOVA | {"prazo_aviso_denuncia_dias": "60"})
    assert a.origem_prazo_aviso == "contrato"
    assert a.data_limite == date(2027, 5, 1)  # último dia para denunciar
    assert a.data_alvo == date(2027, 4, 1)  # avisa 30 dias antes, com tempo de agir


@pytest.mark.parametrize("aviso", [None, "sessenta"])
def test_janela_de_denuncia_cai_no_padrao_de_30_dias_quando_omisso(aviso):
    a = denuncia(RENOVA | {"prazo_aviso_denuncia_dias": aviso})
    assert (a.origem_prazo_aviso, a.data_limite) == ("padrao", date(2027, 5, 31))


def test_denuncia_em_cima_da_hora_alerta_hoje():
    hoje = date(2027, 4, 20)
    a = denuncia(RENOVA | {"prazo_aviso_denuncia_dias": "60"}, hoje)
    assert (a.data_alvo, a.data_limite) == (hoje, date(2027, 5, 1))


def test_prazo_de_denuncia_perdido_mantem_so_o_fim_da_vigencia():
    alertas = derivar(RENOVA | {"prazo_aviso_denuncia_dias": "60"}, hoje=date(2027, 5, 2))
    assert {a.tipo for a in alertas} == {"vigencia_fim"}


@pytest.mark.parametrize("renovacao", ["false", None])
def test_sem_renovacao_automatica_nao_ha_janela_de_denuncia(renovacao):  # D22
    alertas = derivar(FIM | {"renovacao_automatica": renovacao, "prazo_aviso_denuncia_dias": "60"})
    assert len(alertas) == 3 and {a.tipo for a in alertas} == {"vigencia_fim"}


def test_aviso_absurdo_nao_quebra():
    alertas = derivar(RENOVA | {"prazo_aviso_denuncia_dias": "999999999999"})
    assert {a.tipo for a in alertas} == {"vigencia_fim"}


# --- comum ---


@pytest.mark.parametrize("revisados, status", [(False, "provisorio"), (True, "ativo")])
def test_data_nao_revisada_nasce_provisoria(revisados, status):
    alertas = derivar(RENOVA, revisados=revisados)
    assert len(alertas) == 4 and {a.status for a in alertas} == {status}


def test_canal_e_sempre_nenhum_e_a_ordem_e_por_data():
    alertas = derivar(RENOVA)
    assert {a.canal for a in alertas} == {"nenhum"}
    assert alertas == sorted(alertas, key=lambda a: a.data_alvo)
    assert all(a.origem_prazo_aviso is None for a in alertas if a.tipo == "vigencia_fim")
