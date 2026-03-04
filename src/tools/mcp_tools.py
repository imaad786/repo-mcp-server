"""
FastMCP tools for code analysis.

Ported from langchain-based-tools/tools/
All tools reimplemented using FastMCP decorators instead of LangChain.

All tools automatically retrieve task_id and repo_namespace from context state,
which are set by the TaskIdMiddleware from HTTP headers:
- X-Task-Id (required): UUID for data isolation
- X-Repo-Namespace (optional): Repository URL for additional filtering

Data is isolated by task_id (UUID). Each indexing task creates its own
isolated dataset in Neo4j (via task_id property) and Qdrant (via collection naming).

Schema property names (from SCHEMA.md):
- Neo4j: id, name, qualified_name, file_path, start_line, end_line, language, task_id, repo_namespace, node_type, docstring
- Qdrant: node_id, node_type, name, qualified_name, file_path, language, task_id, repo_namespace, text
"""

import logging
from typing import Any, Dict, Optional, Tuple

from fastmcp.server.context import Context
from fastmcp.server.dependencies import get_context
from ..services import DatabaseOperations, Embedder
from ..schemas import (
    CypherQueryInput,
    VectorSearchInput,
    AnalyzeEntityInput,
    FindDependenciesInput,
    CodeQualityInput,
)


logger = logging.getLogger(__name__)


# Global instances (initialized by app)
db_operations: Optional[DatabaseOperations] = None
embedder: Optional[Embedder] = None


def initialize_tools(db_ops: DatabaseOperations, emb: Embedder):
    """
    Initialize tool dependencies.

    Called from app.py during startup to inject dependencies.

    Args:
        db_ops: Database operations instance
        emb: Embedder instance
    """
    global db_operations, embedder
    db_operations = db_ops
    embedder = emb
    logger.info("Tools initialized with database operations and embedder")


def get_context_params() -> Tuple[Optional[str], Optional[str]]:
    """
    Get task_id and repo_namespace from context state.

    Both values are automatically extracted from HTTP headers by the
    TaskIdMiddleware:
    - X-Task-Id -> task_id (required for data isolation)
    - X-Repo-Namespace -> repo_namespace (optional for filtering)

    Returns:
        Tuple of (task_id, repo_namespace)
    """
    ctx = get_context()
    task_id = ctx.get_state("task_id")
    repo_namespace = ctx.get_state("repo_namespace")
    return task_id, repo_namespace


# ============================================================================
# Tool: Execute Cypher Query
# ============================================================================

async def execute_cypher_query_tool(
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

    Both task_id and repo_namespace are automatically injected into the parameters
    from HTTP headers. Your query should use $task_id parameter for data isolation.

    IMPORTANT: Always include task_id filter in your query using the $task_id parameter.

    Available node properties:
    - id, name, qualified_name, file_path, start_line, end_line
    - language, task_id, repo_namespace, node_type, docstring, code_snippet

    RESTRICTIONS:
    - Queries referencing CONTENT nodes, HAS_CONTENT relationships, or content.code_snippet
      are BLOCKED. Use the get_source_code tool to fetch source code instead.
    - CONTENT nodes are also filtered out of results (for generic queries like MATCH (n) RETURN n).
    - A LIMIT 200 is automatically appended if the query does not include one.
    - String fields longer than 2000 characters are truncated in the output.

    IMPORTANT: Prefer using dedicated tools instead of this one:
    - get_source_code: To fetch source code for an entity
    - search_entities: To find entities by name, type, or file
    - trace_call_chain: To trace function call relationships
    - get_file_structure: To list entities in a file or list all files
    - analyze_class / analyze_function: For detailed entity analysis
    - find_dependencies: For dependency analysis
    - semantic_code_search: For natural language code search

    Only use this tool for custom queries that none of the above tools can handle.

    Examples:
    - "MATCH (c:CLASS {task_id: $task_id}) RETURN c.name, c.qualified_name LIMIT 10"
    - "MATCH (f:FUNCTION {task_id: $task_id})-[:CALLS]->(callee) RETURN callee.qualified_name"
    - "MATCH (c:CLASS {task_id: $task_id})-[:CONTAINS]->(m:METHOD) RETURN m.name"

    Args:
        query: A valid Cypher query using $task_id parameter
        parameters: Optional parameters for the Cypher query (task_id and repo_namespace auto-added)

    Returns:
        Formatted string with query results (max 200 records, fields truncated at 2000 chars)
    """
    try:
        ctx = get_context()
        task_id, repo_namespace = get_context_params()

        # Require task_id for data isolation
        if not task_id:
            return "Error: task_id is required for query execution. Ensure X-Task-Id header is set."

        # Validate that the query includes task_id filtering
        if "$task_id" not in query and "task_id" not in query:
            return "Error: Query must include $task_id parameter for data isolation. Add a WHERE or property filter on task_id."

        # Block access to CONTENT nodes — force use of get_source_code tool
        query_upper = query.upper()
        blocked_patterns = ["CONTENT", "HAS_CONTENT", "CODE_SNIPPET"]
        for pattern in blocked_patterns:
            if pattern in query_upper:
                return (
                    f"Error: Direct access to CONTENT nodes is not allowed through execute_cypher_query. "
                    f"Use the get_source_code tool to fetch source code for entities."
                )

        # Inject LIMIT if not present to prevent unbounded result sets
        if "LIMIT" not in query_upper:
            query = query.rstrip().rstrip(";") + " LIMIT 200"

        # Inject task_id and repo_namespace into parameters
        parameters = parameters or {}
        parameters["task_id"] = task_id
        if repo_namespace:
            parameters["repo_namespace"] = repo_namespace

        if ctx:
            await ctx.info(f"Using task_id: {task_id}")
            if repo_namespace:
                await ctx.info(f"Using repo_namespace: {repo_namespace}")

        results = await db_operations.execute_cypher(query, parameters)

        if not results:
            return "Query executed successfully but returned no results."

        # Filter out CONTENT nodes from results — generic queries like
        # MATCH (n {task_id: $task_id}) RETURN n will return CONTENT nodes
        # even though the query text doesn't mention "CONTENT"
        def is_content_node(record):
            """Check if a record represents a CONTENT node."""
            if isinstance(record, dict):
                for v in record.values():
                    if isinstance(v, dict) and v.get("node_type") == "CONTENT":
                        return True
                    if isinstance(v, str) and v == "CONTENT":
                        return True
                # Check for node_type at top level (for flattened results)
                if record.get("node_type") == "CONTENT":
                    return True
                # Check for labels in raw Neo4j node dicts
                labels = record.get("_labels", record.get("labels", []))
                if isinstance(labels, (list, set)) and "CONTENT" in labels:
                    return True
            return False

        filtered_results = [r for r in results if not is_content_node(r)]
        content_filtered_count = len(results) - len(filtered_results)

        if not filtered_results:
            if content_filtered_count > 0:
                return (
                    f"Query returned {content_filtered_count} CONTENT node(s) which are filtered out. "
                    f"Use the get_source_code tool to fetch source code for entities."
                )
            return "Query executed successfully but returned no results."

        # Truncate large string fields to prevent flooding the LLM context
        MAX_FIELD_CHARS = 2000

        def truncate_record(record):
            """Truncate string values in a record that exceed MAX_FIELD_CHARS."""
            if isinstance(record, dict):
                return {
                    k: (v[:MAX_FIELD_CHARS] + "...[truncated]" if isinstance(v, str) and len(v) > MAX_FIELD_CHARS else v)
                    for k, v in record.items()
                }
            return record

        # Format results as a readable string
        output = f"\nQuery returned {len(filtered_results)} results:\n\n"
        for i, record in enumerate(filtered_results[:200], 1):  # Limit to 200 for readability
            output += f"{i}. {truncate_record(record)}\n"

        if len(filtered_results) > 200:
            output += f"\n... and {len(filtered_results) - 200} more results."

        if content_filtered_count > 0:
            output += f"\n\n({content_filtered_count} CONTENT node(s) filtered out. Use get_source_code to fetch source code.)"

        return output

    except Exception as e:
        logger.error(f"Cypher query failed: {e}")
        return f"Error executing query: {str(e)}\n\nPlease check your Cypher syntax and try again."


# ============================================================================
# Tool: Semantic Code Search
# ============================================================================

async def semantic_code_search_tool(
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

    Qdrant payload fields (from SCHEMA.md):
    - node_id, node_type, name, qualified_name, file_path
    - language, task_id, repo_namespace, text

    Args:
        query_text: Natural language query to search for semantically similar code
        top_k: Number of results to return (default: 5)
        filters: Additional filters like {'node_type': 'FUNCTION'} or {'language': 'python'}

    Returns:
        Formatted string with search results
    """
    try:
        ctx = get_context()
        # Get task_id and repo_namespace from context
        task_id, repo_namespace = get_context_params()

        if ctx:
            if task_id:
                await ctx.info(f"Searching in task: {task_id}")
            if repo_namespace:
                await ctx.info(f"Repository: {repo_namespace}")

        # Generate embedding for query
        query_vector = embedder.embed(query_text)
        if query_vector is None:
            return "Failed to generate embedding for the query text."

        # Prepare filters
        search_filters = filters or {}

        # Perform vector search with task_id for collection selection
        results = db_operations.vector_search(
            query_vector=query_vector.tolist(),
            top_k=top_k,
            filters=search_filters if search_filters else None,
            task_id=task_id,
        )

        if not results:
            return "No similar code found for the query."

        # Format results
        output = f"Found {len(results)} semantically similar code entities:\n\n"

        for i, result in enumerate(results, 1):
            node = result["node"]
            similarity = result["similarity"]

            # Extract information from Qdrant payload (using SCHEMA.md field names)
            node_type = node.get("node_type", "Unknown")
            qualified_name = node.get("qualified_name", "N/A")
            file_path = node.get("file_path", "N/A")
            name = node.get("name", "N/A")

            output += f"{i}. {node_type}: {qualified_name}\n"
            output += f"   Name: {name}\n"
            output += f"   File: {file_path}\n"
            output += f"   Similarity: {similarity:.3f}\n"

            # Display docstring if available (per SCHEMA.md payload fields)
            docstring = node.get("docstring", "")
            if docstring:
                docstring_preview = docstring[:200] + "..." if len(docstring) > 200 else docstring
                output += f"   Docstring: {docstring_preview}\n"

            # Display code_snippet if available (per SCHEMA.md payload fields)
            code_snippet = node.get("code_snippet", "")
            if code_snippet:
                code_preview = code_snippet[:500] + "..." if len(code_snippet) > 500 else code_snippet
                output += f"   Code: {code_preview}\n"
            else:
                # Fallback to text (embedding source) if code_snippet not available
                text = node.get("text", "")
                if text:
                    text_preview = text[:500] + "..." if len(text) > 500 else text
                    output += f"   Code: {text_preview}\n"

            output += "\n"

        return output

    except Exception as e:
        logger.error(f"Vector search failed: {e}")
        return f"Error performing semantic search: {str(e)}"


# ============================================================================
# Tool: Analyze Class
# ============================================================================

async def analyze_class_tool(qualified_name: str) -> str:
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
        qualified_name: Fully qualified name of the class to analyze (e.g., 'module.ClassName')

    Returns:
        Formatted string with class analysis
    """
    try:
        ctx = get_context()
        # Get task_id and repo_namespace from context
        task_id, repo_namespace = get_context_params()

        if ctx:
            if task_id:
                await ctx.info(f"Analyzing class in task: {task_id}")
            if repo_namespace:
                await ctx.info(f"Repository: {repo_namespace}")

        query = """
            MATCH (cls:CLASS {qualified_name: $qualified_name, task_id: $task_id})
            OPTIONAL MATCH (cls)-[:INHERITS]->(parent {task_id: $task_id})
            OPTIONAL MATCH (cls)-[:CONTAINS]->(method:METHOD {task_id: $task_id})
            OPTIONAL MATCH (cls)-[:USES|IMPORTS|INSTANTIATES]->(dep {task_id: $task_id})
            RETURN cls,
                   COLLECT(DISTINCT parent) AS parents,
                   COLLECT(DISTINCT method) AS methods,
                   COLLECT(DISTINCT dep) AS dependencies
        """

        results = await db_operations.execute_cypher(query, {
            "qualified_name": qualified_name,
            "task_id": task_id,
            "repo_namespace": repo_namespace
        })

        if not results:
            return f"Class '{qualified_name}' not found in the graph."

        result = results[0]
        cls = result.get("cls", {})
        parents = result.get("parents", [])
        methods = result.get("methods", [])
        dependencies = result.get("dependencies", [])

        # Format output (using SCHEMA.md property names)
        output = f"## Class Analysis: {cls.get('name', 'Unknown')}\n\n"
        output += f"**Qualified Name**: {cls.get('qualified_name', 'N/A')}\n"
        output += f"**File**: {cls.get('file_path', 'N/A')}\n"
        output += f"**Language**: {cls.get('language', 'N/A')}\n"

        start_line = cls.get("start_line")
        end_line = cls.get("end_line")
        if start_line and end_line:
            output += f"**Location**: Lines {start_line}-{end_line}\n"

        output += "\n"

        # Inheritance
        if parents and any(p for p in parents if p):
            output += "### Inheritance\n"
            for parent in parents:
                if parent:
                    output += f"- Inherits from: {parent.get('qualified_name', 'Unknown')}\n"
            output += "\n"

        # Methods
        if methods and any(m for m in methods if m):
            output += f"### Methods ({len([m for m in methods if m])})\n"
            for method in sorted([m for m in methods if m],
                               key=lambda x: x.get("start_line", 0)):
                output += f"- {method.get('name', 'Unknown')} (line {method.get('start_line', '?')})\n"
            output += "\n"

        # Documentation
        docstring = cls.get("docstring", "")
        if docstring:
            output += "### Documentation\n"
            output += f"{docstring[:500]}{'...' if len(docstring) > 500 else ''}\n\n"
        else:
            output += "### Documentation\n**Warning**: No docstring found.\n\n"

        # Dependencies
        if dependencies and any(d for d in dependencies if d):
            output += f"### Dependencies ({len([d for d in dependencies if d])})\n"
            for dep in [d for d in dependencies if d][:10]:
                output += f"- {dep.get('qualified_name', 'Unknown')}\n"
            if len([d for d in dependencies if d]) > 10:
                output += f"... and {len([d for d in dependencies if d]) - 10} more\n"

        return output

    except Exception as e:
        logger.error(f"Class analysis failed: {e}")
        return f"Error analyzing class: {str(e)}"


# ============================================================================
# Tool: Analyze Function
# ============================================================================

async def analyze_function_tool(qualified_name: str) -> str:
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
        qualified_name: Fully qualified name of the function to analyze (e.g., 'module.function_name')

    Returns:
        Formatted string with function analysis
    """
    try:
        ctx = get_context()
        # Get task_id and repo_namespace from context
        task_id, repo_namespace = get_context_params()

        if ctx:
            if task_id:
                await ctx.info(f"Analyzing function in task: {task_id}")
            if repo_namespace:
                await ctx.info(f"Repository: {repo_namespace}")

        query = """
            MATCH (func {qualified_name: $qualified_name, task_id: $task_id})
            WHERE func:FUNCTION OR func:METHOD
            OPTIONAL MATCH (func)-[:PARAMETER]->(param {task_id: $task_id})
            OPTIONAL MATCH (func)-[:RETURNS]->(return_type {task_id: $task_id})
            OPTIONAL MATCH (func)-[:CALLS]->(callee {task_id: $task_id})
            OPTIONAL MATCH (func)-[:INSTANTIATES]->(instantiated_class {task_id: $task_id})
            OPTIONAL MATCH (caller {task_id: $task_id})-[:CALLS]->(func)
            OPTIONAL MATCH (func)-[:RAISES]->(exc {task_id: $task_id})
            RETURN func,
                   COLLECT(DISTINCT param) AS parameters,
                   COLLECT(DISTINCT callee) AS calls,
                   COLLECT(DISTINCT instantiated_class) AS instantiates,
                   COLLECT(DISTINCT caller) AS called_by,
                   COLLECT(DISTINCT exc) AS exceptions,
                   return_type
        """

        results = await db_operations.execute_cypher(query, {
            "qualified_name": qualified_name,
            "task_id": task_id,
            "repo_namespace": repo_namespace
        })

        if not results:
            return f"Function '{qualified_name}' not found in the graph."

        result = results[0]
        func = result.get("func", {})
        parameters = result.get("parameters", [])
        calls = result.get("calls", [])
        instantiates = result.get("instantiates", [])
        called_by = result.get("called_by", [])
        exceptions = result.get("exceptions", [])
        return_type = result.get("return_type", {})

        # Format output (using SCHEMA.md property names)
        output = f"## Function Analysis: {func.get('name', 'Unknown')}\n\n"
        output += f"**Qualified Name**: {func.get('qualified_name', 'N/A')}\n"
        output += f"**Type**: {func.get('node_type', 'N/A')}\n"
        output += f"**File**: {func.get('file_path', 'N/A')}\n"

        start_line = func.get("start_line")
        end_line = func.get("end_line")
        if start_line and end_line:
            lines = end_line - start_line + 1
            output += f"**Location**: Lines {start_line}-{end_line} ({lines} lines)\n"

        output += "\n"

        # Signature
        if parameters and any(p for p in parameters if p):
            output += "### Parameters\n"
            for param in [p for p in parameters if p]:
                output += f"- {param.get('name', 'Unknown')}\n"
            output += "\n"

        if return_type:
            output += f"### Return Type\n{return_type.get('qualified_name', 'None')}\n\n"

        # Calls
        if calls and any(c for c in calls if c):
            output += f"### Calls ({len([c for c in calls if c])} functions)\n"
            for callee in [c for c in calls if c][:10]:
                output += f"- {callee.get('qualified_name', 'Unknown')}\n"
            if len([c for c in calls if c]) > 10:
                output += f"... and {len([c for c in calls if c]) - 10} more\n"
            output += "\n"

        # Instantiates
        if instantiates and any(i for i in instantiates if i):
            output += f"### Instantiates ({len([i for i in instantiates if i])} classes)\n"
            for cls in [i for i in instantiates if i][:10]:
                output += f"- {cls.get('qualified_name', 'Unknown')}\n"
            if len([i for i in instantiates if i]) > 10:
                output += f"... and {len([i for i in instantiates if i]) - 10} more\n"
            output += "\n"

        # Called by
        if called_by and any(c for c in called_by if c):
            output += f"### Called By ({len([c for c in called_by if c])} callers)\n"
            for caller in [c for c in called_by if c][:10]:
                output += f"- {caller.get('qualified_name', 'Unknown')}\n"
            if len([c for c in called_by if c]) > 10:
                output += f"... and {len([c for c in called_by if c]) - 10} more\n"
            output += "\n"

        # Exceptions
        if exceptions and any(e for e in exceptions if e):
            output += "### Raises\n"
            for exc in [e for e in exceptions if e]:
                output += f"- {exc.get('qualified_name', 'Unknown')}\n"
            output += "\n"

        # Documentation
        docstring = func.get("docstring", "")
        if docstring:
            output += "### Documentation\n"
            output += f"{docstring[:500]}{'...' if len(docstring) > 500 else ''}\n\n"
        else:
            output += "### Documentation\n**Warning**: No docstring found.\n\n"

        # Complexity indicators
        output += "### Complexity Indicators\n"
        if start_line and end_line:
            lines = end_line - start_line + 1
            output += f"- Lines of code: {lines}\n"
        param_count = len([p for p in parameters if p])
        output += f"- Parameters: {param_count}\n"
        call_count = len([c for c in calls if c])
        output += f"- Function calls: {call_count}\n"
        instantiate_count = len([i for i in instantiates if i])
        output += f"- Class instantiations: {instantiate_count}\n"

        return output

    except Exception as e:
        logger.error(f"Function analysis failed: {e}")
        return f"Error analyzing function: {str(e)}"


# ============================================================================
# Tool: Find Dependencies
# ============================================================================

async def find_dependencies_tool(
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
        entity_qualified_name: Qualified name of entity to find dependencies for
        dependency_type: Type of dependencies to find

    Returns:
        Formatted string with dependency analysis
    """
    try:
        ctx = get_context()
        # Get task_id and repo_namespace from context
        task_id, repo_namespace = get_context_params()

        if ctx:
            if task_id:
                await ctx.info(f"Analyzing dependencies in task: {task_id}")
            if repo_namespace:
                await ctx.info(f"Repository: {repo_namespace}")

        if entity_qualified_name:
            # Analyze specific entity
            rel_types = {
                "imports": "IMPORTS",
                "calls": "CALLS",
                "instantiates": "INSTANTIATES",
                "uses": "USES",
                "inherits": "INHERITS",
                "all": "IMPORTS|CALLS|INSTANTIATES|USES|INHERITS"
            }

            rel_pattern = rel_types.get(dependency_type.lower(), "IMPORTS|CALLS|INSTANTIATES|USES|INHERITS")

            query = f"""
                MATCH (entity {{qualified_name: $qualified_name, task_id: $task_id}})
                MATCH (entity)-[r:{rel_pattern}]->(dep {{task_id: $task_id}})
                RETURN type(r) AS relationship_type,
                       dep.node_type AS dep_type,
                       dep.qualified_name AS dep_qualified_name,
                       dep.file_path AS dep_file,
                       COUNT(*) AS count
                ORDER BY relationship_type, count DESC
            """

            results = await db_operations.execute_cypher(query, {
                "qualified_name": entity_qualified_name,
                "task_id": task_id,
                "repo_namespace": repo_namespace
            })

            if not results:
                return f"No dependencies found for '{entity_qualified_name}'."

            output = f"## Dependencies for {entity_qualified_name}\n\n"

            current_type = None
            for result in results:
                rel_type = result.get("relationship_type", "Unknown")
                if rel_type != current_type:
                    current_type = rel_type
                    output += f"### {rel_type}\n"

                output += f"- {result.get('dep_qualified_name', 'Unknown')} "
                output += f"({result.get('dep_type', 'Unknown')})\n"

        else:
            # Analyze task-wide dependencies
            query = """
                MATCH (mod:MODULE {task_id: $task_id})-[:IMPORTS]->(ext:EXTERNAL)
                WITH ext.qualified_name AS package,
                     COUNT(DISTINCT mod) AS modules_using,
                     COLLECT(DISTINCT mod.qualified_name) AS used_by
                RETURN package, modules_using, used_by
                ORDER BY modules_using DESC
                LIMIT 20
            """

            results = await db_operations.execute_cypher(query, {
                "task_id": task_id,
                "repo_namespace": repo_namespace
            })

            if not results:
                return "No external dependencies found in the dataset."

            output = "## Top External Dependencies\n\n"

            for i, result in enumerate(results, 1):
                package = result.get("package", "Unknown")
                count = result.get("modules_using", 0)
                output += f"{i}. **{package}** - used by {count} module(s)\n"

        return output

    except Exception as e:
        logger.error(f"Dependency analysis failed: {e}")
        return f"Error finding dependencies: {str(e)}"


# ============================================================================
# Tool: Code Quality Analysis
# ============================================================================

async def analyze_code_quality_tool(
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
        analysis_type: Type of analysis to perform

    Returns:
        Formatted string with quality analysis
    """
    try:
        ctx = get_context()
        # Get task_id and repo_namespace from context
        task_id, repo_namespace = get_context_params()

        if ctx:
            if task_id:
                await ctx.info(f"Analyzing code quality in task: {task_id}")
            if repo_namespace:
                await ctx.info(f"Repository: {repo_namespace}")

        if analysis_type == "complexity":
            query = """
                MATCH (func:FUNCTION {task_id: $task_id})
                WITH func,
                     (func.end_line - func.start_line + 1) AS lines
                WHERE lines > 50
                RETURN func.qualified_name AS function,
                       func.file_path AS file,
                       func.start_line AS start_line,
                       lines
                ORDER BY lines DESC
                LIMIT 20
            """

            results = await db_operations.execute_cypher(query, {
                "task_id": task_id,
                "repo_namespace": repo_namespace
            })

            output = "## Complexity Analysis - Large Functions\n\n"
            output += "Functions with more than 50 lines (potential refactoring candidates):\n\n"

            for i, result in enumerate(results, 1):
                output += f"{i}. {result.get('function', 'Unknown')}\n"
                output += f"   File: {result.get('file', 'N/A')}\n"
                output += f"   Start Line: {result.get('start_line', 'N/A')}\n"
                output += f"   Lines: {result.get('lines', 0)}\n\n"

            if not results:
                output += "No large functions found. Good job!\n"

        elif analysis_type == "documentation":
            query = """
                MATCH (entity {task_id: $task_id})
                WHERE entity:CLASS OR entity:FUNCTION OR entity:METHOD
                WITH entity.node_type AS type,
                     COUNT(entity) AS total,
                     SUM(CASE WHEN entity.docstring IS NOT NULL AND entity.docstring <> ''
                         THEN 1 ELSE 0 END) AS documented
                RETURN type, total, documented,
                       (documented * 100.0 / total) AS coverage_percent
                ORDER BY coverage_percent ASC
            """

            results = await db_operations.execute_cypher(query, {
                "task_id": task_id,
                "repo_namespace": repo_namespace
            })

            output = "## Documentation Coverage Analysis\n\n"

            for result in results:
                entity_type = result.get("type", "Unknown")
                total = result.get("total", 0)
                documented = result.get("documented", 0)
                coverage = result.get("coverage_percent", 0)

                output += f"### {entity_type}\n"
                output += f"- Total: {total}\n"
                output += f"- Documented: {documented}\n"
                output += f"- Coverage: {coverage:.1f}%\n\n"

        elif analysis_type == "hotspots":
            query = """
                MATCH (caller {task_id: $task_id})-[:CALLS]->(func {task_id: $task_id})
                WITH func, COUNT(caller) AS call_count
                WHERE call_count > 5
                RETURN func.node_type AS type,
                       func.qualified_name AS function,
                       func.file_path AS file,
                       call_count
                ORDER BY call_count DESC
                LIMIT 20
            """

            results = await db_operations.execute_cypher(query, {
                "task_id": task_id,
                "repo_namespace": repo_namespace
            })

            output = "## Code Hotspots - Most Called Functions\n\n"
            output += "Functions called more than 5 times (high coupling, potential risk areas):\n\n"

            for i, result in enumerate(results, 1):
                output += f"{i}. {result.get('function', 'Unknown')}\n"
                output += f"   Type: {result.get('type', 'N/A')}\n"
                output += f"   File: {result.get('file', 'N/A')}\n"
                output += f"   Called by: {result.get('call_count', 0)} functions\n\n"

        else:  # overview
            queries = {
                "classes": "MATCH (c:CLASS {task_id: $task_id}) RETURN COUNT(c) AS count",
                "functions": "MATCH (f:FUNCTION {task_id: $task_id}) RETURN COUNT(f) AS count",
                "methods": "MATCH (m:METHOD {task_id: $task_id}) RETURN COUNT(m) AS count",
                "files": "MATCH (f:FILE {task_id: $task_id}) RETURN COUNT(f) AS count",
            }

            stats = {}
            for name, query in queries.items():
                result = await db_operations.execute_cypher(query, {
                    "task_id": task_id,
                    "repo_namespace": repo_namespace
                })
                stats[name] = result[0].get("count", 0) if result else 0

            output = "## Code Quality Overview\n\n"
            output += f"- **Files**: {stats.get('files', 0)}\n"
            output += f"- **Classes**: {stats.get('classes', 0)}\n"
            output += f"- **Functions**: {stats.get('functions', 0)}\n"
            output += f"- **Methods**: {stats.get('methods', 0)}\n\n"

            output += "Run specific analysis types for detailed insights:\n"
            output += "- 'complexity': Find complex functions\n"
            output += "- 'documentation': Check documentation coverage\n"
            output += "- 'hotspots': Identify most-called functions\n"

        return output

    except Exception as e:
        logger.error(f"Code quality analysis failed: {e}")
        return f"Error analyzing code quality: {str(e)}"


# ============================================================================
# Tool: Get Source Code
# ============================================================================

async def get_source_code_tool(
    entity_name: str,
    entity_type: Optional[str] = None,
    file_path: Optional[str] = None,
) -> str:
    """
    Fetch the full source code for a code entity (class, function, method, etc.).

    This is the preferred way to get source code. It handles the HAS_CONTENT
    relationship internally so the caller doesn't need to write Cypher.

    Args:
        entity_name: Name or qualified name of the entity
        entity_type: Optional filter by type (CLASS, FUNCTION, METHOD, etc.)
        file_path: Optional filter by file path (substring match)

    Returns:
        Formatted string with entity metadata and full source code
    """
    try:
        task_id, repo_namespace = get_context_params()

        if not task_id:
            return "Error: task_id is required. Ensure X-Task-Id header is set."

        parameters: Dict[str, Any] = {
            "task_id": task_id,
            "entity_name": entity_name,
        }

        # Build WHERE clauses dynamically
        where_clauses = [
            "(entity.name = $entity_name OR entity.qualified_name = $entity_name OR entity.name CONTAINS $entity_name)"
        ]

        # Always exclude non-code entities — this tool is for code entities
        # (functions, classes, methods). Use get_file_structure for file-level info.
        excluded_types = ['FILE', 'MODULE', 'REPOSITORY', 'EXTERNAL', 'VECTOR', 'CONTENT']
        where_clauses.append("NOT entity.node_type IN ['FILE', 'MODULE', 'REPOSITORY', 'EXTERNAL', 'VECTOR', 'CONTENT']")

        if entity_type and entity_type.upper() not in excluded_types:
            where_clauses.append("entity.node_type = $entity_type")
            parameters["entity_type"] = entity_type.upper()

        if file_path:
            where_clauses.append("entity.file_path CONTAINS $file_path")
            parameters["file_path"] = file_path

        where_str = " AND ".join(where_clauses)

        # Limit to 5 results to avoid flooding the LLM context with source code
        query = f"""
            MATCH (entity {{task_id: $task_id}})
            WHERE {where_str}
            OPTIONAL MATCH (entity)-[:HAS_CONTENT]->(content:CONTENT)
            RETURN entity.name AS name,
                   entity.qualified_name AS qualified_name,
                   entity.node_type AS node_type,
                   entity.file_path AS file_path,
                   entity.start_line AS start_line,
                   entity.end_line AS end_line,
                   entity.language AS language,
                   entity.docstring AS docstring,
                   coalesce(content.code_snippet, entity.code_snippet) AS source_code,
                   content.docstring AS content_docstring
            ORDER BY entity.file_path, entity.start_line
            LIMIT 5
        """

        results = await db_operations.execute_cypher(query, parameters)

        if not results:
            return f"No entity found matching '{entity_name}'." + (
                f" (filtered by type={entity_type})" if entity_type else ""
            ) + (
                f" (filtered by file={file_path})" if file_path else ""
            )

        output = f"Found {len(results)} match(es) for '{entity_name}':\n\n"

        # Cap source code per entity to prevent flooding LLM context
        MAX_SOURCE_CHARS = 10000

        for i, record in enumerate(results, 1):
            name = record.get("name", "Unknown")
            qn = record.get("qualified_name", "N/A")
            ntype = record.get("node_type", "Unknown")
            fpath = record.get("file_path", "N/A")
            start = record.get("start_line", "?")
            end = record.get("end_line", "?")
            lang = record.get("language", "")
            source = record.get("source_code", "")
            docstring = record.get("content_docstring") or record.get("docstring", "")

            output += f"--- {i}. {ntype}: {qn} ---\n"
            output += f"File: {fpath}:{start}-{end}\n"
            if lang:
                output += f"Language: {lang}\n"
            if docstring:
                output += f"Docstring: {docstring}\n"
            output += "\n"

            if source:
                if len(source) > MAX_SOURCE_CHARS:
                    source = source[:MAX_SOURCE_CHARS]
                    output += f"```{lang or ''}\n{source}\n```\n(Source truncated at {MAX_SOURCE_CHARS} chars. Use search_entities + file_path filter to narrow results.)\n\n"
                else:
                    output += f"```{lang or ''}\n{source}\n```\n\n"
            else:
                output += "(No source code available for this entity)\n\n"

        return output

    except Exception as e:
        logger.error(f"Get source code failed: {e}")
        return f"Error fetching source code: {str(e)}"


# ============================================================================
# Tool: Search Entities
# ============================================================================

async def search_entities_tool(
    name: Optional[str] = None,
    entity_type: Optional[str] = None,
    file_path: Optional[str] = None,
    limit: int = 20,
) -> str:
    """
    Search for code entities by name, type, or file.

    Args:
        name: Entity name to search for (substring match, case-insensitive)
        entity_type: Filter by type (CLASS, FUNCTION, METHOD, FILE, MODULE, etc.)
        file_path: Filter by file path (substring match)
        limit: Max results to return (default: 20)

    Returns:
        Formatted string with matching entities
    """
    try:
        task_id, repo_namespace = get_context_params()

        if not task_id:
            return "Error: task_id is required. Ensure X-Task-Id header is set."

        if not name and not entity_type and not file_path:
            return "Error: At least one filter (name, entity_type, or file_path) must be provided."

        parameters: Dict[str, Any] = {
            "task_id": task_id,
            "limit": min(limit, 50),
        }

        where_clauses = []
        if name:
            where_clauses.append("toLower(entity.name) CONTAINS toLower($name)")
            parameters["name"] = name
        if entity_type:
            where_clauses.append("entity.node_type = $entity_type")
            parameters["entity_type"] = entity_type.upper()
        if file_path:
            where_clauses.append("entity.file_path CONTAINS $file_path")
            parameters["file_path"] = file_path

        where_str = " AND ".join(where_clauses) if where_clauses else "true"

        query = f""" 
            MATCH (entity {{task_id: $task_id}})
            WHERE {where_str}
            RETURN entity.name AS name,
                   entity.qualified_name AS qualified_name,
                   entity.node_type AS node_type,
                   entity.file_path AS file_path,
                   entity.start_line AS start_line,
                   entity.end_line AS end_line,
                   entity.docstring AS docstring
            ORDER BY entity.file_path, entity.start_line
            LIMIT $limit
        """

        results = await db_operations.execute_cypher(query, parameters)

        if not results:
            filters_desc = []
            if name:
                filters_desc.append(f"name='{name}'")
            if entity_type:
                filters_desc.append(f"type={entity_type}")
            if file_path:
                filters_desc.append(f"file='{file_path}'")
            return f"No entities found matching {', '.join(filters_desc)}."

        output = f"Found {len(results)} entities:\n\n"

        for i, record in enumerate(results, 1):
            name_val = record.get("name", "Unknown")
            qn = record.get("qualified_name", "N/A")
            ntype = record.get("node_type", "Unknown")
            fpath = record.get("file_path", "N/A")
            start = record.get("start_line", "?")
            end = record.get("end_line", "?")
            docstring = record.get("docstring", "")

            output += f"{i}. [{ntype}] {qn}\n"
            output += f"   File: {fpath}:{start}-{end}\n"
            if docstring:
                doc_preview = docstring[:150] + "..." if len(docstring) > 150 else docstring
                output += f"   Doc: {doc_preview}\n"
            output += "\n"

        return output

    except Exception as e:
        logger.error(f"Search entities failed: {e}")
        return f"Error searching entities: {str(e)}"


# ============================================================================
# Tool: Trace Call Chain
# ============================================================================

async def trace_call_chain_tool(
    qualified_name: str,
    direction: str = "outgoing",
    depth: int = 1,
) -> str:
    """
    Trace function/method call relationships.

    Args:
        qualified_name: Qualified name of the function/method
        direction: 'outgoing' (what it calls) or 'incoming' (what calls it)
        depth: How many hops to trace (1-5, default: 1)

    Returns:
        Formatted string with call chain results
    """
    try:
        task_id, repo_namespace = get_context_params()

        if not task_id:
            return "Error: task_id is required. Ensure X-Task-Id header is set."

        depth = max(1, min(depth, 5))

        parameters: Dict[str, Any] = {
            "task_id": task_id,
            "qualified_name": qualified_name,
        }

        if direction.lower() == "incoming":
            query = f"""
                MATCH (caller {{task_id: $task_id}})-[:CALLS*1..{depth}]->(target {{task_id: $task_id, qualified_name: $qualified_name}})
                RETURN DISTINCT caller.qualified_name AS qualified_name,
                       caller.node_type AS node_type,
                       caller.file_path AS file_path,
                       caller.start_line AS start_line
                ORDER BY caller.file_path, caller.start_line
                LIMIT 50
            """
            direction_label = "Called by"
        else:
            query = f"""
                MATCH (source {{task_id: $task_id, qualified_name: $qualified_name}})-[:CALLS*1..{depth}]->(callee {{task_id: $task_id}})
                RETURN DISTINCT callee.qualified_name AS qualified_name,
                       callee.node_type AS node_type,
                       callee.file_path AS file_path,
                       callee.start_line AS start_line
                ORDER BY callee.file_path, callee.start_line
                LIMIT 50
            """
            direction_label = "Calls"

        results = await db_operations.execute_cypher(query, parameters)

        if not results:
            return f"No {'callers of' if direction.lower() == 'incoming' else 'callees from'} '{qualified_name}' found (depth={depth})."

        output = f"## {direction_label}: {qualified_name} (depth={depth})\n\n"
        output += f"Found {len(results)} result(s):\n\n"

        for i, record in enumerate(results[:50], 1):
            qn = record.get("qualified_name", "Unknown")
            ntype = record.get("node_type", "Unknown")
            fpath = record.get("file_path", "N/A")
            start = record.get("start_line", "?")

            output += f"{i}. [{ntype}] {qn}\n"
            output += f"   File: {fpath}:{start}\n\n"

        if len(results) > 50:
            output += f"... and {len(results) - 50} more. Try reducing depth.\n"

        return output

    except Exception as e:
        logger.error(f"Trace call chain failed: {e}")
        return f"Error tracing call chain: {str(e)}"


# ============================================================================
# Tool: Get File Structure
# ============================================================================

async def get_file_structure_tool(
    file_path: Optional[str] = None,
) -> str:
    """
    List all entities in a specific file, or list all indexed files.

    Args:
        file_path: File path to inspect. If omitted, lists all indexed files.

    Returns:
        Formatted string with file structure or file listing
    """
    try:
        task_id, repo_namespace = get_context_params()

        if not task_id:
            return "Error: task_id is required. Ensure X-Task-Id header is set."

        parameters: Dict[str, Any] = {"task_id": task_id}

        if file_path:
            parameters["file_path"] = file_path
            query = """
                MATCH (entity {task_id: $task_id})
                WHERE entity.file_path CONTAINS $file_path
                  AND entity.node_type IN ['CLASS', 'FUNCTION', 'METHOD', 'VARIABLE', 'CONSTANT', 'INTERFACE', 'ENUM', 'PROPERTY', 'TYPE_ALIAS']
                RETURN entity.node_type AS node_type,
                       entity.name AS name,
                       entity.qualified_name AS qualified_name,
                       entity.start_line AS start_line,
                       entity.end_line AS end_line,
                       entity.docstring AS docstring
                ORDER BY entity.start_line
                LIMIT 100
            """

            results = await db_operations.execute_cypher(query, parameters)

            if not results:
                return f"No entities found in file matching '{file_path}'."

            output = f"## Structure of {file_path}\n\n"
            output += f"Found {len(results)} entities"
            if len(results) == 100:
                output += " (showing first 100)"
            output += ":\n\n"

            for i, record in enumerate(results, 1):
                ntype = record.get("node_type", "Unknown")
                name = record.get("name", "Unknown")
                qn = record.get("qualified_name", "")
                start = record.get("start_line", "?")
                end = record.get("end_line", "?")
                docstring = record.get("docstring", "")

                output += f"{i}. [{ntype}] {name} (lines {start}-{end})\n"
                if qn and qn != name:
                    output += f"   Qualified: {qn}\n"
                if docstring:
                    doc_preview = docstring[:100] + "..." if len(docstring) > 100 else docstring
                    output += f"   Doc: {doc_preview}\n"
                output += "\n"

        else:
            query = """
                MATCH (f:FILE {task_id: $task_id})
                RETURN f.file_path AS file_path, f.language AS language
                ORDER BY f.file_path
                LIMIT 200
            """

            results = await db_operations.execute_cypher(query, parameters)

            if not results:
                return "No indexed files found for this task."

            output = f"## Indexed Files ({len(results)} files"
            if len(results) == 200:
                output += ", showing first 200"
            output += ")\n\n"

            for i, record in enumerate(results, 1):
                fpath = record.get("file_path", "Unknown")
                lang = record.get("language", "")
                output += f"{i}. {fpath}"
                if lang:
                    output += f" ({lang})"
                output += "\n"

        return output

    except Exception as e:
        logger.error(f"Get file structure failed: {e}")
        return f"Error getting file structure: {str(e)}"
