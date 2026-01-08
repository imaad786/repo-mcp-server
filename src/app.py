"""
FastMCP HTTP server application.

This module sets up the FastMCP server with all code analysis tools,
using modern FastMCP patterns including dependency injection and middleware.

Data is isolated by task_id (UUID). Each indexing task creates its own
isolated dataset in Neo4j and Qdrant.
"""

import logging
from pathlib import Path
from typing import Any, Dict, Optional

from fastmcp import FastMCP
from fastmcp.server.dependencies import get_context
from fastmcp.server.context import Context
from mcp.types import PromptMessage, TextContent

from .middleware import TaskIdMiddleware
from .tools import (
    execute_cypher_query_tool,
    semantic_code_search_tool,
    analyze_class_tool,
    analyze_function_tool,
    find_dependencies_tool,
    analyze_code_quality_tool,
)


logger = logging.getLogger(__name__)


# ============================================================================
# FastMCP Application Setup
# ============================================================================

# Create FastMCP instance
mcp = FastMCP(
    name="Code Analysis MCP Server",
)

# Add middleware to extract task_id and repo_namespace from headers
mcp.add_middleware(TaskIdMiddleware())
logger.info("Added TaskIdMiddleware to extract task_id and repo_namespace from headers")


# ============================================================================
# Register Tools
# ============================================================================

@mcp.tool()
async def execute_cypher_query(
    query: str,
    parameters: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Execute a Cypher query against the code graph database.

    Use this tool to run custom graph queries for:
    - Finding specific entities (classes, functions, modules)
    - Analyzing relationships (calls, imports, inheritance)
    - Exploring code structure and dependencies
    - Calculating metrics and statistics

    Both task_id and repo_namespace are automatically extracted from HTTP headers:
    - X-Task-Id (required): UUID for data isolation
    - X-Repo-Namespace (optional): Repository URL for filtering

    Include $task_id in your Cypher queries. Use $repo_namespace for additional filtering if needed.

    Examples:
    - Find all classes: "MATCH (c:CLASS {task_id: $task_id}) RETURN c.name, c.qualified_name LIMIT 10"
    - Find function calls: "MATCH (f:FUNCTION {task_id: $task_id, qualified_name: $qualified_name})-[:CALLS]->(callee) RETURN callee.qualified_name"
    - Get class methods: "MATCH (m:METHOD)-[:MEMBER_OF]->(c:CLASS {task_id: $task_id, name: $name}) RETURN m.name"

    Args:
        query: A valid Cypher query string
        parameters: Optional dictionary of query parameters
        ctx: FastMCP context (automatically injected)

    Returns:
        Formatted string with query results
    """
    return await execute_cypher_query_tool(query, parameters)


@mcp.tool()
async def semantic_code_search(
    query_text: str,
    top_k: int = 5,
    filters: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Search for code semantically similar to the query using vector embeddings.

    Use this tool to find code by meaning, not just keywords:
    - "user authentication logic"
    - "error handling patterns"
    - "database connection setup"
    - "API endpoint definitions"

    Returns the most relevant code entities with similarity scores.
    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        query_text: Natural language search query
        top_k: Number of results to return (default: 5)
        filters: Optional filters dict (e.g., {'kind': 'FUNCTION'})
        ctx: FastMCP context (automatically injected)

    Returns:
        Formatted string with search results
    """
    return await semantic_code_search_tool(query_text, top_k, filters)


@mcp.tool()
async def analyze_class(
    qualified_name: str,
) -> str:
    """
    Analyze a specific class in detail.

    Provides comprehensive information about:
    - Class metadata (name, file, location)
    - Methods and their signatures
    - Inheritance hierarchy
    - Dependencies (imports, uses, instantiations)
    - Decorators and annotations
    - Documentation status

    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        qualified_name: Fully qualified name of the class (e.g., 'myapp.services.UserService')
        ctx: FastMCP context (automatically injected)

    Returns:
        Formatted string with class analysis
    """
    return await analyze_class_tool(qualified_name)


@mcp.tool()
async def analyze_function(
    qualified_name: str,
) -> str:
    """
    Analyze a specific function in detail.

    Provides comprehensive information about:
    - Function metadata (name, file, location)
    - Parameters and type annotations
    - Return type
    - What it calls (functions/methods)
    - What it instantiates (classes)
    - Where it's called from
    - Exceptions raised
    - Documentation
    - Complexity indicators

    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        qualified_name: Fully qualified name of the function (e.g., 'myapp.utils.calculate_total')
        ctx: FastMCP context (automatically injected)

    Returns:
        Formatted string with function analysis
    """
    return await analyze_function_tool(qualified_name)


@mcp.tool()
async def find_dependencies(
    entity_qualified_name: Optional[str] = None,
    dependency_type: str = "all",
) -> str:
    """
    Find dependencies for an entity or analyze repository-wide dependencies.

    Dependency types:
    - 'imports': External libraries and modules imported
    - 'calls': Functions/methods called
    - 'instantiates': Classes instantiated (constructor calls)
    - 'uses': Variables and attributes used
    - 'inherits': Base classes inherited from
    - 'all': All dependency types

    If no entity_qualified_name is provided, analyzes all dependencies in the task's dataset.
    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        entity_qualified_name: Optional fully qualified name of entity to analyze
        dependency_type: Type of dependencies to find (default: 'all')
        ctx: FastMCP context (automatically injected)

    Returns:
        Formatted string with dependency analysis
    """
    return await find_dependencies_tool(entity_qualified_name, dependency_type)


@mcp.tool()
async def analyze_code_quality(
    analysis_type: str = "overview",
) -> str:
    """
    Analyze code quality metrics and patterns.

    Analysis types:
    - 'overview': General quality metrics and statistics
    - 'complexity': Functions/classes with high complexity
    - 'documentation': Documentation coverage analysis
    - 'hotspots': Most called/used code (potential areas of risk)

    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        analysis_type: Type of analysis to perform (default: 'overview')
        ctx: FastMCP context (automatically injected)

    Returns:
        Formatted string with quality analysis
    """
    return await analyze_code_quality_tool(analysis_type)


logger.info("All MCP tools registered successfully with modern FastMCP patterns")
logger.info("Tools will automatically use task_id from X-Task-Id and repo_namespace from X-Repo-Namespace headers")


# ============================================================================
# Register Prompts
# ============================================================================

@mcp.prompt()
async def code_intelligence_assistant() -> PromptMessage:
    """
    System prompt for the Code Intelligence Assistant.

    Provides comprehensive instructions for analyzing code using the hybrid
    knowledge graph system (Neo4j + Qdrant) with proper task_id filtering.
    """
    # Read the system prompt from file
    prompt_path = Path(__file__).parent.parent / "prompts" / "AGENT_SYSTEM_PROMPT.md"

    try:
        with open(prompt_path, "r", encoding="utf-8") as f:
            system_prompt = f.read()
        return PromptMessage(role="assistant", content=TextContent(type="text", text=system_prompt))
    except FileNotFoundError:
        logger.error(f"System prompt file not found at: {prompt_path}")
        return PromptMessage(role="assistant", content=TextContent(type="text", text="System prompt not available."))


logger.info("System prompt registered successfully")
