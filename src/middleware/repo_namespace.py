"""
Middleware to extract and store repo_namespace from HTTP headers.

This middleware ensures that the repo_namespace is always available in the context
state for all tools, eliminating the need to pass it as a parameter.
"""

import logging
from typing import Optional

from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.server.dependencies import get_http_headers


logger = logging.getLogger(__name__)


class RepoNamespaceMiddleware(Middleware):
    """
    Extract repo_namespace from HTTP headers and store it in context state.
    
    This middleware looks for the 'X-Repo-Namespace' or 'x-repo-namespace' header
    in incoming HTTP requests and stores the value in the context state, making it
    accessible to all tools without requiring it as a parameter.
    
    Example HTTP request:
        POST /tools/call
        Content-Type: application/json
        X-Repo-Namespace: https://github.com/myorg/myrepo
        
        {"name": "semantic_code_search", "arguments": {"query_text": "authentication"}}
    """
    
    HEADER_NAMES = ["x-repo-namespace", "X-Repo-Namespace", "x_repo_namespace"]
    STATE_KEY = "repo_namespace"
    
    async def on_request(self, context: MiddlewareContext, call_next):
        """
        Extract repo_namespace from headers and store in context state.
        
        Args:
            context: Middleware context containing request information
            call_next: Function to call the next middleware in the chain
            
        Returns:
            Result from the next middleware/handler
        """
        repo_namespace = self._extract_repo_namespace()
        
        # Store in context state if available
        if context.fastmcp_context:
            if repo_namespace:
                context.fastmcp_context.set_state(self.STATE_KEY, repo_namespace)
                logger.debug(f"Set repo_namespace in context: {repo_namespace}")
            else:
                logger.debug("No repo_namespace found in headers")
        
        # Continue with the request
        return await call_next(context)
    
    def _extract_repo_namespace(self) -> Optional[str]:
        """
        Extract repo_namespace from HTTP headers.
        
        Looks for common header name variations and returns the first found value.
        
        Returns:
            The repo_namespace value or None if not found
        """
        try:
            headers = get_http_headers()
            
            # Try different header name variations
            for header_name in self.HEADER_NAMES:
                value = headers.get(header_name)
                if value:
                    logger.info(f"Found repo_namespace from header '{header_name}': {value}")
                    return value
            
            return None
            
        except RuntimeError:
            # Not in an HTTP request context (e.g., stdio transport)
            logger.debug("Not in HTTP request context, skipping header extraction")
            return None
        except Exception as e:
            logger.warning(f"Error extracting repo_namespace from headers: {e}")
            return None
