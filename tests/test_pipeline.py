"""Pipeline de análise com Postgres de verdade; LLM, blob e BrasilAPI são simulados."""

import logging
from dataclasses import replace
from datetime import date

import pytest
import sqlalchemy as sa

from capivara.crypto.envelope import decifrar, decifrar_texto, desembrulhar
from capivara.db.models import (
    Alerta, AnaliseClausula, CampoExtraido, ConsultaDeSancoes, Contrato, Parte, ScoreRisco,
    ValidacaoCadastral,
)
from capivara.llm.provedor import ProvedorIndisponivel
from capivara.crypto.pii import marca_do_arquivo
from capivara.servicos.expurgo import expurgar
from capivara.servicos.pipeline import JaRecebido, encerrar_interrompidos, processar, receber
from tests.fakes import FakeBlobStore, FakeCadastral, FakeSancoes, deps_de_teste, sancao
from tests.fixtures import extracoes
from tests.fixtures import gerar_ndas as ndas

pytestmark = pytest.mark.integracao


def analisar(deps, pdf=None):
    # Cada chamada é outro arquivo, senão o segundo envio do mesmo PDF seria recusado.
    contrato_id = receber(pdf or ndas.outro_envio(), "NDA", deps)
    processar(contrato_id, deps)
    return contrato_id


def ler(deps, modelo, contrato_id):
    with deps.abrir_sessao() as s:
        coluna = Contrato.id if modelo is Contrato else modelo.contrato_id
        return list(s.scalars(sa.select(modelo).where(coluna == contrato_id)))


def contrato(deps, contrato_id) -> Contrato:
    (c,) = ler(deps, Contrato, contrato_id)
    return c


def com_pessoa_fisica():
    dados = extracoes.nda_completo()
    trecho = "MARIA EXEMPLO DA SILVA, brasileira, inscrita no CPF sob o nº 123.456.789-09"
    dados["partes"][0] |= {"tipo_pessoa": "PF", "nome_razao_social": "MARIA EXEMPLO DA SILVA",
                           "documento": "12345678909", "cep": None, "trecho_fonte": trecho}
    return dados


# --- receber ---


def test_receber_guarda_o_pdf_cifrado(deps):
    pdf = ndas.nda_completo()
    c = contrato(deps, receber(pdf, "NDA", deps))
    assert c.status == "recebido" and c.tipo == "NDA"
    guardado = deps.blob.get(c.arquivo_url)
    assert b"%PDF" not in guardado
    assert decifrar(guardado, desembrulhar(c.dek_embrulhada, deps.chaves)) == pdf


def test_falha_no_banco_nao_deixa_blob_orfao(deps):
    def banco_fora():
        raise RuntimeError("banco fora")

    with pytest.raises(RuntimeError):
        receber(ndas.nda_completo(), "NDA", replace(deps, abrir_sessao=banco_fora))
    assert deps.blob.vazio()


# --- caminho feliz ---


def test_pipeline_completo_popula_tudo(deps):
    cid = analisar(deps)
    c = contrato(deps, cid)
    assert (c.status, c.erro_motivo) == ("aguardando_revisao", None)  # D6: sempre há críticas
    dek = desembrulhar(c.dek_embrulhada, deps.chaves)
    assert "CONFIDENCIALIDADE" in decifrar_texto(c.texto_gabarito, dek)
    assert decifrar_texto(c.payload_llm, dek).startswith("{")

    partes = ler(deps, Parte, cid)
    assert {p.cnpj for p in partes} == {"99888777000100", "99777555000101"}
    assert all(p.parte_ref and p.ancoragem == "ancorado" for p in partes)

    campos = {x.campo: x for x in ler(deps, CampoExtraido, cid)}
    assert len(campos) == 8
    assert decifrar_texto(campos["valor_multa"].valor_extraido, dek) == "50000.00"
    assert campos["valor_multa"].conferencia == "confere"
    assert not any(x.revisado_por_humano for x in campos.values())

    assert len(ler(deps, AnaliseClausula, cid)) == 9
    alertas = ler(deps, Alerta, cid)
    assert {a.tipo for a in alertas} == {"vigencia_fim", "janela_denuncia"}
    assert {a.status for a in alertas} == {"provisorio"}
    assert date(2028, 10, 1) in {a.data_limite for a in alertas}  # 60 dias antes de 30/11/2028


def test_validacao_e_score_ficam_ligados_a_parte_certa(deps):
    cid = analisar(deps)
    beta = next(p for p in ler(deps, Parte, cid) if p.cnpj == "99777555000101")
    (score,) = ler(deps, ScoreRisco, cid)
    # O cadastro falso responde "ACME" para as duas, então só a Beta diverge.
    assert (score.score_cadastral, score.parte_id) == (20, beta.id)
    assert score.score_composto == 6.67 and score.faixa == "baixo"
    assert score.breakdown["penalidades"][0]["regra"] == "razao_social_divergente"
    assert score.breakdown["dimensoes_ausentes"] == ["judicial", "sancoes"]
    with deps.abrir_sessao() as s:
        v = s.scalars(sa.select(ValidacaoCadastral).filter_by(parte_id=beta.id)).one()
        assert v.situacao == "ativa" and v.resultado_bruto["divergencias"] == ["razao_social"]


# --- sinais que pedem revisão ---


def test_trecho_inventado_fica_nao_ancorado(abrir_sessao):
    dados = extracoes.nda_completo()
    dados["campos"][6] |= {"valor": "90000.00", "trecho_fonte": "multa de R$ 90.000,00 por evento"}
    dados["clausulas"][0]["trecho_fonte"] = "cláusula que não está no documento"
    dados["campos"][4]["trecho_fonte"] = None  # valor sem evidência nenhuma
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps)
    campos = {x.campo: x.ancoragem for x in ler(deps, CampoExtraido, cid)}
    assert campos["valor_multa"] == campos["prazo_sigilo_meses"] == "nao_ancorado"
    assert campos["vigencia_fim"] == "ancorado"
    clausulas = {x.clausula_tipo: x.ancoragem for x in ler(deps, AnaliseClausula, cid)}
    assert clausulas[dados["clausulas"][0]["clausula_tipo"]] == "nao_ancorado"


def test_pdf_adulterado_depois_da_extracao_desancora_a_multa(deps):
    # "Pronto quando" 5: a resposta é a real, e o PDF tem outra multa.
    penalidade = ndas.CLAUSULAS["penalidade"].replace("50.000,00 (cinquenta", "70.000,00 (setenta")
    adulterado = ndas._montar(
        ndas.PARTES_PJ, ndas.CLAUSULAS | {"penalidade": penalidade}, ndas.FECHO_COM_DATA)
    cid = analisar(deps, adulterado)
    campos = {x.campo: x.ancoragem for x in ler(deps, CampoExtraido, cid)}
    assert campos["valor_multa"] == "nao_ancorado" and campos["vigencia_fim"] == "ancorado"
    assert contrato(deps, cid).status == "aguardando_revisao"


def test_valor_que_diverge_do_trecho_e_marcado(abrir_sessao):  # D22
    dados = extracoes.nda_completo()
    dados["campos"][6]["valor"] = "5000.00"
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps)
    multa = next(x for x in ler(deps, CampoExtraido, cid) if x.campo == "valor_multa")
    assert (multa.ancoragem, multa.conferencia) == ("ancorado", "diverge")


def test_documento_que_nao_esta_no_pdf_desancora_a_parte(abrir_sessao):
    # O nome confere, mas o CNPJ válido é de outra empresa: validaríamos a empresa errada.
    dados = extracoes.nda_completo()
    dados["partes"][0]["documento"] = "00000000000191"
    deps = deps_de_teste(abrir_sessao, dados)
    partes = {p.cnpj: p.ancoragem for p in ler(deps, Parte, analisar(deps))}
    assert partes == {"00000000000191": "nao_ancorado", "99777555000101": "ancorado"}


def test_ausencia_declarada_nao_tem_ancoragem(abrir_sessao):
    dados = extracoes.nda_completo()
    dados["campos"][6] |= {"valor": None, "trecho_fonte": None, "pagina": None}
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps)
    multa = next(x for x in ler(deps, CampoExtraido, cid) if x.campo == "valor_multa")
    assert (multa.valor_extraido, multa.trecho_fonte, multa.ancoragem) == (None, None, None)


# --- dados pessoais ---


@pytest.mark.parametrize("tipo", ["PF", "PJ"])  # PJ: o modelo pode errar o tipo
def test_cpf_e_nome_de_pessoa_nunca_ficam_em_claro(abrir_sessao, tipo):
    dados = com_pessoa_fisica()
    dados["partes"][0]["tipo_pessoa"] = tipo
    deps = deps_de_teste(abrir_sessao, dados)
    cid = analisar(deps, ndas.nda_pessoa_fisica())
    parte = next(p for p in ler(deps, Parte, cid) if p.cpf_hash)
    assert parte.cpf_mascarado == "***.***.789-09" and parte.parte_ref
    assert (parte.cnpj, parte.nome_razao_social) == (None, None)
    dek = desembrulhar(contrato(deps, cid).dek_embrulhada, deps.chaves)
    assert decifrar_texto(parte.nome_cifrado, dek) == "MARIA EXEMPLO DA SILVA"


def test_documento_de_tamanho_errado_nao_e_gravado_em_claro(abrir_sessao):
    dados = com_pessoa_fisica()
    dados["partes"][0]["documento"] = "1234567890"  # CPF com um dígito perdido
    deps = deps_de_teste(abrir_sessao, dados)
    parte = next(p for p in ler(deps, Parte, analisar(deps)) if p.tipo_pessoa == "PF")
    assert (parte.cnpj, parte.cpf_mascarado, parte.cpf_hash) == (None, None, None)


# --- falhas ---


def test_pdf_sem_texto_termina_em_erro_sem_gastar_token(deps):
    cid = analisar(deps, ndas.pdf_escaneado_sem_texto())
    c = contrato(deps, cid)
    assert c.status == "erro" and "digitalizado" in c.erro_motivo
    assert deps.extrator.chamadas == 0


def test_falha_do_provedor_vira_motivo_legivel(deps):
    class ForaDoAr:
        def extrair(self, pdf):
            raise ProvedorIndisponivel("conta sem créditos")

    deps = replace(deps, extrator=ForaDoAr())
    c = contrato(deps, analisar(deps))
    assert (c.status, c.erro_motivo) == ("erro", "conta sem créditos")


def test_erro_inesperado_nao_vaza_conteudo_nem_deixa_gravacao_parcial(deps, caplog):
    # Montado aqui porque o traceback mostra a linha de código do `raise`, que não é dado.
    mensagem = "SEGREDO do contrato"

    class Quebrado:
        def cnpj(self, cnpj):
            raise RuntimeError(mensagem)

    deps = replace(deps, cadastro=Quebrado())
    with caplog.at_level(logging.DEBUG):
        cid = analisar(deps)
    c = contrato(deps, cid)
    assert (c.status, c.erro_motivo) == ("erro", "erro interno durante a análise")
    assert "SEGREDO" not in caplog.text and "RuntimeError" in caplog.text
    assert ler(deps, Parte, cid) == []
    assert c.payload_llm is not None  # a resposta já foi paga, então fica guardada


def test_brasilapi_fora_do_ar_nao_impede_a_analise(deps):
    deps = replace(deps, cadastro=FakeCadastral(cnpj=None))
    cid = analisar(deps)
    assert contrato(deps, cid).status == "aguardando_revisao"
    assert ler(deps, ScoreRisco, cid)[0].score_cadastral == 25


# --- sanções (D40) ---

BETA = "99777555000101"


def test_sancoes_sao_gravadas_por_parte_e_entram_no_score(deps):
    deps = replace(deps, sancoes=FakeSancoes({BETA: [sancao()]}))
    cid = analisar(deps)
    (score,) = ler(deps, ScoreRisco, cid)
    assert (score.score_sancoes, score.faixa) == (60, "alto")
    assert score.breakdown["faixa_minima_por"] == "sancao_vigente"
    with deps.abrir_sessao() as s:
        linhas = {x.cnpj: x for x in s.scalars(sa.select(ConsultaDeSancoes))}
    # "Nada encontrado" também fica gravado: é diferente de não ter consultado.
    assert linhas["99888777000100"].registros == [] and linhas["99888777000100"].falha is None
    assert linhas[BETA].registros[0]["fim"] == "2028-01-10"


def test_cpf_e_documento_invalido_nao_saem_para_o_portal(abrir_sessao):
    dados = com_pessoa_fisica()
    dados["partes"][1]["documento"] = "99777555000102"
    deps = replace(deps_de_teste(abrir_sessao, dados), sancoes=FakeSancoes())
    cid = analisar(deps, ndas.nda_pessoa_fisica())
    assert deps.sancoes.consultas == []
    assert ler(deps, ScoreRisco, cid)[0].score_sancoes is None


def test_portal_fora_do_ar_nao_impede_a_analise(deps):
    deps = replace(deps, sancoes=FakeSancoes(falha="CEIS: tempo esgotado"))
    cid = analisar(deps)
    assert contrato(deps, cid).status == "aguardando_revisao"
    assert ler(deps, ScoreRisco, cid)[0].score_sancoes == 25


# --- repetição e interrupção ---


def test_mesmo_pdf_devolve_a_analise_que_ja_existe(deps):  # D42
    pdf = ndas.nda_completo()
    cid = analisar(deps, pdf)
    with pytest.raises(JaRecebido) as repetido:
        receber(pdf, "NDA", deps)
    assert (repetido.value.contrato_id, repetido.value.status) == (cid, "aguardando_revisao")
    assert deps.extrator.chamadas == 1 and len(deps.blob._objetos) == 1
    assert analisar(deps, ndas.outro_envio(pdf)) != cid  # outro arquivo, outra análise


def test_marca_do_arquivo_tem_chave(deps):
    import hashlib

    pdf = ndas.nda_completo()
    c = contrato(deps, analisar(deps, pdf))
    # Um SHA-256 puro deixaria quem tem o banco e uma cópia do contrato confirmar o envio.
    assert c.marca_arquivo == marca_do_arquivo(pdf, deps.pepper)
    assert c.marca_arquivo != hashlib.sha256(pdf).hexdigest()
    assert c.marca_arquivo != marca_do_arquivo(pdf, b"q" * 32)


def test_pdf_que_deu_erro_ou_foi_expurgado_pode_ser_enviado_de_novo(deps):
    escaneado = ndas.pdf_escaneado_sem_texto()
    com_erro = analisar(deps, escaneado)
    assert contrato(deps, com_erro).status == "erro"
    assert analisar(deps, escaneado) != com_erro  # a mensagem de erro manda reenviar

    pdf = ndas.nda_completo()
    apagado = analisar(deps, pdf)
    expurgar(apagado, deps)
    assert contrato(deps, apagado).marca_arquivo is None
    assert analisar(deps, pdf) != apagado


def test_dois_envios_ao_mesmo_tempo_ficam_com_uma_analise(deps):
    pdf = ndas.nda_completo()
    primeiro = []

    class OutroEnvioNoMeio(FakeBlobStore):
        """Enquanto este grava o arquivo, outro pedido com o mesmo PDF termina antes."""

        def put(self, chave, dados):
            super().put(chave, dados)
            if not primeiro:
                primeiro.append(receber(pdf, "NDA", replace(deps, blob=FakeBlobStore())))

    blob = OutroEnvioNoMeio()
    with pytest.raises(JaRecebido) as repetido:
        receber(pdf, "NDA", replace(deps, blob=blob))
    assert repetido.value.contrato_id == primeiro[0]
    assert blob.vazio()  # o arquivo do perdedor não fica órfão
    assert len(ler(deps, Contrato, primeiro[0])) == 1




def test_processar_de_novo_nao_repete_nada(deps):
    cid = analisar(deps)
    processar(cid, deps)
    assert deps.extrator.chamadas == 1 and len(ler(deps, ScoreRisco, cid)) == 1


def test_contrato_encerrado_no_meio_da_analise_nao_recebe_resultado(deps):
    # Simula um expurgo enquanto o modelo responde.
    class ExpurgaNoMeio:
        def extrair(self, pdf):
            with deps.abrir_sessao.begin() as s:
                s.execute(sa.update(Contrato).values(status="expurgado", dek_embrulhada=None))
            return deps.extrator.extrair(pdf)

    cid = analisar(replace(deps, extrator=ExpurgaNoMeio()))
    c = contrato(deps, cid)
    assert (c.status, c.payload_llm, c.texto_gabarito) == ("expurgado", None, None)
    assert ler(deps, Parte, cid) == []


def test_analise_interrompida_vira_erro_ao_reiniciar(deps):
    pronto = analisar(deps)
    parado = receber(ndas.nda_completo(), "NDA", deps)
    encerrar_interrompidos(deps)
    c = contrato(deps, parado)
    assert c.status == "erro" and "interrompida" in c.erro_motivo
    assert contrato(deps, pronto).status == "aguardando_revisao"
