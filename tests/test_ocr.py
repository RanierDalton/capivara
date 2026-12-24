"""OCR das páginas digitalizadas (D44). Os testes com o Tesseract são pulados se ele faltar."""

import os
import subprocess
import sys
from dataclasses import replace

import pytest

from capivara.adapters.ocr import FalhaDeOcr, Tesseract, localizar_tesseract
from capivara.servicos.ancoragem import verificar_ancoragem
from capivara.servicos.texto import SemCamadaDeTexto, extrair_texto, ler_texto
from capivara.settings import Settings
from tests.fakes import FakeOcr
from tests.fixtures import extracoes
from tests.fixtures import gerar_ndas as ndas
from tests.test_api import cliente_de
from tests.test_pipeline import analisar, contrato

ocr_real = localizar_tesseract(Settings().tesseract_cmd)
# No CI o Tesseract é instalado: se faltar lá, o teste deve falhar, e não ser pulado.
com_tesseract = pytest.mark.skipif(
    ocr_real is None and not os.environ.get("CI"), reason="Tesseract não instalado")


def citacoes(o) -> list[str]:
    if isinstance(o, dict):
        return [o["trecho_fonte"]] if o.get("trecho_fonte") else citacoes(list(o.values()))
    return [c for x in o for c in citacoes(x)] if isinstance(o, list) else []


def test_pdf_com_texto_nao_passa_pelo_ocr():
    ocr = FakeOcr("lixo")
    assert ler_texto(ndas.nda_completo(), ocr) == (extrair_texto(ndas.nda_completo()), [], [])
    assert ocr.pedidas == []


def test_so_a_pagina_digitalizada_passa_pelo_ocr():
    ocr = FakeOcr("texto lido " * 30)
    pdf = ndas.escanear(ndas.nda_completo(), paginas={2}, carimbo="Assinado eletronicamente")
    texto, paginas, nao_lidas = ler_texto(pdf, ocr)
    assert ocr.pedidas == [1] and paginas == [2] and nao_lidas == []
    # O carimbo da assinatura é texto de verdade e não pode esconder que a página é uma foto.
    assert "ACME TECNOLOGIA" in texto and texto.endswith("texto lido ") and "Assinado" in texto


def test_sem_ocr_a_pagina_digitalizada_e_apontada():
    texto, paginas, nao_lidas = ler_texto(ndas.escanear(ndas.nda_completo(), paginas={2}), None)
    assert "ACME TECNOLOGIA" in texto and paginas == [] and nao_lidas == [2]
    assert ler_texto(ndas.nda_completo(), None)[2] == []


def test_pagina_que_o_ocr_quase_nao_leu_nao_conta_como_lida():
    class LeSoAPrimeira(FakeOcr):
        def ler(self, pdf, paginas):
            return ["São Paulo, 1º de dezembro de 2026.", "borrão"]

    pdf = ndas.escanear(ndas.nda_completo(), carimbo="Assinado eletronicamente. " * 5)
    texto, lidas, nao_lidas = ler_texto(pdf, LeSoAPrimeira(""))
    assert (lidas, nao_lidas) == ([1], [2])  # página curta, mas legível, não dá alarme falso
    assert "borrão" in texto  # o pouco que saiu ainda serve para conferir


@pytest.mark.parametrize("ocr, motivo", [
    (None, "não está instalado"), (FakeOcr("quase nada"), "não conseguiu ler"),
])
def test_sem_texto_suficiente_o_motivo_diz_o_que_faltou(ocr, motivo):
    with pytest.raises(SemCamadaDeTexto, match=motivo):
        ler_texto(ndas.pdf_escaneado_sem_texto(), ocr)


def test_falhas_do_tesseract_tem_motivo_e_nao_trazem_conteudo(monkeypatch):
    pdf = ndas.pdf_escaneado_sem_texto()
    with pytest.raises(FalhaDeOcr, match="idioma português"):
        Tesseract("programa-que-nao-existe").ler(pdf, [0])
    with pytest.raises(FalhaDeOcr, match="idioma português"):
        Tesseract(sys.executable).ler(pdf, [0])  # sai com erro, como sem o idioma

    def demora(*_, **opcoes):
        raise subprocess.TimeoutExpired("tesseract", opcoes["timeout"])

    monkeypatch.setattr(subprocess, "run", demora)
    with pytest.raises(FalhaDeOcr, match="demorou"):
        Tesseract("x").ler(pdf, [0])


def test_caminho_errado_falha_na_subida(monkeypatch):
    with pytest.raises(FileNotFoundError, match="TESSERACT_CMD"):
        localizar_tesseract("programa-que-nao-existe")
    monkeypatch.setattr("shutil.which", lambda _: None)
    assert localizar_tesseract(None) is None


@com_tesseract
@pytest.mark.parametrize("angulo", [0, 1.5, -3])
def test_citacoes_sobrevivem_a_digitalizacao(angulo):
    texto, paginas, _ = ler_texto(ndas.escanear(ndas.nda_completo(), angulo=angulo), ocr_real)
    assert paginas == [1, 2]
    todas = citacoes(extracoes.nda_completo())
    achadas = [c for c in todas if verificar_ancoragem(c, texto) == "ancorado"]
    assert len(todas) >= 15 and len(achadas) >= 0.9 * len(todas), set(todas) - set(achadas)


@pytest.mark.integracao
def test_contrato_digitalizado_e_analisado_e_avisa(deps):
    pdf = ndas.escanear(ndas.nda_completo())
    lido = replace(deps, ocr=FakeOcr(extrair_texto(ndas.nda_completo())))
    cid = analisar(lido, pdf)
    assert contrato(deps, cid).status == "aguardando_revisao"
    digital = analisar(deps)
    with cliente_de(deps) as c:
        assert c.get(f"/contratos/{cid}").json()["paginas_ocr"] == [1, 2]
        assert c.get(f"/contratos/{digital}").json()["paginas_ocr"] == []


@pytest.mark.integracao
def test_falha_do_ocr_termina_em_erro_sem_gastar_token(deps):
    cid = analisar(replace(deps, ocr=Tesseract("programa-que-nao-existe")), ndas.pdf_escaneado_sem_texto())
    c = contrato(deps, cid)
    assert c.status == "erro" and "idioma português" in c.erro_motivo
    assert deps.extrator.chamadas == 0
