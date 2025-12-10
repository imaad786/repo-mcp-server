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
    Adapted from FastAPI template's DbContext pattern.
    """
    
    __neo4j_driver__: Optional[AsyncDriver] = None
    __qdrant_client__: Optional[QdrantClient] = None
    __neo4j_uri__: Optional[str] = None
    __neo4j_user__: Optional[str] = None
    __neo4j_password__: Optional[str] = None
    __qdrant_uri__: Optional[str] = None

    @staticmethod
    def initialize(
        neo4j_uri: str,
        neo4j_user: str,
        neo4j_password: str,
        qdrant_uri: str
    ):
        """
        Initialize database connections.
        
        Args:
            neo4j_uri: Neo4j Bolt URI (e.g., bolt://localhost:7687)
            neo4j_user: Neo4j username
            neo4j_password: Neo4j password
            qdrant_uri: Qdrant HTTP URI (e.g., http://localhost:6333)
        """
        if DbContext.__neo4j_driver__ is None:
            DbContext.__neo4j_uri__ = neo4j_uri
            DbContext.__neo4j_user__ = neo4j_user
            DbContext.__neo4j_password__ = neo4j_password
            
            # Initialize Neo4j async driver with connection pooling
            DbContext.__neo4j_driver__ = AsyncGraphDatabase.driver(
                neo4j_uri,
                auth=(neo4j_user, neo4j_password),
                max_connection_pool_size=50,  # Max connections in pool
                connection_timeout=30.0,       # Connection timeout in seconds
                max_transaction_retry_time=30.0,  # Retry timeout
                keep_alive=True,
            )
            logger.info(f"Neo4j driver initialized: {neo4j_uri}")

        if DbContext.__qdrant_client__ is None:
            DbContext.__qdrant_uri__ = qdrant_uri
            
            # Initialize Qdrant client
            DbContext.__qdrant_client__ = QdrantClient(url=qdrant_uri)
            logger.info(f"Qdrant client initialized: {qdrant_uri}")

    @staticmethod
    def get_neo4j_driver() -> AsyncDriver:
        """Get Neo4j async driver instance."""
        if DbContext.__neo4j_driver__ is None:
            raise RuntimeError("Neo4j driver not initialized. Call DbContext.initialize() first.")
        return DbContext.__neo4j_driver__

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
        
        Yields:
            AsyncSession: Neo4j async session
        """
        driver = DbContext.get_neo4j_driver()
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
            await DbContext.__neo4j_driver__.close()
            DbContext.__neo4j_driver__ = None
            logger.info("Neo4j driver closed")

        if DbContext.__qdrant_client__ is not None:
            DbContext.__qdrant_client__.close()
            DbContext.__qdrant_client__ = None
            logger.info("Qdrant client closed")
