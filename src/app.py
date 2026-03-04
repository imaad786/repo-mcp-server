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
    get_source_code_tool,
    search_entities_tool,
    trace_call_chain_tool,
    get_file_structure_tool,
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
    Execute a raw Cypher query against the code graph database.

    IMPORTANT: Only use this tool as a LAST RESORT when no other tool can answer the question.
    Prefer these dedicated tools first:
    - get_source_code: To fetch source code for an entity
    - search_entities: To find entities by name, type, or file
    - trace_call_chain: To trace function call relationships
    - get_file_structure: To list entities in a file or list all files
    - analyze_class / analyze_function: For detailed entity analysis
    - find_dependencies: For dependency analysis
    - semantic_code_search: For natural language code search

    RESTRICTIONS:
    - Queries referencing CONTENT nodes, HAS_CONTENT, or code_snippet are BLOCKED.
      Use get_source_code to fetch source code instead.
    - CONTENT nodes are also stripped from results (catches generic queries like MATCH (n) RETURN n).
    - A LIMIT 200 is automatically appended if your query does not include one.
    - String fields longer than 2000 characters are truncated in results.

    Both task_id and repo_namespace are automatically extracted from HTTP headers.
    Include $task_id in your Cypher queries.

    Args:
        query: A valid Cypher query string (must include $task_id filter)
        parameters: Optional dictionary of query parameters

    Returns:
        Formatted string with query results (max 200 records, fields truncated at 2000 chars)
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
        filters: Optional filters dict (e.g., {'node_type': 'FUNCTION'}, {'language': 'python'})

    Returns:
        Formatted string with search results (docstrings truncated at 200 chars, code at 500 chars)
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
    - Dependencies (imports, uses, instantiations) — first 10 shown
    - Documentation status (docstring truncated at 500 chars)

    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        qualified_name: Fully qualified name of the class (e.g., 'myapp.services.UserService')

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
    - What it calls — first 10 shown
    - What it instantiates — first 10 shown
    - Where it's called from — first 10 shown
    - Exceptions raised
    - Documentation (docstring truncated at 500 chars)
    - Complexity indicators

    Both task_id and repo_namespace are automatically extracted from HTTP headers.

    Args:
        qualified_name: Fully qualified name of the function (e.g., 'myapp.utils.calculate_total')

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

    Returns:
        Formatted string with dependency analysis (repo-wide: top 20 packages)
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

    Returns:
        Formatted string with quality analysis (complexity/hotspots: max 20 results)
    """
    return await analyze_code_quality_tool(analysis_type)


@mcp.tool()
async def get_source_code(
    entity_name: str,
    entity_type: Optional[str] = None,
    file_path: Optional[str] = None,
) -> str:
    """
    Fetch the full source code for a code entity.

    Use this tool whenever you need to retrieve the actual implementation/source code
    of a class, function, method, or any other code entity. This is the PREFERRED and
    ONLY way to get source code — execute_cypher_query blocks CONTENT node access.

    The tool automatically handles the graph traversal to get complete source code
    from CONTENT nodes.

    Returns up to 5 matching entities. Source code is truncated at 10,000 chars per entity.
    Does not return FILE, MODULE, or REPOSITORY nodes — use get_file_structure for those.

    Args:
        entity_name: Name or qualified name of the entity (e.g., 'UserService', 'myapp.utils.calculate_total')
        entity_type: Optional filter by type: CLASS, FUNCTION, METHOD, VARIABLE, INTERFACE, ENUM, etc.
        file_path: Optional filter by file path (substring match, e.g., 'app.py', 'src/services/')

    Returns:
        Entity metadata and source code (max 5 entities, 10,000 chars per entity)
    """
    return await get_source_code_tool(entity_name, entity_type, file_path)


@mcp.tool()
async def search_entities(
    name: Optional[str] = None,
    entity_type: Optional[str] = None,
    file_path: Optional[str] = None,
    limit: int = 20,
) -> str:
    """
    Search for code entities by name, type, or file path.

    Use this tool to find entities in the codebase without writing Cypher queries.
    At least one filter must be provided. Results include metadata but not source code
    — use get_source_code to fetch the actual code for entities you find.

    Args:
        name: Entity name to search for (substring match, case-insensitive)
        entity_type: Filter by type: CLASS, FUNCTION, METHOD, FILE, MODULE, VARIABLE, INTERFACE, ENUM, etc.
        file_path: Filter by file path (substring match, e.g., 'services/', 'app.py')
        limit: Maximum number of results (default: 20, max: 50)

    Returns:
        List of matching entities with metadata (docstrings truncated at 150 chars, no source code)
    """
    return await search_entities_tool(name, entity_type, file_path, limit)


@mcp.tool()
async def trace_call_chain(
    qualified_name: str,
    direction: str = "outgoing",
    depth: int = 1,
) -> str:
    """
    Trace function/method call relationships in the code graph.

    Use this to understand:
    - What functions/methods a given function calls (outgoing)
    - What functions/methods call a given function (incoming)
    - Multi-hop call chains up to 5 levels deep

    Args:
        qualified_name: Fully qualified name of the function/method (e.g., 'myapp.services.user.create_user')
        direction: 'outgoing' to see what it calls (default), 'incoming' to see what calls it
        depth: Number of hops to trace (1-5, default: 1). Higher values show transitive calls.

    Returns:
        List of functions/methods in the call chain with file locations (max 50 results)
    """
    return await trace_call_chain_tool(qualified_name, direction, depth)


@mcp.tool()
async def get_file_structure(
    file_path: Optional[str] = None,
) -> str:
    """
    List all code entities in a specific file, or list all indexed files.

    Use this to understand the structure of a file or to see what files are in the codebase.

    - With file_path: Shows all classes, functions, methods, etc. in that file with line numbers (max 100 entities)
    - Without file_path: Lists all indexed files in the codebase (max 200 files)

    Args:
        file_path: File path to inspect (substring match). If omitted, lists all indexed files.

    Returns:
        File structure with entities and line numbers (docstrings truncated at 100 chars), or list of all indexed files
    """
    return await get_file_structure_tool(file_path)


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
