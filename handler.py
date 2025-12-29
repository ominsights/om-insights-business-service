"""
AWS Lambda Handler for Business Service.

Uses Mangum to adapt FastAPI to Lambda.
"""

import logging

from mangum import Mangum

from app import app

# Configure logging for Lambda
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Create Lambda handler
handler = Mangum(app, lifespan="off")


def lambda_handler(event, context):
    """
    AWS Lambda entry point.
    
    This function is called by Lambda when the function is invoked.
    Mangum handles the translation between Lambda events and ASGI.
    """
    logger.info(f"Lambda invoked: {event.get('httpMethod', 'N/A')} {event.get('path', 'N/A')}")
    
    return handler(event, context)
