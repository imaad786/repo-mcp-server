"""Application settings using Pydantic."""

from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .env_utils import EnvUtils


class Settings(BaseSettings):
    """Application settings with validation."""
    
    # Server configuration
    host: str = Field(alias="HOST", default="0.0.0.0")
    port: int = Field(alias="PORT", ge=1, le=65535, default=8080)

    # Neo4j configuration
    neo4j_uri: str = Field(alias="NEO4J_URI")
    neo4j_user: str = Field(alias="NEO4J_USER", default="neo4j")
    neo4j_password: str = Field(alias="NEO4J_PASSWORD")

    # Qdrant configuration
    qdrant_uri: str = Field(alias="QDRANT_URI")

    # Embedding configuration
    embedding_model: str = Field(alias="EMBEDDING_MODEL", default="all-MiniLM-L6-v2")
    embedding_device: Optional[str] = Field(alias="EMBEDDING_DEVICE", default=None)

    # CORS Configuration - comma-separated list of allowed origins, or "*" for all
    cors_allowed_origins: str = Field(alias="CORS_ALLOWED_ORIGINS", default="*")

    @field_validator('neo4j_uri')
    @classmethod
    def validate_neo4j_uri(cls, v: str) -> str:
        """Validate Neo4j URI format."""
        if not v:
            raise ValueError('NEO4J_URI cannot be empty')
        if not v.startswith(('bolt://', 'neo4j://', 'bolt+s://', 'neo4j+s://')):
            raise ValueError('NEO4J_URI must be a valid Neo4j Bolt connection string')
        return v

    @field_validator('qdrant_uri')
    @classmethod
    def validate_qdrant_uri(cls, v: str) -> str:
        """Validate Qdrant URI format."""
        if not v:
            raise ValueError('QDRANT_URI cannot be empty')
        if not v.startswith(('http://', 'https://')):
            raise ValueError('QDRANT_URI must be a valid HTTP(S) URL')
        return v

    model_config = SettingsConfigDict(
        env_file=EnvUtils.get_env_file_path(),
        extra="allow"
    )
