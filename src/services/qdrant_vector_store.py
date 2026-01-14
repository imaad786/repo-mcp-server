"""
Qdrant vector store for code embeddings.

Ported from langchain-based-tools/storage/qdrant_vector_store.py
Manages Qdrant collections for vector similarity search.

Data is isolated by task_id (UUID). Each indexing task creates its own
collection with the naming convention: code_embeddings_{task_id_without_dashes}
"""

import logging
import re
from typing import Any, Dict, List, Optional

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
)


logger = logging.getLogger(__name__)


class QdrantVectorStore:
    """
    Qdrant vector store for code embeddings.

    Features:
    - Unique collection per indexing task (task_id)
    - Cosine similarity search
    - Keyword filtering on metadata fields
    """

    def __init__(self, client: QdrantClient, task_id: Optional[str] = None):
        """
        Initialize Qdrant vector store.

        Args:
            client: Qdrant client instance
            task_id: Task ID (UUID) for collection naming
        """
        self.client = client
        self.task_id = task_id

    def _get_collection_name(self, task_id: Optional[str] = None) -> str:
        """
        Get collection name for a task ID.

        Collection naming convention: code_embeddings_{task_id_without_dashes}
        Example: code_embeddings_a1b2c3d4e5f67890abcdef1234567890

        Args:
            task_id: Task ID UUID (uses instance default if None)

        Returns:
            Collection name (sanitized for Qdrant)
        """
        base_name = "code_embeddings"
        effective_task_id = task_id or self.task_id
        if not effective_task_id:
            return base_name

        # Remove dashes from UUID to create collection name
        safe_task_id = effective_task_id.replace('-', '')
        return f"{base_name}_{safe_task_id}"

    def create_collection(self, vector_dim: int, task_id: Optional[str] = None):
        """
        Create Qdrant collection for storing code embeddings.

        Args:
            vector_dim: Dimension of embedding vectors
            task_id: Task ID for collection naming
        """
        collection_name = self._get_collection_name(task_id)

        try:
            # Check if collection exists
            collections = self.client.get_collections().collections
            if any(c.name == collection_name for c in collections):
                logger.info(f"Collection '{collection_name}' already exists")
                return

            # Create collection with cosine distance
            self.client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=vector_dim, distance=Distance.COSINE),
            )

            # Create payload indexes for efficient filtering (per SCHEMA.md)
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="node_type",
                field_schema="keyword",
            )
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="language",
                field_schema="keyword",
            )
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="task_id",
                field_schema="keyword",
            )

            logger.info(f"Created Qdrant collection: {collection_name} (dim={vector_dim})")

        except Exception as e:
            logger.error(f"Failed to create Qdrant collection: {e}")
            raise

    def upsert_vectors(
        self,
        vectors: List[List[float]],
        payloads: List[Dict[str, Any]],
        ids: Optional[List[str]] = None,
        task_id: Optional[str] = None
    ):
        """
        Insert or update vectors in Qdrant collection.

        Args:
            vectors: List of embedding vectors
            payloads: List of metadata payloads (owner_id, owner_qname, etc.)
            ids: Optional list of point IDs (auto-generated if None)
            task_id: Task ID for collection selection
        """
        collection_name = self._get_collection_name(task_id)

        try:
            # Generate IDs if not provided
            if ids is None:
                ids = [str(i) for i in range(len(vectors))]

            # Create points
            points = [
                PointStruct(id=point_id, vector=vector, payload=payload)
                for point_id, vector, payload in zip(ids, vectors, payloads)
            ]

            # Upsert to Qdrant
            self.client.upsert(
                collection_name=collection_name,
                points=points,
            )

            logger.info(f"Upserted {len(points)} vectors to '{collection_name}'")

        except Exception as e:
            logger.error(f"Failed to upsert vectors: {e}")
            raise

    def search(
        self,
        query_vector: List[float],
        top_k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Search for similar vectors in Qdrant collection.

        Args:
            query_vector: Query embedding vector
            top_k: Number of results to return
            filters: Optional filters (e.g., {'node_type': 'FUNCTION', 'language': 'python'})
            task_id: Task ID for collection selection

        Returns:
            List of search results with similarity scores and payloads
        """
        collection_name = self._get_collection_name(task_id)

        try:
            # Build filter conditions
            filter_conditions = None
            if filters:
                conditions = []
                for key, value in filters.items():
                    conditions.append(
                        FieldCondition(
                            key=key,
                            match=MatchValue(value=value)
                        )
                    )
                if conditions:
                    filter_conditions = Filter(must=conditions)
            # Perform search
            search_result = self.client.query_points(
                collection_name=collection_name,
                query=query_vector,
                query_filter=filter_conditions,
                limit=top_k,
                with_payload=True,
                with_vectors=False  # Include vectors in results
            )

            # Format results
            results = []
            for scored_point in search_result.points:
                result_dict = {
                    'id': scored_point.id,
                    'score': scored_point.score,
                    'payload': scored_point.payload,
                }
                # Add vector if available
                # if scored_point.vector is not None:
                #     # Convert vector to list if it's not already
                #     if isinstance(scored_point.vector, list):
                #         result_dict['vector'] = scored_point.vector
                #     else:
                #         result_dict['vector'] = list(scored_point.vector)

                results.append(result_dict)

            logger.debug(f"Vector search returned {len(results)} results from '{collection_name}'")
            return results

        except Exception as e:
            logger.error(f"Vector search failed: {e}")
            return []

    def delete_collection(self, task_id: Optional[str] = None):
        """
        Delete Qdrant collection for a task.

        Args:
            task_id: Task ID for collection selection
        """
        collection_name = self._get_collection_name(task_id)

        try:
            self.client.delete_collection(collection_name=collection_name)
            logger.info(f"Deleted Qdrant collection: {collection_name}")
        except Exception as e:
            logger.warning(f"Failed to delete collection '{collection_name}': {e}")
