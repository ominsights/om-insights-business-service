"""Shared CDK constructs for OmInsights services."""

from .om_lambda import OmLambda
from .om_api_stack import OmApiStack

__all__ = ["OmLambda", "OmApiStack"]
