"""
FastMCP tools for code analysis.

Ported from langchain-based-tools/tools/
All tools reimplemented using FastMCP decorators instead of LangChain.

All tools automatically retrieve repo_namespace from context state, which is
set by the RepoNamespaceMiddleware from the X-Repo-Namespace HTTP header.
"""

import logging
from typing import Any, Dict, Optional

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


def get_repo_namespace_from_context() -> Optional[str]:
    """
    Get repo_namespace from context state.
    
    The repo_namespace is automatically extracted from the X-Repo-Namespace
    HTTP header by the RepoNamespaceMiddleware and stored in context state.
    
    Args:
        ctx: FastMCP context
        
    Returns:
        The repo_namespace value or None if not set
    """
    ctx = get_context()
    return ctx.get_state("repo_namespace")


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
    
    The repo_namespace is automatically injected into the parameters from the
    X-Repo-Namespace header. Your query should use $repo_namespace parameter.
    
    IMPORTANT: Always include repo_namespace filter in your WHERE clause using
    the $repo_namespace parameter. The actual value will be injected automatically.
    
    Examples:
    - "MATCH (c:CLASS) WHERE c.repo_namespace = $repo_namespace RETURN c.name LIMIT 10"
    - "MATCH (a)-[b]-(c) WHERE a.repo_namespace = $repo_namespace OR c.repo_namespace = $repo_namespace RETURN a, b, c"
    - "MATCH (f:FUNCTION)-[:CALLS]->(callee) WHERE f.repo_namespace = $repo_namespace AND f.qname = $qname RETURN callee"
    
    Args:
        query: A valid Cypher query using $repo_namespace parameter
        parameters: Optional parameters for the Cypher query (repo_namespace auto-added)
    
    Returns:
        Formatted string with query results
    """
    try:
        ctx = get_context()
        repo_namespace = get_repo_namespace_from_context()
        
        # Inject repo_namespace into parameters
        parameters = parameters or {}
        if repo_namespace:
            parameters["repo_namespace"] = repo_namespace
            if ctx:
                await ctx.info(f"Using repo_namespace: {repo_namespace}")
        
        results = await db_operations.execute_cypher(query, parameters)
        
        if not results:
            return "Query executed successfully but returned no results."
        
        # Format results as a readable string
        output = f"\nQuery returned {len(results)} results:\n\n"
        for i, record in enumerate(results[:200], 1):  # Limit to 200 for readability
            output += f"{i}. {record}\n"
        
        if len(results) > 200:
            output += f"\n... and {len(results) - 200} more results."
        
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
    The repo_namespace is automatically extracted from the X-Repo-Namespace header.
    
    Args:
        query_text: Natural language query to search for semantically similar code
        top_k: Number of results to return (default: 5)
        filters: Additional filters like {'kind': 'Function'} or {'language': 'python'}
        ctx: FastMCP context (automatically injected)
    
    Returns:
        Formatted string with search results
    """
    try:
        ctx = get_context()
        # Get repo_namespace from context
        repo_namespace = get_repo_namespace_from_context() if ctx else None
        if repo_namespace and ctx:
            await ctx.info(f"Searching in repository: {repo_namespace}")
        
        # Generate embedding for query
        query_vector = embedder.embed(query_text)
        if query_vector is None:
            return "Failed to generate embedding for the query text."
        
        # Prepare filters (exclude repo_namespace from filters since it's used for collection selection)
        search_filters = filters or {}
        
        # Perform vector search with repo_namespace for collection selection
        results = db_operations.vector_search(
            query_vector=query_vector.tolist(),
            top_k=top_k,
            filters=search_filters if search_filters else None,
            repo_namespace=repo_namespace,
        )
        
        if not results:
            return "No similar code found for the query."
        
        # Format results
        output = f"Found {len(results)} semantically similar code entities:\n\n"
        
        for i, result in enumerate(results, 1):
            node = result["node"]
            similarity = result["similarity"]
            
            # Extract information from Qdrant payload
            owner_kind = node.get("owner_kind", "Unknown")
            owner_qname = node.get("owner_qname", "N/A")
            file_path = node.get("file", "N/A")
            
            output += f"{i}. {owner_kind}: {owner_qname}\n"
            output += f"   File: {file_path}\n"
            output += f"   Similarity: {similarity:.3f}\n"
            
            # Display code snippet if available
            code = node.get("code", "")
            if code:
                code_preview = code[:200] + "..." if len(code) > 200 else code
                output += f"   Code Preview: {code_preview}\n"
            
            # Display docstring if available
            docstring = node.get("docstring", "")
            if docstring:
                doc_preview = docstring[:200] + "..." if len(docstring) > 200 else docstring
                output += f"   Doc: {doc_preview}\n"
            
            output += "\n"
        
        return output
        
    except Exception as e:
        logger.error(f"Vector search failed: {e}")
        return f"Error performing semantic search: {str(e)}"


# ============================================================================
# Tool: Analyze Class
# ============================================================================

async def analyze_class_tool(qname: str) -> str:
    """
    Analyze a specific class in detail.
    
    Provides comprehensive information about:
    - Class metadata (name, file, location)
    - Methods and their signatures
    - Inheritance hierarchy
    - Dependencies (imports, uses, instantiations)
    - Decorators and annotations
    - Documentation status
    
    The repo_namespace is automatically extracted from the X-Repo-Namespace header.
    
    Args:
        qname: Fully qualified name of the class to analyze
        ctx: FastMCP context (automatically injected)
    
    Returns:
        Formatted string with class analysis
    """
    try:
        ctx = get_context()
        # Get repo_namespace from context
        repo_namespace = get_repo_namespace_from_context() if ctx else None
        if repo_namespace and ctx:
            await ctx.info(f"Analyzing class in repository: {repo_namespace}")
        
        query = """
            MATCH (cls:CLASS {qname: $qname})
            WHERE $repo_namespace IS NULL OR cls.repo_namespace = $repo_namespace
            OPTIONAL MATCH (cls)-[:INHERITS]->(parent)
            OPTIONAL MATCH (method:METHOD)-[:MEMBER_OF]->(cls)
            OPTIONAL MATCH (cls)-[:USES|IMPORTS|INSTANTIATES]->(dep)
            OPTIONAL MATCH (cls)-[:HAS_CONTENT]->(content)
            RETURN cls, 
                   COLLECT(DISTINCT parent) AS parents,
                   COLLECT(DISTINCT method) AS methods,
                   COLLECT(DISTINCT dep) AS dependencies,
                   content
        """
        
        results = await db_operations.execute_cypher(query, {
            "qname": qname,
            "repo_namespace": repo_namespace
        })
        
        if not results:
            return f"Class '{qname}' not found in the graph."
        
        result = results[0]
        cls = result.get("cls", {})
        parents = result.get("parents", [])
        methods = result.get("methods", [])
        dependencies = result.get("dependencies", [])
        content = result.get("content", {})
        
        # Format output
        output = f"## Class Analysis: {cls.get('name', 'Unknown')}\n\n"
        output += f"**Qualified Name**: {cls.get('qname', 'N/A')}\n"
        output += f"**File**: {cls.get('file', 'N/A')}\n"
        output += f"**Language**: {cls.get('language', 'N/A')}\n"
        
        span = cls.get("span")
        if span:
            output += f"**Location**: Lines {span.get('start_line')}-{span.get('end_line')}\n"
        
        output += "\n"
        
        # Inheritance
        if parents and any(p for p in parents if p):
            output += "### Inheritance\n"
            for parent in parents:
                if parent:
                    output += f"- Inherits from: {parent.get('qname', 'Unknown')}\n"
            output += "\n"
        
        # Methods
        if methods and any(m for m in methods if m):
            output += f"### Methods ({len([m for m in methods if m])})\n"
            for method in sorted([m for m in methods if m], 
                               key=lambda x: x.get("span", {}).get("start_line", 0)):
                method_span = method.get("span", {})
                output += f"- {method.get('name', 'Unknown')} (line {method_span.get('start_line', '?')})\n"
            output += "\n"
        
        # Documentation
        docstring = content.get("docstring", "") if content else ""
        if docstring:
            output += "### Documentation\n"
            output += f"{docstring[:500]}{'...' if len(docstring) > 500 else ''}\n\n"
        else:
            output += "### Documentation\n**Warning**: No docstring found.\n\n"
        
        # Dependencies
        if dependencies and any(d for d in dependencies if d):
            output += f"### Dependencies ({len([d for d in dependencies if d])})\n"
            for dep in [d for d in dependencies if d][:10]:
                output += f"- {dep.get('qname', 'Unknown')}\n"
            if len([d for d in dependencies if d]) > 10:
                output += f"... and {len([d for d in dependencies if d]) - 10} more\n"
        
        return output
        
    except Exception as e:
        logger.error(f"Class analysis failed: {e}")
        return f"Error analyzing class: {str(e)}"


# ============================================================================
# Tool: Analyze Function
# ============================================================================

async def analyze_function_tool(qname: str) -> str:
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
    
    The repo_namespace is automatically extracted from the X-Repo-Namespace header.
    
    Args:
        qname: Fully qualified name of the function to analyze
        ctx: FastMCP context (automatically injected)
    
    Returns:
        Formatted string with function analysis
    """
    try:
        ctx = get_context()
        # Get repo_namespace from context
        repo_namespace = get_repo_namespace_from_context() if ctx else None
        if repo_namespace and ctx:
            await ctx.info(f"Analyzing function in repository: {repo_namespace}")
        
        query = """
            MATCH (func {qname: $qname})
            WHERE (func:FUNCTION OR func:METHOD)
              AND ($repo_namespace IS NULL OR func.repo_namespace = $repo_namespace)
            OPTIONAL MATCH (func)-[:PARAMETER]->(param)
            OPTIONAL MATCH (func)-[:ANNOTATED_WITH {annotation_type: 'parameter'}]->(param_type)
            OPTIONAL MATCH (func)-[:RETURNS]->(return_type)
            OPTIONAL MATCH (func)-[:CALLS]->(callee)
            OPTIONAL MATCH (func)-[:INSTANTIATES]->(instantiated_class)
            OPTIONAL MATCH (caller)-[:CALLS]->(func)
            OPTIONAL MATCH (func)-[:RAISES]->(exc)
            OPTIONAL MATCH (func)-[:HAS_CONTENT]->(content)
            RETURN func,
                   COLLECT(DISTINCT param) AS parameters,
                   COLLECT(DISTINCT callee) AS calls,
                   COLLECT(DISTINCT instantiated_class) AS instantiates,
                   COLLECT(DISTINCT caller) AS called_by,
                   COLLECT(DISTINCT exc) AS exceptions,
                   return_type,
                   content
        """
        
        results = await db_operations.execute_cypher(query, {
            "qname": qname,
            "repo_namespace": repo_namespace
        })
        
        if not results:
            return f"Function '{qname}' not found in the graph."
        
        result = results[0]
        func = result.get("func", {})
        parameters = result.get("parameters", [])
        calls = result.get("calls", [])
        instantiates = result.get("instantiates", [])
        called_by = result.get("called_by", [])
        exceptions = result.get("exceptions", [])
        return_type = result.get("return_type", {})
        content = result.get("content", {})
        
        # Format output
        output = f"## Function Analysis: {func.get('name', 'Unknown')}\n\n"
        output += f"**Qualified Name**: {func.get('qname', 'N/A')}\n"
        output += f"**Kind**: {func.get('kind', 'N/A')}\n"
        output += f"**File**: {func.get('file', 'N/A')}\n"
        
        span = func.get("span")
        if span:
            lines = span.get('end_line', 0) - span.get('start_line', 0) + 1
            output += f"**Location**: Lines {span.get('start_line')}-{span.get('end_line')} ({lines} lines)\n"
        
        output += "\n"
        
        # Signature
        if parameters and any(p for p in parameters if p):
            output += "### Parameters\n"
            for param in [p for p in parameters if p]:
                output += f"- {param.get('name', 'Unknown')}\n"
            output += "\n"
        
        if return_type:
            output += f"### Return Type\n{return_type.get('qname', 'None')}\n\n"
        
        # Calls
        if calls and any(c for c in calls if c):
            output += f"### Calls ({len([c for c in calls if c])} functions)\n"
            for callee in [c for c in calls if c][:10]:
                output += f"- {callee.get('qname', 'Unknown')}\n"
            if len([c for c in calls if c]) > 10:
                output += f"... and {len([c for c in calls if c]) - 10} more\n"
            output += "\n"
        
        # Instantiates
        if instantiates and any(i for i in instantiates if i):
            output += f"### Instantiates ({len([i for i in instantiates if i])} classes)\n"
            for cls in [i for i in instantiates if i][:10]:
                output += f"- {cls.get('qname', 'Unknown')}\n"
            if len([i for i in instantiates if i]) > 10:
                output += f"... and {len([i for i in instantiates if i]) - 10} more\n"
            output += "\n"
        
        # Called by
        if called_by and any(c for c in called_by if c):
            output += f"### Called By ({len([c for c in called_by if c])} callers)\n"
            for caller in [c for c in called_by if c][:10]:
                output += f"- {caller.get('qname', 'Unknown')}\n"
            if len([c for c in called_by if c]) > 10:
                output += f"... and {len([c for c in called_by if c]) - 10} more\n"
            output += "\n"
        
        # Exceptions
        if exceptions and any(e for e in exceptions if e):
            output += "### Raises\n"
            for exc in [e for e in exceptions if e]:
                output += f"- {exc.get('qname', 'Unknown')}\n"
            output += "\n"
        
        # Documentation
        docstring = content.get("docstring", "") if content else ""
        if docstring:
            output += "### Documentation\n"
            output += f"{docstring[:500]}{'...' if len(docstring) > 500 else ''}\n\n"
        else:
            output += "### Documentation\n**Warning**: No docstring found.\n\n"
        
        # Complexity indicators
        output += "### Complexity Indicators\n"
        if span:
            lines = span.get('end_line', 0) - span.get('start_line', 0) + 1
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
    entity_qname: Optional[str] = None,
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
    
    If no entity_qname is provided, analyzes all dependencies in the repository.
    The repo_namespace is automatically extracted from the X-Repo-Namespace header.
    
    Args:
        entity_qname: Qualified name of entity to find dependencies for
        dependency_type: Type of dependencies to find
        ctx: FastMCP context (automatically injected)
    
    Returns:
        Formatted string with dependency analysis
    """
    try:
        ctx = get_context()
        # Get repo_namespace from context
        repo_namespace = get_repo_namespace_from_context() if ctx else None
        if repo_namespace and ctx:
            await ctx.info(f"Analyzing dependencies in repository: {repo_namespace}")
        
        if entity_qname:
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
                MATCH (entity {{qname: $qname}})
                WHERE $repo_namespace IS NULL OR entity.repo_namespace = $repo_namespace
                MATCH (entity)-[r:{rel_pattern}]->(dep)
                RETURN type(r) AS relationship_type, 
                       dep.kind AS dep_kind,
                       dep.qname AS dep_qname,
                       dep.file AS dep_file,
                       COUNT(*) AS count
                ORDER BY relationship_type, count DESC
            """
            
            results = await db_operations.execute_cypher(query, {
                "qname": entity_qname,
                "repo_namespace": repo_namespace
            })
            
            if not results:
                return f"No dependencies found for '{entity_qname}'."
            
            output = f"## Dependencies for {entity_qname}\n\n"
            
            current_type = None
            for result in results:
                rel_type = result.get("relationship_type", "Unknown")
                if rel_type != current_type:
                    current_type = rel_type
                    output += f"### {rel_type}\n"
                
                output += f"- {result.get('dep_qname', 'Unknown')} "
                output += f"({result.get('dep_kind', 'Unknown')})\n"
            
        else:
            # Analyze repository-wide dependencies
            query = """
                MATCH (mod:MODULE)-[:IMPORTS]->(ext:EXTERNAL)
                WHERE $repo_namespace IS NULL OR mod.repo_namespace = $repo_namespace
                WITH ext.qname AS package,
                     COUNT(DISTINCT mod) AS modules_using,
                     COLLECT(DISTINCT mod.qname) AS used_by
                RETURN package, modules_using, used_by
                ORDER BY modules_using DESC
                LIMIT 20
            """
            
            results = await db_operations.execute_cypher(query, {
                "repo_namespace": repo_namespace
            })
            
            if not results:
                return "No external dependencies found in the repository."
            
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
    
    The repo_namespace is automatically extracted from the X-Repo-Namespace header.
    
    Args:
        analysis_type: Type of analysis to perform
        ctx: FastMCP context (automatically injected)
    
    Returns:
        Formatted string with quality analysis
    """
    try:
        ctx = get_context()
        # Get repo_namespace from context
        repo_namespace = get_repo_namespace_from_context() if ctx else None
        if repo_namespace and ctx:
            await ctx.info(f"Analyzing code quality in repository: {repo_namespace}")
        
        if analysis_type == "complexity":
            query = """
                MATCH (func:FUNCTION)
                WHERE $repo_namespace IS NULL OR func.repo_namespace = $repo_namespace
                WITH func,
                     (func.span.end_line - func.span.start_line + 1) AS lines
                WHERE lines > 50
                RETURN func.qname AS function,
                       func.file AS file,
                       lines
                ORDER BY lines DESC
                LIMIT 20
            """
            
            results = await db_operations.execute_cypher(query, {"repo_namespace": repo_namespace})
            
            output = "## Complexity Analysis - Large Functions\n\n"
            output += "Functions with more than 50 lines (potential refactoring candidates):\n\n"
            
            for i, result in enumerate(results, 1):
                output += f"{i}. {result.get('function', 'Unknown')}\n"
                output += f"   File: {result.get('file', 'N/A')}\n"
                output += f"   Lines: {result.get('lines', 0)}\n\n"
            
            if not results:
                output += "✅ No large functions found. Good job!\n"
        
        elif analysis_type == "documentation":
            query = """
                MATCH (entity)-[:HAS_CONTENT]->(content:CONTENT)
                WHERE $repo_namespace IS NULL OR entity.repo_namespace = $repo_namespace
                WITH entity.kind AS kind,
                     COUNT(entity) AS total,
                     SUM(CASE WHEN content.docstring IS NOT NULL AND content.docstring <> '' 
                         THEN 1 ELSE 0 END) AS documented
                RETURN kind, total, documented,
                       (documented * 100.0 / total) AS coverage_percent
                ORDER BY coverage_percent ASC
            """
            
            results = await db_operations.execute_cypher(query, {"repo_namespace": repo_namespace})
            
            output = "## Documentation Coverage Analysis\n\n"
            
            for result in results:
                kind = result.get("kind", "Unknown")
                total = result.get("total", 0)
                documented = result.get("documented", 0)
                coverage = result.get("coverage_percent", 0)
                
                output += f"### {kind}\n"
                output += f"- Total: {total}\n"
                output += f"- Documented: {documented}\n"
                output += f"- Coverage: {coverage:.1f}%\n\n"
        
        elif analysis_type == "hotspots":
            query = """
                MATCH (caller)-[:CALLS]->(func)
                WHERE $repo_namespace IS NULL OR func.repo_namespace = $repo_namespace
                WITH func, COUNT(caller) AS call_count
                WHERE call_count > 5
                RETURN func.kind AS kind,
                       func.qname AS function,
                       func.file AS file,
                       call_count
                ORDER BY call_count DESC
                LIMIT 20
            """
            
            results = await db_operations.execute_cypher(query, {"repo_namespace": repo_namespace})
            
            output = "## Code Hotspots - Most Called Functions\n\n"
            output += "Functions called more than 5 times (high coupling, potential risk areas):\n\n"
            
            for i, result in enumerate(results, 1):
                output += f"{i}. {result.get('function', 'Unknown')}\n"
                output += f"   File: {result.get('file', 'N/A')}\n"
                output += f"   Called by: {result.get('call_count', 0)} functions\n\n"
        
        else:  # overview
            queries = {
                "classes": "MATCH (c:CLASS) WHERE $repo_namespace IS NULL OR c.repo_namespace = $repo_namespace RETURN COUNT(c) AS count",
                "functions": "MATCH (f:FUNCTION) WHERE $repo_namespace IS NULL OR f.repo_namespace = $repo_namespace RETURN COUNT(f) AS count",
                "methods": "MATCH (m:METHOD) WHERE $repo_namespace IS NULL OR m.repo_namespace = $repo_namespace RETURN COUNT(m) AS count",
                "files": "MATCH (f:FILE) WHERE $repo_namespace IS NULL OR f.repo_namespace = $repo_namespace RETURN COUNT(f) AS count",
            }
            
            stats = {}
            for name, query in queries.items():
                result = await db_operations.execute_cypher(query, {"repo_namespace": repo_namespace})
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
