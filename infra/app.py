#!/usr/bin/env python3
import os
from aws_cdk import App, Environment
from stacks.business_service_stack import BusinessServiceStack

app = App()

env = Environment(
    account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
    region=os.environ.get("OMINSIGHTS_AWS_REGION", "ap-south-1")
)

BusinessServiceStack(app, "OmInsightsBusinessServiceStack", env=env)

app.synth()
