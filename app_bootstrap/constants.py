"""Application metadata used by FastAPI and health/system routes.

Keep these values centralized so app construction, root responses, and health
checks cannot drift when the service version or public name changes.
"""

APP_TITLE = "OmInsights Business Service"
APP_DESCRIPTION = "Business registration, verification, and management API"
APP_VERSION = "2.2.0"
SERVICE_NAME = "business-service"
