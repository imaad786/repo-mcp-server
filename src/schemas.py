"""
Input schemas for MCP tools.

Ported from langchain-based-tools/schemas.py
Defines Pydantic models for validating tool inputs.

Data is isolated by task_id (UUID). Each indexing task creates its own
isolated dataset in Neo4j and Qdrant.
"""

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class CypherQueryInput(BaseModel):
    """Input schema for Cypher query execution."""
    query: str = Field(
        description="A valid Cypher query to execute against the graph database. "
                    "Always filter by task_id when analyzing a specific indexing task's data."
    )
    parameters: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional parameters for the Cypher query (e.g., {'task_id': 'uuid', 'class_name': 'User'})"
    )


class VectorSearchInput(BaseModel):
    """Input schema for vector similarity search."""
    query_text: str = Field(
        description="Natural language query to search for semantically similar code. "
                    "E.g., 'authentication logic', 'database connection', 'error handling'"
    )
    top_k: int = Field(
        default=5,
        description="Number of results to return (default: 5)"
    )
    task_id: Optional[str] = Field(
        default=None,
        description="Filter results to a specific indexing task's data (UUID)"
    )
    filters: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Additional filters like {'node_type': 'FUNCTION'} or {'language': 'python'}"
    )


class AnalyzeEntityInput(BaseModel):
    """Input schema for analyzing a specific entity."""
    qualified_name: str = Field(
        description="Fully qualified name of the entity to analyze (e.g., 'myapp.services.user.UserService')"
    )
    task_id: Optional[str] = Field(
        default=None,
        description="Task ID (UUID) to search in"
    )


class FindDependenciesInput(BaseModel):
    """Input schema for finding dependencies."""
    entity_qualified_name: Optional[str] = Field(
        default=None,
        description="Fully qualified name of entity to find dependencies for"
    )
    task_id: Optional[str] = Field(
        default=None,
        description="Task ID (UUID) to analyze"
    )
    dependency_type: str = Field(
        default="all",
        description="Type of dependencies: 'imports', 'calls', 'instantiates', 'uses', 'inherits', or 'all'"
    )


class CodeQualityInput(BaseModel):
    """Input schema for code quality analysis."""
    task_id: Optional[str] = Field(
        default=None,
        description="Task ID (UUID) to analyze"
    )
    analysis_type: str = Field(
        default="overview",
        description="Type of analysis: 'overview', 'complexity', 'documentation', 'hotspots'"
    )
