"""
Main entry point for FastMCP HTTP server.

Starts the FastMCP server over HTTP (not stdio).
"""

import logging
import asyncio

from src import settings
from src.app import mcp
from src.db import DbContext
from src.services import Embedder, DatabaseOperations
from src.tools import initialize_tools


logger = logging.getLogger(__name__)


async def startup():
    """Initialize server dependencies on startup."""
    logger.info("Initializing FastMCP server dependencies...")
    
    # Initialize database connections
    DbContext.initialize(
        neo4j_uri=settings.neo4j_uri,
        neo4j_user=settings.neo4j_user,
        neo4j_password=settings.neo4j_password,
        qdrant_uri=settings.qdrant_uri,
    )
    logger.info("Database connections initialized")
    
    # Initialize embedder (singleton)
    embedder = Embedder(
        model_name=settings.embedding_model,
        device=settings.embedding_device,
    )
    logger.info(f"Embedder initialized: {settings.embedding_model}")
    
    # Initialize database operations
    db_operations = DatabaseOperations()
    
    # Initialize tools with dependencies
    initialize_tools(db_operations, embedder)
    logger.info("Tools initialized successfully")


async def shutdown():
    """Clean up resources on shutdown."""
    logger.info("Shutting down FastMCP server...")
    await DbContext.dispose()
    logger.info("Database connections closed")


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
    
    # Run startup
    asyncio.run(startup())
    
    # Run FastMCP server over HTTP
    # FastMCP handles HTTP server setup automatically
    try:
        mcp.run(
            transport="http",  # HTTP transport (SSE-based)
            host=settings.host,
            port=settings.port,
        )
    except KeyboardInterrupt:
        logger.info("Received shutdown signal")
    finally:
        asyncio.run(shutdown())
