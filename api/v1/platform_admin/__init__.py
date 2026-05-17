"""OmInsights platform-admin API package.

The route prefix remains `/v1/admin/*` for product/API stability. The package
name is stricter than `admin` so future agents understand this is the internal
operator control plane, not a tenant workspace feature.

Use this package for human/operator admin workflows: support lookup, tenant
business management, user management, and admin dashboard data. Do not place
service-to-service callbacks here; those belong under `api/v1/internal`.

This is "OmInsights staff helping the product," not "a business owner managing
their workspace." Tenant-facing owner routes stay under `api.v1.owner_workspace`.
"""

from api.v1.platform_admin.router import router

__all__ = ["router"]
