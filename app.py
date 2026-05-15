"""FastAPI Application - Business Service.

Entry point for local development (uvicorn) and Lambda (Mangum) should be lean as possible, use app-bootstrap.
"""

from app_bootstrap.factory import create_app

app = create_app()
