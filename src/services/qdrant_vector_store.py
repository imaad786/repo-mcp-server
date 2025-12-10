"""
Qdrant vector store for code embeddings.

Ported from langchain-based-tools/storage/qdrant_vector_store.py
Manages Qdrant collections for vector similarity search.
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
    - Unique collection per repository namespace
    - Cosine similarity search
    - Keyword filtering on metadata fields
    """

    def __init__(self, client: QdrantClient, repo_namespace: Optional[str] = None):
        """
        Initialize Qdrant vector store.
        
        Args:
            client: Qdrant client instance
            repo_namespace: Repository namespace for collection naming
        """
        self.client = client
        self.repo_namespace = repo_namespace

    def _get_collection_name(self, repo_namespace: Optional[str] = None) -> str:
        """
        Get collection name for a repository namespace.
        
        Args:
            repo_namespace: Repository namespace (uses instance default if None)
            
        Returns:
            Collection name (sanitized for Qdrant)
        """
        base_name = "code_embeddings"
        if not repo_namespace:
            return base_name

        # Convert repo URL/path to safe collection name
        safe_namespace = repo_namespace.replace('https://', '').replace('http://', '')
        safe_namespace = safe_namespace.replace('/', '_').replace('.', '_').replace(':', '_')
        return f"{base_name}_{safe_namespace}"

    def create_collection(self, vector_dim: int, repo_namespace: Optional[str] = None):
        """
        Create Qdrant collection for storing code embeddings.
        
        Args:
            vector_dim: Dimension of embedding vectors
            repo_namespace: Repository namespace for collection naming
        """
        collection_name = self._get_collection_name(repo_namespace)
        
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
            
            # Create payload indexes for efficient filtering
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="owner_kind",
                field_schema="keyword",
            )
            self.client.create_payload_index(
                collection_name=collection_name,
                field_name="repo_namespace",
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
        repo_namespace: Optional[str] = None
    ):
        """
        Insert or update vectors in Qdrant collection.
        
        Args:
            vectors: List of embedding vectors
            payloads: List of metadata payloads (owner_id, owner_qname, etc.)
            ids: Optional list of point IDs (auto-generated if None)
            repo_namespace: Repository namespace for collection selection
        """
        collection_name = self._get_collection_name(repo_namespace)
        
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
        repo_namespace: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Search for similar vectors in Qdrant collection.
        
        Args:
            query_vector: Query embedding vector
            top_k: Number of results to return
            filters: Optional filters (e.g., {'owner_kind': 'FUNCTION'})
            repo_namespace: Repository namespace for collection selection
            
        Returns:
            List of search results with similarity scores and payloads
        """
        collection_name = self._get_collection_name(repo_namespace)
        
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

    def delete_collection(self, repo_namespace: Optional[str] = None):
        """
        Delete Qdrant collection for a repository.
        
        Args:
            repo_namespace: Repository namespace for collection selection
        """
        collection_name = self._get_collection_name(repo_namespace)
        
        try:
            self.client.delete_collection(collection_name=collection_name)
            logger.info(f"Deleted Qdrant collection: {collection_name}")
        except Exception as e:
            logger.warning(f"Failed to delete collection '{collection_name}': {e}")
