"""
Vector embedding generation for semantic search.

Ported from langchain-based-tools/embedding/embedder.py
This module provides language-agnostic embedding functionality.
"""

import logging
from typing import Optional

try:
    import numpy as np
    import torch
    from sentence_transformers import SentenceTransformer
except ImportError:
    np = None
    torch = None
    SentenceTransformer = None


logger = logging.getLogger(__name__)


class Embedder:
    """
    Vector embedding generator for semantic search.

    Features:
    - Auto device selection (CUDA/CPU)
    - FP16 support for GPU
    - Normalized embeddings for cosine similarity
    - Singleton pattern for expensive model loading
    """

    _instance: Optional['Embedder'] = None
    _initialized: bool = False

    def __new__(cls, *args, **kwargs):
        """Singleton pattern: ensure only one instance exists."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __init__(
        self,
        model_name: str = "all-MiniLM-L6-v2",
        device: Optional[str] = None,
        normalize: bool = True,
        batch_size: int = 128,
    ):
        """
        Initialize embedder (only once due to singleton pattern).
        
        Args:
            model_name: HuggingFace model name for embeddings
            device: Device to use (cuda/cpu), auto-detected if None
            normalize: Whether to normalize embeddings for cosine similarity
            batch_size: Batch size for batch embedding operations
        """
        # Skip initialization if already done
        if self._initialized:
            return
            
        if SentenceTransformer is None:
            raise RuntimeError(
                "sentence-transformers not installed. "
                "Install with: pip install sentence-transformers torch"
            )

        self.model_name = model_name
        self.normalize = normalize
        self.batch_size = batch_size

        # Auto-select device
        if device is None:
            device = "cuda" if (torch and torch.cuda.is_available()) else "cpu"
        self.device = device

        logger.info(f"Loading embedding model: {model_name} on {device}")
        self.model = SentenceTransformer(model_name, device=device, trust_remote_code=True)

        # Enable FP16 on GPU for faster inference
        if self.device == "cuda" and torch:
            try:
                self.model = self.model.half()
                logger.info("FP16 enabled for GPU inference")
            except Exception:
                logger.warning("FP16 not available, using FP32")

        self._initialized = True
        logger.info(f"Embedder initialized with dimension {self.dim}")

    @property
    def dim(self) -> int:
        """Get embedding dimension."""
        try:
            return int(self.model.get_sentence_embedding_dimension())
        except Exception:
            return 384  # Default for all-MiniLM-L6-v2

    def embed(self, text: str) -> Optional[np.ndarray]:
        """
        Generate embedding for text.

        Args:
            text: Input text to embed

        Returns:
            Numpy array of embedding vector, or None if embedding fails
        """
        if not text.strip():
            return None

        try:
            vec = self.model.encode(
                text,
                convert_to_numpy=True,
                normalize_embeddings=self.normalize,
                show_progress_bar=False,
            )
            return vec.astype(np.float32)
        except Exception as e:
            logger.debug(f"Embedding failed: {e}")
            return None

    def embed_batch(self, texts: list[str]) -> Optional[np.ndarray]:
        """
        Generate embeddings for multiple texts.

        Args:
            texts: List of input texts to embed

        Returns:
            Numpy array of embedding vectors (shape: [len(texts), dim])
        """
        if not texts:
            return None

        try:
            vecs = self.model.encode(
                texts,
                batch_size=self.batch_size,
                convert_to_numpy=True,
                normalize_embeddings=self.normalize,
                show_progress_bar=False,
            )
            return vecs.astype(np.float32)
        except Exception as e:
            logger.error(f"Batch embedding failed: {e}")
            return None
