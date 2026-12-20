"""Confere, com a chave de verdade, o que os testes simulados supõem sobre o Portal (D40).

    uv run python -m tests.verificar_sancoes

Gratuito, cerca de 20 consultas. Pega uma empresa que está na lista sem filtro e confirma que a
busca pelo CNPJ dela a encontra. Se o filtro fosse ignorado ou o formato do CNPJ estivesse
errado, toda consulta voltaria vazia, e "nada encontrado" seria mentira. Não imprime nomes.
"""

import re
import sys

import httpx

from capivara.adapters.transparencia import URL_BASE, PortalTransparencia
from capivara.settings import Settings


def main() -> int:
    chave = Settings().portal_transparencia_api_key
    if chave is None:
        print("Falta PORTAL_TRANSPARENCIA_API_KEY no .env.")
        return 2
    http = httpx.Client(timeout=15, headers={"chave-api-dados": chave.get_secret_value()})
    portal = PortalTransparencia(chave)
    problemas = []
    for cadastro in ("ceis", "cnep"):
        alvo = None
        for pagina in range(1, 4):
            resposta = http.get(f"{URL_BASE}/{cadastro}", params={"pagina": pagina})
            if resposta.status_code != 200:
                problemas.append(f"{cadastro}: lista sem filtro respondeu {resposta.status_code}")
                break
            for r in resposta.json():
                codigo = re.sub(r"\W", "", (r.get("sancionado") or {}).get("codigoFormatado") or "")
                if len(codigo) == 14:
                    alvo = (codigo, r)
                    break
            if alvo:
                break
        if not alvo:
            problemas.append(f"{cadastro}: nenhuma empresa nas três primeiras páginas")
            continue
        cnpj, original = alvo
        print(f"{cadastro}: datas como o portal manda: início {original.get('dataInicioSancao')!r}, "
              f"fim {original.get('dataFimSancao')!r}")
        consulta = portal.consultar(cnpj)
        meus = [r for r in consulta.registros if r.cadastro == cadastro]
        filiais = sorted({r.cnpj[8:12] for r in meus})
        print(f"{cadastro}: empresa {cnpj[:4]}…, {len(meus)} registro(s), estabelecimentos {filiais}, "
              f"falha: {consulta.falha}")
        if consulta.falha:
            problemas.append(f"{cadastro}: {consulta.falha}")
        elif not meus:
            problemas.append(f"{cadastro}: a busca pelo CNPJ não achou a empresa da lista")
    for p in problemas:
        print("PROBLEMA:", p)
    print("Tudo certo." if not problemas else "Não use a chave até resolver os problemas.")
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(main())
