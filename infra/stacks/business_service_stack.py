import os
from pathlib import Path

from aws_cdk import (
    ArnFormat,
    Duration,
    Fn,
    Stack,
)
from aws_cdk import (
    aws_apigatewayv2 as apigwv2,
)
from aws_cdk import (
    aws_ec2 as ec2,
)
from aws_cdk import (
    aws_events as events,
)
from aws_cdk import (
    aws_events_targets as targets,
)
from aws_cdk import (
    aws_iam as iam,
)
from aws_cdk import (
    aws_lambda as _lambda,
)
from aws_cdk import (
    aws_lambda_event_sources as lambda_event_sources,
)
from aws_cdk import (
    aws_sqs as sqs,
)
from aws_cdk import (
    aws_ssm as ssm,
)
from constructs import Construct

HTTP_API_INTEGRATION_TIMEOUT_MS = 30_000
PROD_CONTEXT_ENGINE_QUERY_TIMEOUT_SECONDS = 25
PROD_MONGODB_SECRET_NAME = "ominsights/prod/mongodb-uri"
PROD_JWT_SECRET_NAME = "ominsights/prod/jwt-secret"
PROD_CONTEXT_ENGINE_API_KEY_SECRET_NAME = "ominsights/prod/ce-api-key"
PROD_INTERNAL_SERVICE_API_KEY_SECRET_NAME = "ominsights/prod/internal-service-api-key"
PROD_LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME = "ominsights/prod/legal/ecourts-india-api-token"
PROD_SECRET_NAMES = [
    PROD_MONGODB_SECRET_NAME,
    PROD_JWT_SECRET_NAME,
    PROD_CONTEXT_ENGINE_API_KEY_SECRET_NAME,
    PROD_INTERNAL_SERVICE_API_KEY_SECRET_NAME,
    PROD_LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME,
]


class BusinessServiceStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        repo_root = Path(__file__).resolve().parents[2]
        artifact_path = repo_root / "dist" / "business-service-lambda.zip"

        if not artifact_path.exists():
            raise FileNotFoundError(f"Missing Lambda artifact: {artifact_path}")

        vpc_id = ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/vpc-id")
        private_subnet_ids = Fn.split(
            ",",
            ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/private-subnet-ids"),
        )
        api_id = ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/api-gateway-id")
        lambda_sg_id = ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/lambda-sg-id")
        input_queue_url = ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/input-queue-url")
        documents_bucket = ssm.StringParameter.value_for_string_parameter(
            self, "/ominsights/prod/infra/documents-bucket-name"
        )
        alb_dns = ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/alb-dns")
        api_url = ssm.StringParameter.value_for_string_parameter(self, "/ominsights/prod/infra/api-gateway-url")
        frontend_url = self.node.try_get_context("frontend_url") or os.environ.get("FRONTEND_URL")
        if not frontend_url:
            raise ValueError("FRONTEND_URL must be provided for the production Business Service stack")

        vpc = ec2.Vpc.from_vpc_attributes(
            self,
            "Vpc",
            vpc_id=vpc_id,
            availability_zones=Fn.get_azs(),
            private_subnet_ids=private_subnet_ids,
        )
        lambda_sg = ec2.SecurityGroup.from_security_group_id(self, "LambdaSecurityGroup", lambda_sg_id)

        legal_order_pdf_dlq = sqs.Queue(
            self,
            "LegalOrderPdfDownloadDlq",
            queue_name="ominsights-prod-legal-order-pdf-download-dlq.fifo",
            fifo=True,
            content_based_deduplication=True,
            retention_period=Duration.days(14),
        )
        legal_order_pdf_queue = sqs.Queue(
            self,
            "LegalOrderPdfDownloadQueue",
            queue_name="ominsights-prod-legal-order-pdf-download.fifo",
            fifo=True,
            content_based_deduplication=True,
            retention_period=Duration.days(1),
            visibility_timeout=Duration.seconds(360),
            dead_letter_queue=sqs.DeadLetterQueue(
                max_receive_count=2,
                queue=legal_order_pdf_dlq,
            ),
        )
        legal_matter_ai_summary_dlq = sqs.Queue(
            self,
            "LegalMatterAiSummaryDlq",
            queue_name="ominsights-prod-legal-matter-ai-summary-dlq.fifo",
            fifo=True,
            content_based_deduplication=True,
            retention_period=Duration.days(14),
        )
        legal_matter_ai_summary_queue = sqs.Queue(
            self,
            "LegalMatterAiSummaryQueue",
            queue_name="ominsights-prod-legal-matter-ai-summary.fifo",
            fifo=True,
            content_based_deduplication=True,
            retention_period=Duration.days(4),
            visibility_timeout=Duration.seconds(360),
            dead_letter_queue=sqs.DeadLetterQueue(
                max_receive_count=2,
                queue=legal_matter_ai_summary_dlq,
            ),
        )
        legal_obligation_review_dlq = sqs.Queue(
            self,
            "LegalObligationReviewDlq",
            queue_name="ominsights-prod-legal-obligation-review-dlq.fifo",
            fifo=True,
            content_based_deduplication=True,
            retention_period=Duration.days(14),
        )
        legal_obligation_review_queue = sqs.Queue(
            self,
            "LegalObligationReviewQueue",
            queue_name="ominsights-prod-legal-obligation-review.fifo",
            fifo=True,
            content_based_deduplication=True,
            retention_period=Duration.days(4),
            visibility_timeout=Duration.seconds(360),
            dead_letter_queue=sqs.DeadLetterQueue(
                max_receive_count=2,
                queue=legal_obligation_review_dlq,
            ),
        )

        lambda_environment = {
            "ENVIRONMENT": "prod",
            "MONGODB_DATABASE": "business-service",
            "MONGODB_SECRET_NAME": PROD_MONGODB_SECRET_NAME,
            "JWT_SECRET_NAME": PROD_JWT_SECRET_NAME,
            "CONTEXT_ENGINE_API_KEY_SECRET_NAME": PROD_CONTEXT_ENGINE_API_KEY_SECRET_NAME,
            "INTERNAL_SERVICE_API_KEY_SECRET_NAME": PROD_INTERNAL_SERVICE_API_KEY_SECRET_NAME,
            "LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME": PROD_LEGAL_ECOURTS_INDIA_API_TOKEN_SECRET_NAME,
            "LEGAL_ECOURTS_INDIA_AUTH_MODE": "bearer",
            # The shared public API is HTTP API v2, whose Lambda integration
            # cannot outwait 30s. Keep BS below that edge deadline so users
            # get the sanitized CE_TIMEOUT path instead of an API Gateway 503.
            "CONTEXT_ENGINE_QUERY_TIMEOUT_SECONDS": str(PROD_CONTEXT_ENGINE_QUERY_TIMEOUT_SECONDS),
            "CUSTOM_TOOL_AUTHORING_ENABLED": "false",
            "JWT_ISSUER": api_url,
            "FRONTEND_URL": frontend_url,
            "FILE_STORAGE_TYPE": "s3",
            "S3_BUCKET_NAME": documents_bucket,
            "DOCUMENT_PROCESSING_INPUT_QUEUE_URL": input_queue_url,
            "LEGAL_ORDER_PDF_DOWNLOAD_QUEUE_URL": legal_order_pdf_queue.queue_url,
            "LEGAL_MATTER_AI_SUMMARY_QUEUE_URL": legal_matter_ai_summary_queue.queue_url,
            "LEGAL_OBLIGATION_REVIEW_QUEUE_URL": legal_obligation_review_queue.queue_url,
            "LEGAL_OBLIGATION_REVIEW_CE_TIMEOUT_SECONDS": "90",
            "CONTEXT_ENGINE_URL": f"http://{alb_dns}",
            # Same internal ALB currently fronts CE and MCP. The Business
            # Service still uses a controlled MCP DB shortcut for custom tools,
            # but this URL/key pair is the future HTTP boundary for replacing
            # that shortcut without new public ingress.
            "MCP_SERVER_URL": f"http://{alb_dns}",
        }

        self.bs_lambda = _lambda.Function(
            self,
            "BusinessServiceFunction",
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_handlers.http.handler",
            code=_lambda.Code.from_asset(str(artifact_path)),
            memory_size=512,
            timeout=Duration.seconds(60),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnets=vpc.private_subnets),
            security_groups=[lambda_sg],
            environment=lambda_environment,
        )

        self.legal_order_pdf_worker_lambda = _lambda.Function(
            self,
            "LegalOrderPdfDownloadWorkerFunction",
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_handlers.legal_order_pdf_worker.handler",
            code=_lambda.Code.from_asset(str(artifact_path)),
            memory_size=512,
            timeout=Duration.seconds(300),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnets=vpc.private_subnets),
            security_groups=[lambda_sg],
            environment=lambda_environment,
        )
        self.legal_order_pdf_worker_lambda.add_event_source(
            lambda_event_sources.SqsEventSource(
                legal_order_pdf_queue,
                batch_size=1,
                report_batch_item_failures=True,
            )
        )

        self.legal_matter_ai_summary_worker_lambda = _lambda.Function(
            self,
            "LegalMatterAiSummaryWorkerFunction",
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_handlers.legal_matter_ai_summary_worker.handler",
            code=_lambda.Code.from_asset(str(artifact_path)),
            memory_size=512,
            timeout=Duration.seconds(120),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnets=vpc.private_subnets),
            security_groups=[lambda_sg],
            environment=lambda_environment,
        )
        self.legal_matter_ai_summary_worker_lambda.add_event_source(
            lambda_event_sources.SqsEventSource(
                legal_matter_ai_summary_queue,
                batch_size=1,
                report_batch_item_failures=True,
            )
        )

        self.legal_obligation_review_worker_lambda = _lambda.Function(
            self,
            "LegalObligationReviewWorkerFunction",
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_handlers.legal_obligation_review_worker.handler",
            code=_lambda.Code.from_asset(str(artifact_path)),
            memory_size=512,
            timeout=Duration.seconds(180),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnets=vpc.private_subnets),
            security_groups=[lambda_sg],
            environment=lambda_environment,
        )
        self.legal_obligation_review_worker_lambda.add_event_source(
            lambda_event_sources.SqsEventSource(
                legal_obligation_review_queue,
                batch_size=1,
                report_batch_item_failures=True,
            )
        )

        self.chat_session_cleanup_lambda = _lambda.Function(
            self,
            "ChatSessionCleanupFunction",
            runtime=_lambda.Runtime.PYTHON_3_11,
            architecture=_lambda.Architecture.ARM_64,
            handler="lambda_handlers.chat_cleanup.handler",
            code=_lambda.Code.from_asset(str(artifact_path)),
            # Scheduled cleanup only performs a bounded MongoDB delete query; keep
            # it right-sized separately from the HTTP and PDF worker functions.
            memory_size=256,
            timeout=Duration.seconds(60),
            vpc=vpc,
            vpc_subnets=ec2.SubnetSelection(subnets=vpc.private_subnets),
            security_groups=[lambda_sg],
            environment=lambda_environment,
        )

        for function in [
            self.bs_lambda,
            self.legal_order_pdf_worker_lambda,
            self.legal_matter_ai_summary_worker_lambda,
            self.legal_obligation_review_worker_lambda,
            self.chat_session_cleanup_lambda,
        ]:
            function.add_to_role_policy(
                iam.PolicyStatement(
                    actions=["secretsmanager:GetSecretValue"],
                    resources=[
                        self.format_arn(
                            service="secretsmanager",
                            resource="secret",
                            arn_format=ArnFormat.COLON_RESOURCE_NAME,
                            resource_name=f"{secret_name}-*",
                        )
                        for secret_name in PROD_SECRET_NAMES
                    ],
                )
            )

        self.bs_lambda.add_to_role_policy(
            iam.PolicyStatement(
                actions=["sqs:SendMessage"],
                # The shared document-processing queue currently comes from SSM
                # as a URL. Keep this broad until infra exposes its queue ARN.
                resources=["*"],
            )
        )

        for function in [self.bs_lambda, self.legal_order_pdf_worker_lambda]:
            function.add_to_role_policy(
                iam.PolicyStatement(
                    actions=[
                        "s3:GetObject",
                        "s3:PutObject",
                        "s3:DeleteObject",
                        "s3:DeleteObjectVersion",
                        "s3:ListBucket",
                        "s3:ListBucketVersions",
                    ],
                    resources=["*"],
                )
            )
        legal_order_pdf_queue.grant_send_messages(self.bs_lambda)
        legal_order_pdf_queue.grant_consume_messages(self.legal_order_pdf_worker_lambda)
        legal_matter_ai_summary_queue.grant_send_messages(self.bs_lambda)
        legal_matter_ai_summary_queue.grant_consume_messages(self.legal_matter_ai_summary_worker_lambda)
        legal_obligation_review_queue.grant_send_messages(self.bs_lambda)
        legal_obligation_review_queue.grant_consume_messages(self.legal_obligation_review_worker_lambda)

        lambda_integration_uri = (
            f"arn:aws:apigateway:{self.region}:lambda:path/2015-03-31/functions/"
            f"{self.bs_lambda.function_arn}/invocations"
        )
        integration = apigwv2.CfnIntegration(
            self,
            "BusinessServiceIntegration",
            api_id=api_id,
            integration_type="AWS_PROXY",
            integration_uri=lambda_integration_uri,
            payload_format_version="2.0",
            timeout_in_millis=HTTP_API_INTEGRATION_TIMEOUT_MS,
        )

        self.bs_lambda.add_permission(
            "AllowHttpApiInvoke",
            principal=iam.ServicePrincipal("apigateway.amazonaws.com"),
            action="lambda:InvokeFunction",
            source_arn=self.format_arn(
                service="execute-api",
                resource=api_id,
                arn_format=ArnFormat.SLASH_RESOURCE_NAME,
                resource_name="*/*/*",
            ),
        )

        route_specs = {
            "RootRoute": "ANY /",
            "HealthRoute": "ANY /health",
            "HealthReadyRoute": "ANY /health/ready",
            "ApiProxyRoute": "ANY /v1/{proxy+}",
            "WellKnownProxyRoute": "ANY /.well-known/{proxy+}",
        }
        for route_id, route_key in route_specs.items():
            apigwv2.CfnRoute(
                self,
                route_id,
                api_id=api_id,
                route_key=route_key,
                target=f"integrations/{integration.ref}",
            )

        events.Rule(
            self,
            "ChatSessionCleanupSchedule",
            schedule=events.Schedule.rate(Duration.hours(6)),
            targets=[
                targets.LambdaFunction(
                    self.chat_session_cleanup_lambda,
                    event=events.RuleTargetInput.from_object(
                        {
                            "source": "aws.events",
                            "detail": {
                                "job": "chat_session_cleanup",
                                "max_delete": 500,
                                "older_than_hours": 24,
                            },
                        }
                    ),
                )
            ],
        )
