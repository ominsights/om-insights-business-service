#!/usr/bin/env python3
"""
CDK App entry point for Business Service.

Usage:
  cdk synth                          — Generate CloudFormation template
  cdk deploy -c environment=dev      — Deploy to dev
  cdk deploy -c environment=prod     — Deploy to prod
  cdk diff                           — Show changes
"""

import os
import aws_cdk as cdk

from cdk_business_service.cdk_business_stack import CdkBusinessStack

app = cdk.App()
environment = app.node.try_get_context("environment") or "dev"
stack_name = f"ominsights-business-{environment}"

CdkBusinessStack(
    app, stack_name,
    env=cdk.Environment(
        account=os.environ.get("CDK_DEPLOY_ACCOUNT", os.environ.get("CDK_DEFAULT_ACCOUNT")),
        region=os.environ.get("CDK_DEPLOY_REGION", os.environ.get("CDK_DEFAULT_REGION", "ap-south-1")),
    ),
    tags={"service": "business-service", "environment": environment},
)

app.synth()
