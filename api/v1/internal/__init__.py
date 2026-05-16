"""Internal service-to-service API package.

Only routes protected by internal service authentication belong here. Public
auth routes stay under `api/v1/auth`, and human/operator admin workflows stay
under `api/v1/platform_admin` even though their public URL prefix is `/v1/admin`.

Use this package for machine callbacks from trusted OmInsights services, such as
Context Engine turn-signal analytics and Knowledge Base resolution callbacks.

If a browser user or support operator can click it, it does not belong here. If
another OmInsights backend calls it with the internal service key, this is the
right package.
"""
