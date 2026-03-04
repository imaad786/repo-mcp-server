"""Database context management for Neo4j and Qdrant connections."""

import logging
from typing import Optional

from neo4j import AsyncGraphDatabase, AsyncDriver, AsyncSession
from qdrant_client import QdrantClient
from contextlib import asynccontextmanager


logger = logging.getLogger(__name__)


class DbContext:
    """
    Singleton database context for Neo4j and Qdrant connections.

    Manages connection lifecycle and provides session factories.

    Neo4j driver is created lazily on first use to avoid event loop mismatch.
    When the app calls initialize() at import/startup time and then mcp.run()
    creates a different event loop, eagerly creating the async driver would bind
    it to the wrong loop. Lazy creation ensures the driver is bound to the
    event loop that actually serves requests.
    """

    __neo4j_driver__: Optional[AsyncDriver] = None
    __qdrant_client__: Optional[QdrantClient] = None
    __neo4j_config__: Optional[dict] = None
    __qdrant_uri__: Optional[str] = None
    __indexes_ensured__: bool = False

    @staticmethod
    def initialize(
        neo4j_uri: str,
        neo4j_user: str,
        neo4j_password: str,
        qdrant_uri: str
    ):
        """
        Store database config and initialize synchronous clients.

        Neo4j async driver is NOT created here — it is created lazily on first
        get_neo4j_driver() call to ensure it binds to the correct event loop.

        Args:
            neo4j_uri: Neo4j Bolt URI (e.g., bolt://localhost:7687)
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password
            qdrant_uri: Qdrant HTTP URI (e.g., http://localhost:6333)
        """
        # Store Neo4j config for lazy driver creation
        if DbContext.__neo4j_config__ is None:
            DbContext.__neo4j_config__ = {
                "uri": neo4j_uri,
                "user": neo4j_user,
                "password": neo4j_password,
            }
            logger.info(f"Neo4j config stored (lazy init): {neo4j_uri}")

        # Qdrant client is synchronous — safe to create immediately
        if DbContext.__qdrant_client__ is None:
            DbContext.__qdrant_uri__ = qdrant_uri
            DbContext.__qdrant_client__ = QdrantClient(url=qdrant_uri)
            logger.info(f"Qdrant client initialized: {qdrant_uri}")

    @staticmethod
    def _ensure_neo4j_driver() -> AsyncDriver:
        """
        Lazily create the Neo4j async driver on first use.

        This ensures the driver is created on the event loop that will actually
        use it (the one mcp.run()/uvicorn creates), not a throwaway loop from
        asyncio.run(startup()).
        """
        if DbContext.__neo4j_driver__ is None:
            config = DbContext.__neo4j_config__
            if config is None:
                raise RuntimeError("Neo4j not configured. Call DbContext.initialize() first.")
            DbContext.__neo4j_driver__ = AsyncGraphDatabase.driver(
                config["uri"],
                auth=(config["user"], config["password"]),
                max_connection_pool_size=50,
                connection_timeout=30.0,
                max_transaction_retry_time=30.0,
                keep_alive=True,
                max_connection_lifetime=300,       # recycle connections every 5 min
                liveness_check_timeout=30,         # check connection is alive before use
            )
            logger.info(f"Neo4j async driver created (lazy): {config['uri']}")
        return DbContext.__neo4j_driver__

    @staticmethod
    def get_neo4j_driver() -> AsyncDriver:
        """Get Neo4j async driver instance (created lazily on first call)."""
        return DbContext._ensure_neo4j_driver()

    @staticmethod
    def get_qdrant_client() -> QdrantClient:
        """Get Qdrant client instance."""
        if DbContext.__qdrant_client__ is None:
            raise RuntimeError("Qdrant client not initialized. Call DbContext.initialize() first.")
        return DbContext.__qdrant_client__

    @staticmethod
    @asynccontextmanager
    async def get_neo4j_session():
        """
        Context manager for Neo4j async session.

        On first call, also ensures Neo4j indexes exist (idempotent).

        Yields:
            AsyncSession: Neo4j async session
        """
        driver = DbContext.get_neo4j_driver()

        # Ensure indexes once per app lifetime (idempotent with indexer)
        if not DbContext.__indexes_ensured__:
            DbContext.__indexes_ensured__ = True
            try:
                async with driver.session() as idx_session:
                    await idx_session.run(
                        "CREATE INDEX node_task_id IF NOT EXISTS FOR (n:Node) ON (n.task_id)"
                    )
                    await idx_session.run(
                        "CREATE INDEX node_file_path IF NOT EXISTS FOR (n:Node) ON (n.file_path)"
                    )
                logger.info("Neo4j indexes ensured (task_id, file_path)")
            except Exception as e:
                logger.warning(f"Failed to ensure Neo4j indexes (non-fatal): {e}")

        session: AsyncSession = driver.session()
        try:
            yield session
        except Exception as e:
            logger.exception("Neo4j session error occurred")
            raise
        finally:
            await session.close()

    @staticmethod
    async def dispose():
        """Dispose of database connections. Called during shutdown."""
        if DbContext.__neo4j_driver__ is not None:
            try:
                await DbContext.__neo4j_driver__.close()
            except Exception as e:
                logger.debug(f"Neo4j driver close error (expected on shutdown): {e}")
            DbContext.__neo4j_driver__ = None
            logger.info("Neo4j driver closed")

        if DbContext.__qdrant_client__ is not None:
            DbContext.__qdrant_client__.close()
            DbContext.__qdrant_client__ = None
            logger.info("Qdrant client closed")
