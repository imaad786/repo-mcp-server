"""
Input schemas for MCP tools.

Ported from langchain-based-tools/schemas.py
Defines Pydantic models for validating tool inputs.
"""

from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class CypherQueryInput(BaseModel):
    """Input schema for Cypher query execution."""
    query: str = Field(
        description="A valid Cypher query to execute against the graph database. "
                    "Always filter by repo_namespace when analyzing a specific repository."
    )
    parameters: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional parameters for the Cypher query (e.g., {'repo_url': 'https://...', 'class_name': 'User'})"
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
    repo_namespace: Optional[str] = Field(
        default=None,
        description="Filter results to a specific repository namespace"
    )
    filters: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Additional filters like {'kind': 'Function'} or {'language': 'python'}"
    )


class AnalyzeEntityInput(BaseModel):
    """Input schema for analyzing a specific entity."""
    qname: str = Field(
        description="Fully qualified name of the entity to analyze (e.g., 'myapp.services.user.UserService')"
    )
    repo_namespace: Optional[str] = Field(
        default=None,
        description="Repository namespace to search in"
    )


class FindDependenciesInput(BaseModel):
    """Input schema for finding dependencies."""
    entity_qname: Optional[str] = Field(
        default=None,
        description="Qualified name of entity to find dependencies for"
    )
    repo_namespace: Optional[str] = Field(
        default=None,
        description="Repository namespace to analyze"
    )
    dependency_type: str = Field(
        default="all",
        description="Type of dependencies: 'imports', 'calls', 'instantiates', 'uses', 'inherits', or 'all'"
    )


class CodeQualityInput(BaseModel):
    """Input schema for code quality analysis."""
    repo_namespace: Optional[str] = Field(
        default=None,
        description="Repository namespace to analyze"
    )
    analysis_type: str = Field(
        default="overview",
        description="Type of analysis: 'overview', 'complexity', 'documentation', 'hotspots'"
    )
