"""
Vestry Brain FastAPI service.

DEPRECATED: This module is maintained for backwards compatibility.
Use vestry.presentation.create_app() for new deployments.

Exposes:
- /health
- /transactions/raw
- /beancount/entries
- /beancount/query
- /agents/deepscan
- /agents/chat/analyze
"""
from __future__ import annotations

# Import the new app factory for backwards compatibility
from vestry.presentation import create_app

# Create app instance using new Clean Architecture
app = create_app()
