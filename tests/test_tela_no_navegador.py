"""A tela de revisão num Chrome de verdade, do clique ao que fica gravado no banco.

Usa o Chrome instalado na máquina, sem baixar outro. O modelo e a BrasilAPI são simulados.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
import uvicorn
from playwright.sync_api import Dialog, Locator, Page, Request, Route, expect, sync_playwright

from capivara.main import criar_app
from capivara.servicos.expurgo import expurgar
from capivara.servicos.pipeline import processar, receber
from tests.fakes import (
    ExtratorFake, FakeOcr, FakeSancoes, deps_de_teste, resultado_da_extracao, sancao,
)
from tests.fixtures import extracoes
from tests.fixtures import gerar_ndas as ndas

pytestmark = [pytest.mark.integracao, pytest.mark.navegador]


@contextmanager
def servidor(deps) -> Iterator[str]:
    """A aplicação de verdade numa porta livre: o TestClient não atende um navegador."""
    s = uvicorn.Server(uvicorn.Config(criar_app(deps), host="127.0.0.1", port=0,
                                      log_level="warning", timeout_graceful_shutdown=5))
    linha = threading.Thread(target=s.run, daemon=True)
    linha.start()
    try:
        while not s.started:
            assert linha.is_alive(), "o servidor de teste não subiu"
            linha.join(0.02)
        yield f"http://127.0.0.1:{s.servers[0].sockets[0].getsockname()[1]}"
    finally:
        s.should_exit = True
        linha.join(15)


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as p:
        navegador = p.chromium.launch(channel="chrome")
        yield navegador
        navegador.close()


@pytest.fixture
def abrir(chrome, abrir_sessao):
    """Sobe a aplicação e abre a tela. No fim, nenhum teste pode ter deixado erro de script."""
    abertos, erros = [], []

    def _abrir(dados: dict | None = None, extrator=None, sancoes=None) -> SimpleNamespace:
        deps = replace(deps_de_teste(abrir_sessao, dados), sancoes=sancoes)
        if extrator:
            deps = replace(deps, extrator=extrator)
        contexto_servidor = servidor(deps)
        url = contexto_servidor.__enter__()
        contexto = chrome.new_context(locale="pt-BR", timezone_id="America/Sao_Paulo")
        abertos.append((contexto, contexto_servidor))
        contexto.set_default_timeout(10_000)
        pagina = contexto.new_page()
        pagina.on("pageerror", lambda e: erros.append(str(e)))
        # Resposta de erro da API também sai no console, e há testes que a provocam.
        pagina.on("console", lambda m: erros.append(m.text) if m.type == "error"
                  and not m.text.startswith("Failed to load resource") else None)
        return SimpleNamespace(pagina=pagina, url=url, deps=deps)

    yield _abrir
    for contexto, contexto_servidor in abertos:
        contexto.close()
        contexto_servidor.__exit__(None, None, None)
    assert erros == []


@pytest.fixture
def em_revisao(abrir):
    """Um contrato já analisado, aberto na tela."""
    def _abrir(dados: dict | None = None, sancoes=None) -> SimpleNamespace:
        t = abrir(dados, sancoes=sancoes)
        t.id = receber(ndas.nda_completo(), "NDA", t.deps)
        processar(t.id, t.deps)
        t.pagina.goto(f"{t.url}/#/contratos/{t.id}")
        expect(t.pagina.get_by_role("heading", name="Precisa da sua decisão")).to_be_visible()
        return t
    return _abrir


def item(pagina: Page, titulo: str) -> Locator:
    return pagina.get_by_role("article", name=titulo, exact=True)


def clicar(onde: Page | Locator, botao: str) -> None:
    onde.get_by_role("button", name=botao, exact=True).click()


def concluir(pagina: Page) -> Locator:
    return pagina.get_by_role("button", name="Concluir revisão")


def confirmar_o_que_falta(pagina: Page) -> None:
    obrigatorios = pagina.locator(".grupo", has=pagina.get_by_role(
        "heading", name="Precisa da sua decisão"))
    botoes = obrigatorios.get_by_role("button", name="Confirmar", exact=True)
    while botoes.count():
        botoes.first.click()


def consultar(t: SimpleNamespace) -> dict:
    return t.pagina.request.get(f"{t.url}/contratos/{t.id}").json()


def campo(contrato: dict, nome: str) -> dict:
    return next(c for c in contrato["campos"] if c["campo"] == nome)


def test_do_envio_do_pdf_a_revisao_concluida(abrir):
    class ExtratorQueEspera(ExtratorFake):
        liberado = threading.Event()

        def extrair(self, pdf):
            assert self.liberado.wait(20)
            return super().extrair(pdf)

    extrator = ExtratorQueEspera(resultado_da_extracao(extracoes.nda_completo()))
    t = abrir(extrator=extrator)
    p = t.pagina
    p.goto(t.url)
    expect(p.get_by_role("heading", name="Nenhum contrato espera revisão")).to_be_visible()
    p.get_by_label("Enviar um NDA em PDF").set_input_files(
        {"name": "nda.pdf", "mimeType": "application/pdf", "buffer": ndas.nda_completo()})
    clicar(p, "Analisar")
    expect(p.get_by_role("heading", name="Analisando o contrato")).to_be_visible()

    extrator.liberado.set()  # a tela tem de perceber sozinha que a análise acabou
    expect(p.get_by_role("heading", name="ACME TECNOLOGIA LTDA e BETA SERVIÇOS S.A.")).to_be_visible()
    t.id = p.url.rsplit("/", 1)[1]
    obrigatorios = [c for c in consultar(t)["campos"] if c["pendencia"]]
    assert len(obrigatorios) >= 5
    expect(p.get_by_text(f"0 de {len(obrigatorios)} obrigatórios decididos")).to_be_visible()
    expect(concluir(p)).to_be_disabled()

    confirmar_o_que_falta(p)
    expect(p.get_by_text(f"{len(obrigatorios)} de {len(obrigatorios)} obrigatórios")).to_be_visible()
    concluir(p).click()
    expect(p.get_by_text("Revisão registrada.")).to_be_visible()
    salvo = consultar(t)
    assert salvo["status"] == "concluido"
    assert all(c["revisado_por_humano"] for c in salvo["campos"] if c["id"] in
               {o["id"] for o in obrigatorios})

    p.get_by_role("link", name="Todos os contratos").click()
    expect(p.get_by_role("listitem")).to_contain_text("Revisado")


def test_correcoes_chegam_ao_banco_no_formato_certo(em_revisao):
    t = em_revisao()
    p = t.pagina

    multa = item(p, "Multa")
    clicar(multa, "Corrigir")
    multa.get_by_role("textbox").fill("50.00")  # cinquenta reais ou engano? a tela pergunta
    clicar(multa, "Usar este valor")
    expect(multa.get_by_role("alert")).to_contain_text("Não entendi o valor")
    multa.get_by_role("textbox").fill("R$ 80.000,50")
    clicar(multa, "Usar este valor")
    expect(multa).to_contain_text("Antes: R$ 50.000,00")

    fim = item(p, "Fim da vigência")
    clicar(fim, "Corrigir")
    fim.get_by_label("Valor correto").fill("2029-11-30")
    clicar(fim, "Usar este valor")
    expect(fim).to_contain_text("30/11/2029")

    renovacao = item(p, "Renovação automática")
    clicar(renovacao, "Corrigir")
    renovacao.get_by_role("combobox").select_option("Não")
    clicar(renovacao, "Usar este valor")

    inicio = item(p, "Início da vigência")
    clicar(inicio, "Corrigir")
    inicio.get_by_label("Não consta no contrato").check()
    clicar(inicio, "Usar este valor")

    p.get_by_text("Cláusulas (9)").click()
    foro = item(p, "Cláusula: Foro ou lei aplicável")
    clicar(foro, "Corrigir")
    foro.get_by_role("combobox").select_option("Ausente")
    clicar(foro, "Usar este valor")

    p.get_by_text("Partes (2)").click()
    parte = item(p, "BETA SERVIÇOS S.A. (receptora)")
    clicar(parte, "Corrigir")
    parte.get_by_label("CNPJ ou CPF completo").fill("99.777")
    clicar(parte, "Usar estes dados")
    expect(parte.get_by_role("alert")).to_contain_text("CNPJ ou CPF completo")
    parte.get_by_label("CNPJ ou CPF completo").fill("")
    parte.get_by_label("Papel no contrato").fill(" ")
    clicar(parte, "Usar estes dados")
    expect(parte.get_by_role("alert")).to_contain_text("Preencha o papel")
    parte.get_by_label("Papel no contrato").fill("reveladora e receptora")
    parte.get_by_label("Nome").fill("BETA SERVICOS SA")
    clicar(parte, "Usar estes dados")
    expect(parte).to_contain_text("Nome: BETA SERVICOS SA")
    expect(parte).to_contain_text("99.777.555/0001-01")  # o documento não mudou

    confirmar_o_que_falta(p)
    expect(p.get_by_text(", mais 2")).to_be_visible()
    concluir(p).click()
    expect(p.get_by_text("Revisão registrada. O risco foi de")).to_be_visible()

    salvo = consultar(t)
    assert campo(salvo, "valor_multa")["valor"] == "80000.50"
    assert campo(salvo, "valor_multa")["valor_extraido"] == "50000.00"
    assert campo(salvo, "vigencia_fim")["valor"] == "2029-11-30"
    assert campo(salvo, "renovacao_automatica")["valor"] == "false"
    assert campo(salvo, "vigencia_inicio")["valor"] is None
    assert campo(salvo, "vigencia_meses")["valor"] == "24"
    [foro_salvo] = [c for c in salvo["clausulas"] if c["clausula_tipo"] == "foro"]
    assert foro_salvo["presente"] == "ausente"
    beta = salvo["partes"][1]
    assert (beta["nome"], beta["papel"], beta["documento"]) == (
        "BETA SERVICOS SA", "reveladora e receptora", "99777555000101")
    p.get_by_text("Prazos e valores (8)").click()
    expect(item(p, "Multa")).to_contain_text("O modelo disse: R$ 50.000,00")


def test_prazo_indeterminado_nao_aparece_como_nao_consta(em_revisao):
    dados = extracoes.nda_completo()
    sigilo = next(c for c in dados["campos"] if c["campo"] == "prazo_sigilo_meses")
    sigilo |= {"valor": "indeterminado", "trecho_fonte": "por tempo indeterminado"}
    t = em_revisao(dados)
    p = t.pagina
    expect(item(p, "Sigilo depois do término").locator(".valor")).to_have_text(
        "Por tempo indeterminado")

    duracao = item(p, "Duração")
    clicar(duracao, "Corrigir")
    nada = duracao.get_by_label("Não consta no contrato")
    sem_fim = duracao.get_by_label("Por tempo indeterminado")
    nada.check()
    sem_fim.check()  # as duas respostas se excluem
    expect(nada).not_to_be_checked()
    expect(duracao.get_by_role("textbox")).to_be_disabled()
    sem_fim.uncheck()
    expect(duracao.get_by_role("textbox")).to_be_enabled()
    sem_fim.check()
    clicar(duracao, "Usar este valor")
    expect(duracao.locator(".valor")).to_have_text("Por tempo indeterminado")

    aviso = item(p, "Aviso para encerrar")
    p.get_by_text("Prazos e valores (").click()
    clicar(aviso, "Corrigir")
    expect(aviso.get_by_label("Por tempo indeterminado")).to_have_count(0)
    clicar(aviso, "Cancelar")

    confirmar_o_que_falta(p)
    concluir(p).click()
    expect(p.get_by_text("Revisão registrada.")).to_be_visible()
    assert campo(consultar(t), "vigencia_meses")["valor"] == "indeterminado"


def test_sancoes_aparecem_no_resumo_e_na_parte(em_revisao):
    com_sancao = sancao(orgao="<b>Prefeitura</b>")
    p = em_revisao(sancoes=FakeSancoes({"99777555000101": [com_sancao]})).pagina
    expect(p.get_by_text("BETA SERVIÇOS S.A. tem sanção em vigor no CEIS ou no CNEP.")).to_be_visible()
    p.get_by_text("Partes (2)").click()
    beta = item(p, "BETA SERVIÇOS S.A. (receptora)")
    expect(beta).to_contain_text("CEIS: Impedimento <b>Prefeitura</b>. Em vigor. Início: 10/01/2026")
    expect(beta).to_contain_text("não de contratos entre empresas")
    link = beta.get_by_role("link", name="Ver publicação")
    expect(link).to_have_attribute("href", "https://exemplo.invalid/do")
    expect(link).to_have_attribute("rel", "noopener noreferrer")
    acme = item(p, "ACME TECNOLOGIA LTDA (reveladora)")
    expect(acme).to_contain_text("Nenhuma sanção encontrada")
    expect(acme).to_contain_text("não é uma certidão negativa")


def test_consulta_de_sancoes_incompleta_nao_parece_limpa(em_revisao):
    p = em_revisao(sancoes=FakeSancoes(falha="CEIS: tempo esgotado")).pagina
    p.get_by_text("Partes (2)").click()
    acme = item(p, "ACME TECNOLOGIA LTDA (reveladora)")
    expect(acme).to_contain_text("Consulta de sanções incompleta. CEIS: tempo esgotado.")
    expect(acme).not_to_contain_text("Nenhuma sanção")


def test_consultar_de_novo_mostra_o_resultado_e_guarda_as_decisoes(em_revisao):
    sancoes = FakeSancoes(falha="CEIS: tempo esgotado")
    p = em_revisao(sancoes=sancoes).pagina
    multa = item(p, "Multa")
    clicar(multa, "Confirmar")
    clicar(p, "Consultar cadastro e sanções de novo")
    expect(p.get_by_text("Sem resposta completa de: sanções.")).to_be_visible()
    sancoes._falha, sancoes._registros = None, {"99777555000101": [sancao()]}
    clicar(p, "Consultar cadastro e sanções de novo")
    expect(p.get_by_text("Consulta refeita. O risco foi de")).to_be_visible()
    expect(p.get_by_text("BETA SERVIÇOS S.A. tem sanção em vigor")).to_be_visible()
    expect(multa.get_by_text("Confirmado", exact=True)).to_be_visible()


@pytest.mark.parametrize("ocr, aviso", [
    (FakeOcr("texto lido " * 30), "Páginas digitalizadas, lidas por OCR: 2."),
    (FakeOcr("borrão"), "Páginas digitalizadas, sem leitura: 2."),
    (None, "Páginas digitalizadas, sem leitura: 2."),
])
def test_contrato_digitalizado_avisa_se_foi_lido_por_ocr(abrir, ocr, aviso):
    t = abrir()
    pdf = ndas.escanear(ndas.nda_completo(), paginas={2})
    deps = replace(t.deps, ocr=ocr)
    cid = receber(pdf, "NDA", deps)
    processar(cid, deps)
    t.pagina.goto(f"{t.url}/#/contratos/{cid}")
    expect(t.pagina.get_by_text("Páginas digitalizadas")).to_have_count(1)
    expect(t.pagina.get_by_text(aviso)).to_be_visible()


def test_desfazer_bloqueia_a_conclusao_de_novo(em_revisao):
    p = em_revisao().pagina
    confirmar_o_que_falta(p)
    expect(concluir(p)).to_be_enabled()
    clicar(item(p, "Multa"), "Desfazer")
    expect(concluir(p)).to_be_disabled()
    expect(item(p, "Multa").get_by_role("button", name="Confirmar")).to_be_focused()


def test_texto_hostil_do_contrato_aparece_como_texto(em_revisao):
    ataque = "<img src=x onerror=alert(1)><script>alert(2)</script>"
    dados = extracoes.nda_completo()
    dados["partes"][0]["nome_razao_social"] = ataque
    for c in dados["campos"]:
        c["trecho_fonte"] = ataque
    dados["clausulas"][0] |= {"trecho_fonte": ataque, "risco_detectado": ataque}
    t = em_revisao(dados)
    dialogos: list[str] = []
    t.pagina.on("dialog", lambda d: (dialogos.append(d.message), d.dismiss()))
    expect(item(t.pagina, "Multa").locator("blockquote")).to_have_text(ataque)
    expect(t.pagina.get_by_role("heading", level=1)).to_contain_text(ataque)
    assert t.pagina.locator("#tela img, #tela script").count() == 0
    t.pagina.get_by_role("link", name="Todos os contratos").click()
    expect(t.pagina.get_by_role("listitem")).to_contain_text(ataque)
    assert t.pagina.locator("#tela img, #tela script").count() == 0 and dialogos == []


def test_ver_pagina_abre_o_pdf_na_pagina_citada(em_revisao):
    dados = extracoes.nda_completo()
    next(c for c in dados["campos"] if c["campo"] == "valor_multa")["pagina"] = 2
    t = em_revisao(dados)
    quadro = t.pagina.get_by_title("PDF original do contrato")
    antes = quadro.get_attribute("src")
    assert "#page=1&" in antes
    with t.pagina.expect_response(lambda r: "/arquivo?v=2" in r.url) as resposta:
        clicar(item(t.pagina, "Multa"), "Ver página 2")
    assert resposta.value.ok and resposta.value.headers["content-type"] == "application/pdf"
    depois = quadro.get_attribute("src")
    # O endereço também muda: trocar só o #page não move o leitor de PDF.
    assert "#page=2&" in depois and depois.split("#")[0] != antes.split("#")[0]


def test_sair_com_decisao_nao_enviada_pede_confirmacao(em_revisao):
    t = em_revisao()
    p = t.pagina
    clicar(item(p, "Multa"), "Confirmar")
    perguntas: list[str] = []

    def responder(sair: bool):
        def _responder(d: Dialog) -> None:
            perguntas.append(d.type)
            d.accept() if sair else d.dismiss()
        return _responder

    p.once("dialog", responder(sair=False))
    p.get_by_role("link", name="Todos os contratos").click()
    expect(p.get_by_text("1 de ")).to_be_visible()
    expect(item(p, "Multa")).to_contain_text("Confirmado")
    expect(p).to_have_url(f"{t.url}/#/contratos/{t.id}")  # a tela desfaz a saída depois do clique

    p.once("dialog", responder(sair=False))
    with p.expect_event("dialog"):
        p.close(run_before_unload=True)
    expect(item(p, "Multa")).to_contain_text("Confirmado")

    p.once("dialog", responder(sair=True))
    p.get_by_role("link", name="Todos os contratos").click()
    expect(p.get_by_role("heading", name="1 contrato espera revisão")).to_be_visible()
    assert perguntas == ["confirm", "beforeunload", "confirm"]


def test_falha_ao_enviar_a_revisao_nao_perde_as_decisoes(em_revisao):
    t = em_revisao()
    p = t.pagina
    confirmar_o_que_falta(p)
    pedidos: list[Request] = []

    def falhar_uma_vez(rota: Route, pedido: Request) -> None:
        pedidos.append(pedido)
        rota.abort() if len(pedidos) == 1 else rota.continue_()

    p.route("**/revisao", falhar_uma_vez)
    concluir(p).click()
    expect(p.get_by_role("status")).to_contain_text("Sem resposta do servidor")
    assert consultar(t)["status"] == "aguardando_revisao"
    expect(item(p, "Multa")).to_contain_text("Confirmado")
    concluir(p).click()
    expect(p.get_by_text("Revisão registrada.")).to_be_visible()
    assert len(pedidos) == 2 and pedidos[0].post_data == pedidos[1].post_data


def test_pdf_repetido_abre_a_analise_que_ja_existe(em_revisao):
    t = em_revisao()
    p = t.pagina
    p.get_by_role("link", name="Todos os contratos").click()
    p.get_by_label("Enviar um NDA em PDF").set_input_files(
        {"name": "copia.pdf", "mimeType": "application/pdf", "buffer": ndas.nda_completo()})
    clicar(p, "Analisar")
    expect(p.get_by_role("status")).to_contain_text("Este arquivo já tinha sido enviado")
    expect(p.get_by_role("heading", name="ACME TECNOLOGIA LTDA e BETA SERVIÇOS S.A.")).to_be_visible()
    assert p.url.endswith(f"#/contratos/{t.id}") and t.deps.extrator.chamadas == 1


def test_arquivo_recusado_explica_o_motivo_e_deixa_tentar_de_novo(abrir):
    t = abrir()
    t.pagina.goto(t.url)
    t.pagina.get_by_label("Enviar um NDA em PDF").set_input_files(
        {"name": "nda.pdf", "mimeType": "application/pdf", "buffer": b"isto nao e um pdf"})
    clicar(t.pagina, "Analisar")
    expect(t.pagina.get_by_role("status")).to_contain_text("o arquivo não é um PDF")
    expect(t.pagina.get_by_role("button", name="Analisar")).to_be_enabled()


def test_contrato_com_erro_ou_expurgado_mostra_o_que_houve(abrir):
    t = abrir()
    com_erro = receber(ndas.pdf_escaneado_sem_texto(), "NDA", t.deps)
    processar(com_erro, t.deps)
    apagado = receber(ndas.nda_completo(), "NDA", t.deps)
    processar(apagado, t.deps)
    expurgar(apagado, t.deps)
    for contrato_id, titulo in ((com_erro, "A análise não terminou"),
                                (apagado, "Contrato expurgado")):
        t.pagina.goto(f"{t.url}/#/contratos/{contrato_id}")
        expect(t.pagina.get_by_role("heading", name=titulo)).to_be_visible()
        expect(t.pagina.get_by_role("link", name="Voltar à lista")).to_be_visible()
