"""HTTP API layer.

Think of this package as the front desk of Business Service. It receives HTTP
requests, checks authentication/scope through FastAPI dependencies, and then
hands real work to services. Routes should stay thin: no Mongo queries, no SDK
clients, no vertical business rules, and no long orchestration.

Use `api/v1` for agnostic platform routes and `api/verticals` for domain depth
such as Legal. New behavior normally starts in a route package only as a small
request/response shell around an owning service method.
"""
