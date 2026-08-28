> **Archived — not maintained.**
> Part of an internal AI code-intelligence platform built at Taazaa between
> December 2025 and March 2026. The project was discontinued internally and is
> published here with permission. The code is unchanged apart from removing environment
> files and a bundled model from history; only the repository names and README
> titles differ from the originals.

**The system:** repositories are parsed into a graph and a vector store, an MCP
server exposes that index to agents as tools, and a LangGraph agent answers
questions across the codebase.

| Service | Role |
|---|---|
| [repo-indexer](https://github.com/imaad786/repo-indexer) | Parses repositories into Neo4j + Qdrant |
| [repo-mcp-server](https://github.com/imaad786/repo-mcp-server) | Exposes the index to agents as MCP tools |
| [repo-agent](https://github.com/imaad786/repo-agent) | LangGraph agent, domain router, chat sessions |
| [auth-gateway](https://github.com/imaad786/auth-gateway) | JWT/JWKS authentication for the platform |

**My part in this repo:** A smaller contribution here — task-scoped data isolation, Cypher query fixes, and MCP tool improvements. Most of this service was written by colleagues.

---

# repo-mcp-server

## Project Overview
The Taazaa AI MCP Server is an advanced AI-powered backend server designed to provide intelligent code analysis and management capabilities. It leverages cutting-edge technologies like FastAPI, Neo4j, and Qdrant to deliver features such as semantic code search, dependency analysis, and efficient database operations.

## Features
- **Semantic Code Search**: Enables intelligent search capabilities across codebases.
- **Dependency Analysis**: Analyzes and visualizes code dependencies.
- **Database Operations**: Utilizes Neo4j for graph-based data storage and Qdrant for vector-based search.
- **Modular Design**: Organized into services, middleware, and utilities for scalability and maintainability.

## Installation
### Prerequisites
- Python 3.12 or higher
- `pip` (Python package manager)
- `uv` for dependency management

### Steps
1. Clone the repository:
   ```bash
   git clone <repository-url>
   cd taazaa-ai-mcp-server
   ```
2. Install dependencies:
   ```bash
   uv sync
   ```
3. Set up environment variables:
   - Refer to `src/utils/settings.py` for required environment variables.

## Usage
1. Start the server:
   ```bash
   python main.py
   ```
2. Access the API documentation at `http://localhost:8000/docs`.
3. Explore features like code search and dependency analysis through the provided endpoints.

## Folder Structure
```
.
├── main.py                # Entry point of the application
├── pyproject.toml         # Project dependencies and configuration
├── src/                   # Source code directory
│   ├── app.py             # FastAPI application setup
│   ├── schemas.py         # Pydantic models for request/response validation
│   ├── db/                # Database-related modules
│   │   ├── context.py     # Database context management
│   ├── middleware/        # Middleware components
│   ├── services/          # Core services like database and vector store
│   ├── tools/             # Custom tools for the application
│   └── utils/             # Utility modules (e.g., logging, settings)
└── prompts/               # System prompt configurations
```