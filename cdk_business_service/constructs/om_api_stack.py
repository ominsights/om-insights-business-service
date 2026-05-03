"""
OmApiStack — Base stack for OmInsights API services.

Provides:
- Service layer as Lambda Layer (shared across all Lambdas)
- API Gateway with CORS
- Standard environment variables from SSM/Secrets Manager
- Helper methods for adding routes

Usage:
    class CdkBusinessStack(OmApiStack):
        def om_build(self, api, service_layer, environment):
            auth = OmLambda(self, "Auth", code="src/api/auth", ...)
            self.add_proxy_route(api, "auth", auth)
"""

import os
from abc import abstractmethod
from typing import Optional

from constructs import Construct
from aws_cdk import (
    Stack,
    RemovalPolicy,
    Duration,
    aws_lambda as _lambda,
    aws_apigateway as apigw,
    aws_ssm as ssm,
    CfnOutput,
)

from .om_lambda import OmLambda


class OmApiStack(Stack):
    """
    Base stack for OmInsights API services.

    Subclass this and implement om_build() to define your Lambdas and routes.
    The base class handles:
    - Service layer Lambda Layer
    - API Gateway with CORS
    - Standard outputs (API URL)
    """

    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        self.deployment_environment = self.node.try_get_context("environment") or "dev"
        self.service_name = self.node.try_get_context("service_name") or "business-service"
        frontend_url = self.node.try_get_context("frontend_url") or os.environ.get("FRONTEND_URL", "")
        cors_origins = [frontend_url] if frontend_url else apigw.Cors.ALL_ORIGINS

        # ── Service Layer (Lambda Layer) ──────────────────────────────
        self.service_layer = _lambda.LayerVersion(
            self, "ServiceLayer",
            code=_lambda.Code.from_asset("build/service_layer"),
            compatible_runtimes=[_lambda.Runtime.PYTHON_3_11],
            description=f"{self.service_name} shared layer",
            removal_policy=RemovalPolicy.RETAIN,
        )

        # ── API Gateway ───────────────────────────────────────────────
        self.api = apigw.RestApi(
            self, "Api",
            rest_api_name=f"ominsights-{self.service_name}-{self.deployment_environment}",
            description=f"OmInsights {self.service_name} API",
            deploy_options=apigw.StageOptions(
                stage_name=self.deployment_environment,
                throttling_rate_limit=100,   # requests/second (global)
                throttling_burst_limit=200,  # concurrent requests (global)
                logging_level=apigw.MethodLoggingLevel.INFO,
                data_trace_enabled=self.deployment_environment != "prod",
                metrics_enabled=True,
            ),
            default_cors_preflight_options=apigw.CorsOptions(
                allow_origins=cors_origins,
                allow_methods=apigw.Cors.ALL_METHODS,
                allow_headers=["Content-Type", "Authorization", "X-Correlation-Id"],
            ),
        )

        self.v1 = self.api.root.add_resource("v1")

        # ── Build (implemented by subclass) ───────────────────────────
        self.om_build()

        # ── Outputs ───────────────────────────────────────────────────
        CfnOutput(self, "ApiUrl", value=self.api.url, description="API Gateway URL")
        CfnOutput(self, "Environment", value=self.deployment_environment)

    @abstractmethod
    def om_build(self):
        """
        Implement this to define Lambdas and routes.

        Available in self:
            self.api           — API Gateway RestApi
            self.v1            — /v1 resource
            self.service_layer — Lambda Layer with shared code
            self.deployment_environment — dev/staging/prod
            self.service_name  — service identifier
        """
        raise NotImplementedError

    # ── Helper: Create Lambda with standard config ────────────────────

    def create_lambda(
        self,
        resource_id: str,
        code: str,
        timeout: int = 10,
        memory_size: int = 512,
        extra_env: Optional[dict] = None,
    ) -> OmLambda:
        """
        Create a Lambda with service layer, standard env vars, and logging.

        This is the primary way to create Lambdas in om_build().
        Returns OmLambda with chainable permission grants.
        """
        return OmLambda(
            self, resource_id,
            code=code,
            timeout=timeout,
            memory_size=memory_size,
            environment=self.deployment_environment,
            service_name=self.service_name,
            layers=[self.service_layer],
            extra_env=extra_env,
        )

    # ── Helper: Add proxy route ───────────────────────────────────────

    def add_proxy_route(
        self,
        parent_resource: apigw.IResource,
        path_part: str,
        lambda_construct: OmLambda,
        integration_timeout: Optional[Duration] = None,
    ) -> apigw.Resource:
        """
        Add a proxy route: /{path_part} and /{path_part}/{proxy+}
        Both route to the same Lambda.

        Example:
            self.add_proxy_route(self.v1, "auth", auth_lambda)
            # Creates: /v1/auth and /v1/auth/{proxy+}
        """
        resource = parent_resource.add_resource(path_part)
        integration_options = {}
        if integration_timeout is not None:
            integration_options["timeout"] = integration_timeout
        integration = apigw.LambdaIntegration(lambda_construct.handler, **integration_options)

        resource.add_method("ANY", integration)
        resource.add_proxy(
            default_integration=integration,
            any_method=True,
        )

        return resource
