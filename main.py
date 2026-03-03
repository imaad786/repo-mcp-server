"""
Main entry point for FastMCP HTTP server.

Starts the FastMCP server over HTTP (not stdio).

All initialization is either synchronous or lazy:
- DbContext.initialize() stores config (sync) and creates Qdrant client (sync)
- Neo4j async driver is created lazily on first request (on the correct event loop)
- Neo4j indexes are ensured on first session use (idempotent)
- Embedder model loading is synchronous
"""

import logging
import asyncio

from src import settings
from src.app import mcp
from src.db import DbContext
from src.services import Embedder, DatabaseOperations
from src.tools import initialize_tools


logger = logging.getLogger(__name__)


if __name__ == "__main__":
    logger.info("=" * 80)
    logger.info("Starting FastMCP HTTP Server")
    logger.info("=" * 80)
    logger.info(f"Host: {settings.host}")
    logger.info(f"Port: {settings.port}")
    logger.info(f"Neo4j: {settings.neo4j_uri}")
    logger.info(f"Qdrant: {settings.qdrant_uri}")
    logger.info(f"Embedding Model: {settings.embedding_model}")
    logger.info("=" * 80)

    # Initialize database config and synchronous clients.
    # Neo4j async driver is created lazily on first request to avoid
    # event loop mismatch (asyncio.run() vs mcp.run() use different loops).
    DbContext.initialize(
        neo4j_uri=settings.neo4j_uri,
        neo4j_user=settings.neo4j_user,
        neo4j_password=settings.neo4j_password,
        qdrant_uri=settings.qdrant_uri,
    )
    logger.info("Database config initialized (Neo4j driver will be created lazily)")

    # Initialize embedder (synchronous — loads model into memory)
    embedder = Embedder(
        model_name=settings.embedding_model,
        device=settings.embedding_device,
    )
    logger.info(f"Embedder initialized: {settings.embedding_model}")

    # Initialize database operations and tools
    db_operations = DatabaseOperations()
    initialize_tools(db_operations, embedder)
    logger.info("Tools initialized successfully")

    # Run FastMCP server over HTTP.
    # mcp.run() creates its own event loop via uvicorn. The Neo4j async driver
    # will be created on first request, bound to this loop — no mismatch.
    try:
        mcp.run(
            transport="http",
            host=settings.host,
            port=settings.port,
        )
    except KeyboardInterrupt:
        logger.info("Received shutdown signal")
    finally:
        # Best-effort cleanup. The event loop from mcp.run() is already gone,
        # so we create a new one. The Neo4j BrokenPipe on GOODBYE is expected
        # and handled gracefully in DbContext.dispose().
        try:
            asyncio.run(DbContext.dispose())
        except Exception as e:
            logger.debug(f"Shutdown cleanup error (non-fatal): {e}")
