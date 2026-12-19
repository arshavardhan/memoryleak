"""REST + WebSocket adapter (FastAPI) and the dashboard host. Imports only app_core and shared."""

from api.app import create_app

__all__ = ["create_app"]
