"""Managed Uvicorn entry point with a callback for graceful local shutdown."""

from __future__ import annotations

import asyncio
import logging

import uvicorn

from bridge.main import app
from bridge.runtime import register_shutdown_callback

logger = logging.getLogger("bridge.runner")


async def serve() -> None:
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=8765,
        log_level="info",
        access_log=False,
    )
    server = uvicorn.Server(config)
    register_shutdown_callback(lambda: setattr(server, "should_exit", True))
    logger.info("Managed Uvicorn runner initialized")
    try:
        await server.serve()
    finally:
        register_shutdown_callback(None)
        logger.info("Managed Uvicorn runner exited")


def main() -> None:
    asyncio.run(serve())


if __name__ == "__main__":
    main()
