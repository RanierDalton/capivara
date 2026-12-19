"""Aplicação web. Rode com `uvicorn capivara.main:app` e um único processo.

Não há login na Fase 0: mantenha em 127.0.0.1, sem expor à rede.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.formparsers import MultiPartParser
from starlette.middleware.trustedhost import TrustedHostMiddleware

from capivara.api.rotas import rotas
from capivara.servicos.pipeline import Deps, encerrar_interrompidos, montar_deps
from capivara.settings import get_settings

TELA = Path(__file__).parent / "tela"
# Nada vem de fora nem roda embutido na página: um contrato hostil não vira código.
POLITICA_DA_TELA = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "frame-src 'self'; img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
FOLGA_DO_FORMULARIO = 64 * 1024  # cabeçalhos e campos do multipart, além do PDF


def criar_app(deps: Deps | None = None) -> FastAPI:
    @asynccontextmanager
    async def ciclo(app: FastAPI) -> AsyncIterator[None]:
        if deps is None:
            logging.basicConfig(level=logging.INFO)
        app.state.deps = deps or montar_deps(get_settings())
        # O Starlette grava em arquivo temporário o upload acima de 1 MB, e o PDF ficaria em
        # claro no disco. Com o teto abaixo, todo upload aceito cabe na memória.
        MultiPartParser.spool_max_size = app.state.deps.limites.bytes + FOLGA_DO_FORMULARIO
        encerrar_interrompidos(app.state.deps)
        yield

    app = FastAPI(title="Capivara", version="0.1.0", lifespan=ciclo)
    app.include_router(rotas)
    app.mount("/tela", StaticFiles(directory=TELA))

    @app.get("/", include_in_schema=False)
    def tela() -> FileResponse:
        return FileResponse(TELA / "index.html")

    @app.middleware("http")
    async def proteger(request: Request, seguir):
        # Antes de ler o corpo: depois, a memória já teria sido gasta.
        if request.method == "POST":
            tamanho = request.headers.get("content-length", "")
            if not tamanho.isdecimal():
                return JSONResponse({"detail": "informe Content-Length"}, 411)
            if int(tamanho) > app.state.deps.limites.bytes + FOLGA_DO_FORMULARIO:
                return JSONResponse({"detail": "o arquivo passa do tamanho máximo"}, 413)
        resposta = await seguir(request)
        resposta.headers["X-Content-Type-Options"] = "nosniff"
        caminho = request.url.path
        if caminho == "/" or caminho.startswith("/tela/"):
            resposta.headers["Content-Security-Policy"] = POLITICA_DA_TELA
            resposta.headers["Cache-Control"] = "no-cache"
        elif caminho.startswith("/contratos"):
            # O navegador guardaria em disco, em claro, o que o banco guarda cifrado.
            resposta.headers["Cache-Control"] = "no-store"
        return resposta

    # Impede que um site aberto no navegador alcance a API trocando o DNS do próprio domínio.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    return app


app = criar_app()
