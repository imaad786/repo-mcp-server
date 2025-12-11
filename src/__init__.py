"""Source package initialization with bootstrap."""

from .utils.bootstrap import bootstrap_application

# Bootstrap application (loads env, configures logging, initializes settings)
settings = bootstrap_application()

# Export settings for use throughout the application
__all__ = ["settings"]

