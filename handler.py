"""
AWS Lambda Handler — Business Service.

Mangum adapts FastAPI ASGI to Lambda event format.
lifespan="off" because Lambda manages its own lifecycle.
"""

import logging

from mangum import Mangum

from app import app

logger = logging.getLogger()
logger.setLevel(logging.INFO)

handler = Mangum(app, lifespan="off")


def lambda_handler(event, context):
    """AWS Lambda entry point."""
    logger.info(
        "Lambda invoked: %s %s",
        event.get("httpMethod", "N/A"),
        event.get("path", "N/A"),
    )
    return handler(event, context)
