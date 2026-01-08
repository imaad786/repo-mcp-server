"""
Middleware to extract and store task_id and repo_namespace from HTTP headers.

This middleware ensures that the task_id and repo_namespace are always available
in the context state for all tools, eliminating the need to pass them as parameters.

Data isolation is by task_id (required for tool execution and prompt requests).
The repo_namespace is optional metadata that can be used for additional filtering.

task_id is required only for:
- tools/call (tool execution)
- prompts/get (prompt retrieval)

Other requests like tools/list, prompts/list, etc. do not require task_id.
"""

import logging
from typing import Optional

from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.server.dependencies import get_http_headers


logger = logging.getLogger(__name__)


class MissingTaskIdError(Exception):
    """Raised when the required X-Task-Id header is missing from the request."""
    pass


class TaskIdMiddleware(Middleware):
    """
    Extract task_id and repo_namespace from HTTP headers and store in context state.

    This middleware looks for the following headers in incoming HTTP requests:
    - 'X-Task-Id' (required for tool calls and prompts): UUID identifying the indexing task for data isolation
    - 'X-Repo-Namespace' (optional): Repository URL for additional filtering/metadata

    The values are stored in context state, making them accessible to all tools
    without requiring them as parameters.

    task_id is only required for:
    - tools/call: When executing tools that need data isolation
    - prompts/get: When retrieving prompts that may need task context

    Other operations like listing tools/prompts/resources do not require task_id.

    Example HTTP request:
        POST /tools/call
        Content-Type: application/json
        X-Task-Id: a1b2c3d4-e5f6-7890-abcd-ef1234567890
        X-Repo-Namespace: https://github.com/user/repo

        {"name": "semantic_code_search", "arguments": {"query_text": "authentication"}}
    """

    TASK_ID_HEADERS = ["x-task-id", "X-Task-Id", "x_task_id"]
    REPO_NAMESPACE_HEADERS = ["x-repo-namespace", "X-Repo-Namespace", "x_repo_namespace"]

    TASK_ID_STATE_KEY = "task_id"
    REPO_NAMESPACE_STATE_KEY = "repo_namespace"

    # Methods that require task_id for data isolation
    METHODS_REQUIRING_TASK_ID = {"tools/call"}

    async def on_request(self, context: MiddlewareContext, call_next):
        """
        Extract task_id and repo_namespace from headers and store in context state.

        task_id is required only for tool execution (tools/call) and prompt requests (prompts/get).
        repo_namespace is optional.
        Non-HTTP transports (like stdio) are allowed without headers.

        Args:
            context: Middleware context containing request information
            call_next: Function to call the next middleware in the chain

        Returns:
            Result from the next middleware/handler

        Raises:
            MissingTaskIdError: If the X-Task-Id header is missing from a request that requires it
        """
        task_id, is_http_context = self._extract_header(self.TASK_ID_HEADERS)
        repo_namespace, _ = self._extract_header(self.REPO_NAMESPACE_HEADERS)

        # Get the request method from context
        request_method = getattr(context, 'method', None)

        # Validate that task_id is present (required only for specific methods)
        requires_task_id = request_method in self.METHODS_REQUIRING_TASK_ID
        if is_http_context and requires_task_id and not task_id:
            logger.warning(f"Request rejected: Missing required X-Task-Id header for {request_method}")
            raise MissingTaskIdError(
                f"Missing required header: X-Task-Id. "
                f"The '{request_method}' operation requires a valid task_id for data isolation."
            )

        if not requires_task_id:
            logger.debug(f"task_id not required for method: {request_method}")

        # Store in context state
        if context.fastmcp_context:
            if task_id:
                context.fastmcp_context.set_state(self.TASK_ID_STATE_KEY, task_id)
                logger.debug(f"Set task_id in context: {task_id}")

            # repo_namespace is optional
            if repo_namespace:
                context.fastmcp_context.set_state(self.REPO_NAMESPACE_STATE_KEY, repo_namespace)
                logger.debug(f"Set repo_namespace in context: {repo_namespace}")
            else:
                logger.debug("No repo_namespace found in headers (optional)")

        # Continue with the request
        return await call_next(context)

    def _extract_header(self, header_names: list) -> tuple[Optional[str], bool]:
        """
        Extract a header value from HTTP headers.

        Looks for common header name variations and returns the first found value,
        along with a flag indicating if this is an HTTP context.

        Args:
            header_names: List of header name variations to check

        Returns:
            Tuple of (header_value, is_http_context):
            - header_value: The header value or None if not found
            - is_http_context: True if running in HTTP context, False for stdio/other
        """
        try:
            headers = get_http_headers()

            # Try different header name variations
            for header_name in header_names:
                value = headers.get(header_name)
                if value:
                    logger.info(f"Found header '{header_name}': {value}")
                    return value, True

            return None, True  # HTTP context but header not found

        except RuntimeError:
            # Not in an HTTP request context (e.g., stdio transport)
            logger.debug("Not in HTTP request context, skipping header extraction")
            return None, False  # Non-HTTP context
        except Exception as e:
            logger.warning(f"Error extracting header: {e}")
            return None, True  # Assume HTTP context on error
