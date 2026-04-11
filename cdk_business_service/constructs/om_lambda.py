"""
OmLambda — Shared Lambda construct for OmInsights.

Inspired by Skechway's SkxLambda but adapted for OmInsights:
- Simpler (no VPC, no Datadog, no provisioned concurrency yet)
- Chainable permission grants (Skechway pattern)
- Standard environment variables
- Ready for future: SQS consumers, S3 access, Secrets Manager

Usage in CDK stack:
    auth = OmLambda(self, "Auth", code="src/api/auth", timeout=15)
    auth.grant_s3_read_write("my-bucket")
    auth.grant_sqs_send(queue)

    # SQS consumer:
    processor = OmLambda(self, "DocProcessor", code="src/events/sqs/doc_processing", timeout=120)
    processor.register_sqs_source(queue)
"""

import re
from typing import Optional, List

from constructs import Construct
from aws_cdk import (
    Duration,
    aws_lambda as _lambda,
    aws_iam as iam,
    aws_sqs as sqs,
    aws_s3 as s3,
    aws_lambda_event_sources as event_sources,
    aws_logs as logs,
    Tags,
)


# Log level per environment
_LOG_LEVELS = {"dev": "DEBUG", "staging": "DEBUG", "prod": "INFO"}

# Log retention per environment
_LOG_RETENTION = {
    "dev": logs.RetentionDays.THREE_DAYS,
    "staging": logs.RetentionDays.ONE_MONTH,
    "prod": logs.RetentionDays.THREE_MONTHS,
}


class OmLambda(Construct):
    """
    Standard Lambda construct for OmInsights services.

    Handles:
    - Lambda function creation with standard defaults
    - Service layer as Lambda Layer
    - Standard environment variables
    - Chainable permission grants (S3, SQS, Secrets Manager)
    - SQS event source registration
    - Log group with retention policy

    Every Lambda created through this construct gets:
    - Structured logging env vars (SERVICE, ENVIRONMENT, LOG_LEVEL)
    - PYTHONPATH configured for Lambda Layer
    - Log retention based on environment
    """

    @property
    def handler(self) -> _lambda.Function:
        """The underlying Lambda function."""
        return self._handler

    def __init__(
        self,
        scope: Construct,
        resource_id: str,
        *,
        code: str,
        handler: str = "main.handler",
        timeout: int = 10,
        memory_size: int = 512,
        environment: str = "dev",
        service_name: str = "business-service",
        layers: Optional[List[_lambda.ILayerVersion]] = None,
        extra_env: Optional[dict] = None,
        **kwargs,
    ):
        super().__init__(scope, resource_id, **kwargs)

        self._environment = environment
        self._service_name = service_name

        # Standard env vars — every Lambda gets these
        env = {
            "ENVIRONMENT": environment,
            "SERVICE": service_name,
            "LOG_LEVEL": _LOG_LEVELS.get(environment, "INFO"),
            "PYTHONPATH": "/opt/python:/var/task",
        }
        if extra_env:
            env.update(extra_env)

        self._handler = _lambda.Function(
            self,
            resource_id,
            runtime=_lambda.Runtime.PYTHON_3_11,
            handler=handler,
            code=_lambda.Code.from_asset(code),
            memory_size=memory_size,
            timeout=Duration.seconds(timeout),
            layers=layers or [],
            environment=env,
            log_retention=_LOG_RETENTION.get(environment, logs.RetentionDays.ONE_WEEK),
        )

        # Tag for observability
        function_tag = self._to_snake_case(resource_id)
        Tags.of(self._handler).add("om_function", function_tag)
        Tags.of(self._handler).add("env", environment)

    # ── Permission Grants (chainable) ─────────────────────────────────

    def grant_s3_read_write(self, bucket_name: str) -> "OmLambda":
        """Grant read/write access to an S3 bucket."""
        bucket_arn = f"arn:aws:s3:::{bucket_name}"
        self._handler.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"],
            resources=[bucket_arn, f"{bucket_arn}/*"],
        ))
        return self

    def grant_s3_read(self, bucket_name: str) -> "OmLambda":
        """Grant read-only access to an S3 bucket."""
        bucket_arn = f"arn:aws:s3:::{bucket_name}"
        self._handler.add_to_role_policy(iam.PolicyStatement(
            actions=["s3:GetObject", "s3:ListBucket"],
            resources=[bucket_arn, f"{bucket_arn}/*"],
        ))
        return self

    def grant_sqs_send(self, queue_arn: str, url_env_var: Optional[str] = None) -> "OmLambda":
        """Grant permission to send messages to an SQS queue."""
        self._handler.add_to_role_policy(iam.PolicyStatement(
            actions=["sqs:SendMessage"],
            resources=[queue_arn],
        ))
        if url_env_var:
            # Derive URL from ARN (region + account + queue name)
            # In practice, pass the URL via env var or Parameter Store
            self._handler.add_environment(url_env_var, queue_arn)
        return self

    def grant_secrets_read(self, secret_prefix: str) -> "OmLambda":
        """Grant read access to Secrets Manager secrets matching a prefix."""
        self._handler.add_to_role_policy(iam.PolicyStatement(
            actions=["secretsmanager:GetSecretValue"],
            resources=[f"arn:aws:secretsmanager:*:*:secret:{secret_prefix}*"],
        ))
        return self

    def grant_ssm_read(self, parameter_prefix: str) -> "OmLambda":
        """Grant read access to SSM Parameter Store parameters."""
        self._handler.add_to_role_policy(iam.PolicyStatement(
            actions=["ssm:GetParameter", "ssm:GetParameters", "ssm:GetParametersByPath"],
            resources=[f"arn:aws:ssm:*:*:parameter/{parameter_prefix}*"],
        ))
        return self

    def grant_ses_send(self) -> "OmLambda":
        """Grant permission to send emails via SES."""
        self._handler.add_to_role_policy(iam.PolicyStatement(
            actions=["ses:SendEmail", "ses:SendRawEmail"],
            resources=["*"],
        ))
        return self

    # ── SQS Event Source ──────────────────────────────────────────────

    def register_sqs_source(self, queue: sqs.IQueue, batch_size: int = 10) -> "OmLambda":
        """Register this Lambda as an SQS consumer with partial batch failure reporting."""
        self._handler.add_event_source(
            event_sources.SqsEventSource(
                queue,
                batch_size=batch_size,
                report_batch_item_failures=True,
            )
        )
        return self

    # ── Environment Variables ─────────────────────────────────────────

    def add_env(self, key: str, value: str) -> "OmLambda":
        """Add an environment variable."""
        self._handler.add_environment(key, value)
        return self

    # ── Helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _to_snake_case(name: str) -> str:
        """Convert PascalCase to snake_case for tags."""
        s1 = re.sub("(.)([A-Z][a-z]+)", r"\1_\2", name)
        return re.sub("([a-z0-9])([A-Z])", r"\1_\2", s1).lower()
