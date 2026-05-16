"""FastAPI application bootstrap package.

This package owns application assembly only: factory creation, middleware,
exception boundaries, system routes, and route mounting. Business behavior must
stay in routes/services/repositories so Lambda entrypoints can remain thin.

Think of it as the stage crew: it builds the FastAPI app, attaches safety rails,
and then gets out of the product's way. Do not add tenant workflows, provider
logic, or database queries here.
"""
