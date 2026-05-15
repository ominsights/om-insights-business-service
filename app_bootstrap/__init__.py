"""FastAPI application bootstrap package.

This package owns application assembly only: factory creation, middleware,
exception boundaries, system routes, and route mounting. Business behavior must
stay in routes/services/repositories so Lambda entrypoints can remain thin.
"""
