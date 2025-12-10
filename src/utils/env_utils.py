"""Utility module for environment management."""

import os

from dotenv import load_dotenv


class EnvUtils:
    """Utility class for environment file management."""
    
    @staticmethod
    def load_env():
        """Load environment variables from appropriate .env file."""
        dotenv_path = EnvUtils.get_env_file_path()
        load_dotenv(dotenv_path)

    @staticmethod
    def is_local_environment() -> bool:
        """Check if running in local environment."""
        environment = os.getenv('APP_PROFILE', 'local').lower()
        return environment in ["local"]

    @staticmethod
    def get_env_file_path():
        """Get path to environment file based on APP_PROFILE."""
        environment = os.getenv('APP_PROFILE', 'local')
        dotenv_path = f'.env.{environment}'
        return dotenv_path
