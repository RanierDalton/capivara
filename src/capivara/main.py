"""Aplicação web. Rode com `uvicorn capivara.main:app` e um único processo.

Não há login na Fase 0: mantenha em 127.0.0.1, sem expor à rede.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.formparsers import MultiPartParser
from starlette.middleware.trustedhost import TrustedHostMiddleware

from capivara.api.rotas import rotas
from capivara.servicos.pipeline import Deps, encerrar_interrompidos, montar_deps
from capivara.settings import get_settings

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

    @app.middleware("http")
    async def limitar_corpo(request: Request, seguir):
        # Antes de ler o corpo: depois, a memória já teria sido gasta.
        if request.method == "POST":
            tamanho = request.headers.get("content-length", "")
            if not tamanho.isdecimal():
                return JSONResponse({"detail": "informe Content-Length"}, 411)
            if int(tamanho) > app.state.deps.limites.bytes + FOLGA_DO_FORMULARIO:
                return JSONResponse({"detail": "o arquivo passa do tamanho máximo"}, 413)
        return await seguir(request)

    # Impede que um site aberto no navegador alcance a API trocando o DNS do próprio domínio.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    return app


app = criar_app()
