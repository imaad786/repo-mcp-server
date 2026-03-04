"""
Database operations for Neo4j and Qdrant.

Ported and adapted from langchain-based-tools/storage/
Provides unified interface for graph and vector operations.

Data is isolated by task_id (UUID). Each indexing task creates its own
isolated dataset in Neo4j (via task_id property) and Qdrant (via collection naming).
"""

import logging
from typing import Any, Dict, List, Optional

from neo4j import AsyncSession

from ..db import DbContext
from .qdrant_vector_store import QdrantVectorStore
from .embedder import Embedder


logger = logging.getLogger(__name__)


class DatabaseOperations:
    """
    Unified database operations for Neo4j (graph) and Qdrant (vectors).

    This class provides high-level operations that combine Neo4j driver,
    Qdrant client, and embedder functionality.

    Data isolation is by task_id (UUID from indexing_tasks table).
    """

    def __init__(self):
        """Initialize database operations (uses DbContext singletons)."""
        pass

    async def execute_cypher(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Execute a Cypher query against Neo4j.

        Retries once on defunct/stale connection errors.

        Args:
            query: Cypher query string
            parameters: Query parameters

        Returns:
            List of result records as dictionaries
        """
        last_error = None
        for attempt in range(2):
            async with DbContext.get_neo4j_session() as session:
                try:
                    result = await session.run(query, parameters or {})
                    records = await result.data()
                    logger.debug(f"Cypher query returned {len(records)} records")
                    return records
                except Exception as e:
                    last_error = e
                    err_msg = str(e).lower()
                    if attempt == 0 and ("defunct" in err_msg or "broken" in err_msg or "connection reset" in err_msg):
                        logger.warning(f"Neo4j defunct connection on attempt {attempt + 1}, retrying: {e}")
                        continue
                    logger.error(f"Cypher query failed: {e}")
                    raise
        raise last_error

    def vector_search(
        self,
        query_vector: List[float],
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Perform vector similarity search in Qdrant.

        Args:
            query_vector: Query embedding vector
            top_k: Number of results to return
            filters: Optional filters (e.g., {'node_type': 'FUNCTION', 'language': 'python'})
            task_id: Task ID for collection selection

        Returns:
            List of search results with similarity scores and payloads
        """
        try:
            qdrant_client = DbContext.get_qdrant_client()
            vector_store = QdrantVectorStore(qdrant_client, task_id)
            results = vector_store.search(
                query_vector=query_vector,
                top_k=top_k,
                filters=filters,
                task_id=task_id
            )
            formatted_results = []
            for result in results:
                formatted_results.append({
                    "node": result["payload"],  # Payload contains metadata
                    "similarity": result["score"]  # Qdrant score is already similarity
                })

            logger.info(f"Vector search returned {len(formatted_results)} results")
            return formatted_results
        except Exception as e:
            logger.error(f"Vector search failed: {e}")
            return []

    def create_vector_collection(
        self,
        vector_dim: int,
        task_id: Optional[str] = None
    ):
        """
        Create Qdrant collection for a task.

        Args:
            vector_dim: Dimension of embedding vectors
            task_id: Task ID for collection naming
        """
        try:
            qdrant_client = DbContext.get_qdrant_client()
            vector_store = QdrantVectorStore(qdrant_client, task_id)
            vector_store.create_collection(vector_dim=vector_dim, task_id=task_id)
        except Exception as e:
            logger.error(f"Failed to create vector collection: {e}")
            raise
