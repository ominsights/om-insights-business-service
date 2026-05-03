"""
CDK Stack for OmInsights Business Service.

Each Lambda group is 3-5 lines. Adding a new one is trivial.
External integrations (Stripe, SES, etc.) just chain permission grants.

Architecture:
  API Gateway (REST)
    /v1/auth/*           → Auth Lambda
    /v1/businesses/*     → Business Lambda
    /v1/admin/*          → Admin Lambda
    /v1/business/*       → KB Internal Lambda (Context Engine calls)
    /health, /           → Health Check Lambda
"""

import os

from aws_cdk import Duration
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from constructs import Construct
from cdk_business_service.constructs import OmApiStack, OmLambda


class CdkBusinessStack(OmApiStack):

    def om_build(self):
        env = self.deployment_environment
        frontend_url = os.environ.get("FRONTEND_URL", "")

        # Common env vars for all Lambdas that need MongoDB + JWT
        db_env = {
            "MONGODB_URI": os.environ.get("MONGODB_URI", ""),
            "MONGODB_DATABASE": "business-service",
            "JWT_SECRET_KEY": os.environ.get("JWT_SECRET_KEY", ""),
            "CUSTOM_TOOL_AUTHORING_ENABLED": os.environ.get(
                "CUSTOM_TOOL_AUTHORING_ENABLED",
                "true" if env in {"local", "dev", "development"} else "false",
            ),
            "CONTEXT_ENGINE_API_KEY": os.environ.get(
                "CONTEXT_ENGINE_API_KEY",
                os.environ.get("CE_API_KEY", ""),
            ),
            "INTERNAL_SERVICE_API_KEY": os.environ.get(
                "INTERNAL_SERVICE_API_KEY",
                "",
            ),
            "FRONTEND_URL": frontend_url,
        }

        # ── Health Check (lightweight) ────────────────────────────────
        health = self.create_lambda("HealthCheck", code="src/api/health_check",
                                    timeout=10, memory_size=256, extra_env=db_env)

        self.api.root.add_method("GET", self._integration(health))
        self.api.root.add_resource("health").add_method("GET", self._integration(health))

        # ── Auth ──────────────────────────────────────────────────────
        auth = self.create_lambda("Auth", code="src/api/auth",
                                  timeout=15, extra_env=db_env)
        # Future: auth.grant_ses_send()  # When migrating from SMTP to SES
        self.add_proxy_route(self.v1, "auth", auth)

        # ── Business ──────────────────────────────────────────────────
        business = (
            self.create_lambda("Business", code="src/api/business",
                               timeout=30, extra_env=db_env)
            .grant_s3_read_write(os.environ.get("S3_BUCKET", "ominsights-documents-prod"))
        )
        self.add_proxy_route(self.v1, "businesses", business)

        # ── Documents ─────────────────────────────────────────────────
        documents = (
            self.create_lambda("Documents", code="src/api/documents",
                               timeout=30, extra_env=db_env)
            .grant_s3_read_write(os.environ.get("S3_BUCKET", "ominsights-documents"))
        )
        # Documents routes are under /v1/businesses/me/documents/*
        # They share the businesses proxy — OR we can add a dedicated route:
        # self.add_proxy_route(self.v1, "documents", documents)

        # ── Knowledge Base ────────────────────────────────────────────
        kb = self.create_lambda("KnowledgeBase", code="src/api/knowledge_base",
                                timeout=30, extra_env=db_env)
        # Internal route for Context Engine (no auth)
        self.add_proxy_route(self.v1, "business", kb)

        # ── Admin ─────────────────────────────────────────────────────
        admin = self.create_lambda("Admin", code="src/api/admin",
                                   timeout=30, extra_env=db_env)
        self.add_proxy_route(self.v1, "admin", admin)

        # ── AI Query Proxy ────────────────────────────────────────────
        # REST API path: keep Lambda and integration timeouts aligned for longer CE runs.
        query = self.create_lambda("Query", code="src/api/query",
                                   timeout=60, extra_env={
                                       **db_env,
                                       "CONTEXT_ENGINE_URL": os.environ.get("CONTEXT_ENGINE_URL", ""),
                                   })
        self.add_proxy_route(self.v1, "query", query, integration_timeout=Duration.seconds(60))

        # ── Chat Sessions ────────────────────────────────────────────
        sessions = self.create_lambda("Sessions", code="src/api/sessions",
                                      timeout=30, extra_env=db_env)
        self.add_proxy_route(self.v1, "sessions", sessions)

        # ── Scheduled empty-session cleanup ──────────────────────────
        session_cleanup = self.create_lambda("SessionCleanup", code="src/api/session_cleanup",
                                             timeout=60, memory_size=512, extra_env=db_env)
        self.add_proxy_route(self.v1, "session-cleanup", session_cleanup)
        events.Rule(
            self,
            "SessionCleanupSchedule",
            schedule=events.Schedule.rate(Duration.hours(6)),
            targets=[
                targets.LambdaFunction(
                    session_cleanup.handler,
                    event=events.RuleTargetInput.from_object({
                        "detail": {
                            "job": "chat_session_cleanup",
                            "max_delete": 500,
                            "older_than_hours": 24,
                        }
                    }),
                )
            ],
        )

        # ── Future: Billing (Stripe/Razorpay) ─────────────────────────
        # billing = (
        #     self.create_lambda("Billing", code="src/api/billing", timeout=15, extra_env={
        #         **db_env,
        #         "STRIPE_SECRET_KEY": os.environ.get("STRIPE_SECRET_KEY", ""),
        #     })
        #     .grant_secrets_read("ominsights/billing/")
        # )
        # self.add_proxy_route(self.v1, "billing", billing)

        # ── Future: SQS Consumer (Document Processing) ────────────────
        # doc_processor = (
        #     self.create_lambda("DocProcessor", code="src/events/sqs/doc_processing",
        #                        timeout=120, memory_size=1024, extra_env=db_env)
        #     .grant_s3_read_write("ominsights-documents")
        #     .register_sqs_source(doc_processing_queue)
        # )

    @staticmethod
    def _integration(lambda_construct: OmLambda):
        """Shorthand for Lambda integration."""
        from aws_cdk import aws_apigateway as apigw
        return apigw.LambdaIntegration(lambda_construct.handler)
