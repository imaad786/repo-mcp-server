"""
Database operations for Neo4j and Qdrant.

Ported and adapted from langchain-based-tools/storage/
Provides unified interface for graph and vector operations.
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
        
        Args:
            query: Cypher query string
            parameters: Query parameters
            
        Returns:
            List of result records as dictionaries
        """
        async with DbContext.get_neo4j_session() as session:
            try:
                result = await session.run(query, parameters or {})
                records = await result.data()
                logger.debug(f"Cypher query returned {len(records)} records")
                return records
            except Exception as e:
                logger.error(f"Cypher query failed: {e}")
                raise

    def vector_search(
        self,
        query_vector: List[float],
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        repo_namespace: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Perform vector similarity search in Qdrant.
        
        Args:
            query_vector: Query embedding vector
            top_k: Number of results to return
            filters: Optional filters (e.g., {'owner_kind': 'FUNCTION'})
            repo_namespace: Repository namespace for collection selection
            
        Returns:
            List of search results with similarity scores and payloads
        """
        try:
            qdrant_client = DbContext.get_qdrant_client()
            vector_store = QdrantVectorStore(qdrant_client, repo_namespace)
            results = vector_store.search(
                query_vector=query_vector,
                top_k=top_k,
                filters=filters,
                repo_namespace=repo_namespace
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
        repo_namespace: Optional[str] = None
    ):
        """
        Create Qdrant collection for a repository.
        
        Args:
            vector_dim: Dimension of embedding vectors
            repo_namespace: Repository namespace for collection naming
        """
        try:
            qdrant_client = DbContext.get_qdrant_client()
            vector_store = QdrantVectorStore(qdrant_client, repo_namespace)
            vector_store.create_collection(vector_dim=vector_dim, repo_namespace=repo_namespace)
        except Exception as e:
            logger.error(f"Failed to create vector collection: {e}")
            raise
