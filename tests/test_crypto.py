import base64

import pytest

from capivara.crypto.envelope import (
    FalhaDeDecifracao, cifrar, cifrar_texto, decifrar, decifrar_texto, desembrulhar,
    embrulhar, gerar_dek,
)
from capivara.crypto.keys import EnvKeyProvider, KekAusente
from capivara.crypto.pii import (
    PepperAusente, carregar_pepper, hash_cpf, mascarar_cpf, mascarar_cpf_em_texto, parte_ref,
)
from capivara.settings import Settings

CPF = "123.456.789-00"


def b64(dados: bytes) -> str:
    return base64.b64encode(dados).decode()


def provedor(byte: bytes = b"a") -> EnvKeyProvider:
    return EnvKeyProvider(Settings(_env_file=None, capivara_kek=b64(byte * 32)))


# --- envelope ---


@pytest.mark.parametrize("dados", [b"contrato", b"", b"%PDF-" + bytes(1_000_000)])
def test_round_trip_de_bytes(dados):
    dek = gerar_dek()
    assert decifrar(cifrar(dados, dek), dek) == dados


def test_round_trip_de_texto_com_acento():
    dek = gerar_dek()
    assert decifrar_texto(cifrar_texto("vigência: §3º", dek), dek) == "vigência: §3º"


def test_deks_sao_unicas_e_de_256_bits():
    assert len(gerar_dek()) == 32 and gerar_dek() != gerar_dek()


def test_cifra_nao_e_deterministica():  # nonce por operação
    dek = gerar_dek()
    assert cifrar(b"x", dek) != cifrar(b"x", dek)


def test_texto_claro_nao_aparece_no_cifrado():
    assert b"CONFIDENCIAL" not in cifrar(b"INFORMACAO CONFIDENCIAL", gerar_dek())


def test_dek_embrulhada_volta_igual():
    kp, dek = provedor(), gerar_dek()
    embrulhada = embrulhar(dek, kp)
    assert dek not in embrulhada
    assert desembrulhar(embrulhada, kp) == dek


def test_kek_trocada_falha_explicitamente():
    embrulhada = embrulhar(gerar_dek(), provedor(b"a"))
    with pytest.raises(FalhaDeDecifracao):
        desembrulhar(embrulhada, provedor(b"b"))


def test_dek_de_outro_contrato_nao_decifra():
    with pytest.raises(FalhaDeDecifracao):
        decifrar(cifrar(b"x", gerar_dek()), gerar_dek())


@pytest.mark.parametrize("posicao", [0, 12, -1], ids=["nonce", "conteudo", "tag"])
def test_blob_adulterado_falha(posicao):
    dek = gerar_dek()
    blob = bytearray(cifrar(b"multa de 50000", dek))
    blob[posicao] ^= 1
    with pytest.raises(FalhaDeDecifracao):
        decifrar(bytes(blob), dek)


@pytest.mark.parametrize("blob", [None, b"", b"curto", bytes(27)])
def test_blob_ausente_ou_truncado_falha(blob):  # None: DEK destruída no expurgo
    with pytest.raises(FalhaDeDecifracao):
        decifrar(blob, gerar_dek())
    with pytest.raises(FalhaDeDecifracao):
        desembrulhar(blob, provedor())


def test_decifrar_texto_que_nao_e_utf8_falha_sem_erro_cru():
    dek = gerar_dek()
    with pytest.raises(FalhaDeDecifracao):
        decifrar_texto(cifrar(b"\xff\xfe", dek), dek)


@pytest.mark.parametrize("tamanho", [0, 16, 31])
def test_dek_de_tamanho_errado_e_recusada(tamanho):
    # AES aceitaria 16 bytes em silêncio, com metade da força esperada.
    with pytest.raises(ValueError):
        cifrar(b"x", bytes(tamanho))
    with pytest.raises(FalhaDeDecifracao):
        decifrar(bytes(40), bytes(tamanho))


# --- KEK e pepper ---


@pytest.mark.parametrize("valor", [None, "", "   ", "isto nao e base64!", b64(b"a" * 16)])
def test_kek_ausente_vazia_ou_invalida_falha_na_construcao(valor):
    with pytest.raises(KekAusente) as erro:
        EnvKeyProvider(Settings(_env_file=None, capivara_kek=valor))
    if valor and valor.strip():
        assert valor not in str(erro.value)


def test_pepper_ausente_falha_e_presente_e_decodificado():
    with pytest.raises(PepperAusente):
        carregar_pepper(Settings(_env_file=None, cpf_pepper=None))
    assert carregar_pepper(Settings(_env_file=None, cpf_pepper=b64(b"p" * 32))) == b"p" * 32


# --- CPF ---


@pytest.mark.parametrize("cpf", [CPF, "12345678900"])
def test_mascara_de_cpf_preserva_so_o_fim(cpf):
    assert mascarar_cpf(cpf) == "***.***.789-00"


@pytest.mark.parametrize("cpf", ["", "123", "123.456.789-000"])
def test_cpf_malformado_e_recusado_sem_ecoar_o_valor(cpf):
    for funcao in (mascarar_cpf, lambda c: hash_cpf(c, b"p1")):
        with pytest.raises(ValueError) as erro:
            funcao(cpf)
        assert not cpf or cpf not in str(erro.value)


def test_hash_de_cpf_e_estavel_e_depende_do_pepper():
    assert hash_cpf("12345678900", b"p1") == hash_cpf(CPF, b"p1")
    assert hash_cpf("12345678900", b"p1") != hash_cpf("12345678900", b"p2")


def test_pepper_vazio_e_recusado():
    # HMAC com chave vazia funciona, e é reversível por força bruta.
    with pytest.raises(PepperAusente):
        hash_cpf(CPF, b"")
    with pytest.raises(PepperAusente):
        parte_ref(CPF, b"")


def test_parte_ref_ignora_pontuacao_e_caixa():
    assert parte_ref("12.ABC.345/01DE-35", b"p") == parte_ref("12abc34501de35", b"p")


def test_parte_ref_nao_e_o_hash_do_cpf():
    # Iguais, qualquer agregação por parte_ref revelaria o cpf_hash.
    assert parte_ref(CPF, b"p") != hash_cpf(CPF, b"p")


def test_parte_ref_sem_documento_e_recusada():
    # Senão todas as partes sem documento virariam a mesma parte.
    with pytest.raises(ValueError):
        parte_ref(" - ", b"p")


@pytest.mark.parametrize("escrito", [
    "123.456.789-00", "12345678900", "123 456 789 00", "123.456.789 - 00",
    "123.456.\n789-00", "123.456.789–00", "123.456.789/00",
])
def test_mascara_cpf_dentro_de_texto_livre(escrito):
    saida = mascarar_cpf_em_texto(f"O CONTRATANTE, CPF {escrito}, declara")
    assert saida == "O CONTRATANTE, CPF ***.***.789-00, declara"


def test_mascara_todos_os_cpfs_e_e_idempotente():
    uma = mascarar_cpf_em_texto(f"{CPF} e 987.654.321-00")
    assert uma == "***.***.789-00 e ***.***.321-00"
    assert mascarar_cpf_em_texto(uma) == uma


@pytest.mark.parametrize("texto", [
    "CNPJ 12.345.678/0001-95", "CNPJ 12345678000195", "multa de R$ 100.200.300,40",
    "CEP 01310-100", "em 30/06/2027",
])
def test_nao_mascara_o_que_nao_e_cpf(texto):
    assert mascarar_cpf_em_texto(texto) == texto
