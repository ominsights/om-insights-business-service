"""
Application settings using Pydantic Settings.

Loads configuration from environment variables with sensible defaults.
"""

import json
import os
from functools import lru_cache
from typing import Optional

import boto3
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
	"""Application settings loaded from environment variables."""
	
	model_config=SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False, extra="ignore", )
	
	# Environment
	environment: str="dev"
	log_level: str="INFO"
	debug: bool=False
	service_name: str="business-service"
	
	# MongoDB Configuration
	mongodb_uri: Optional[str]=None
	mongodb_secret_name: Optional[str]=None
	mongodb_database: str="business-service"  # Business service owns this database
	
	# Collection Names - Business Domain
	businesses_collection: str="businesses"
	
	# Collection Names - User/Auth Domain
	users_collection: str="users"
	sessions_collection: str="sessions"
	otp_codes_collection: str="otp_codes"
	
	# OTP Configuration (email OTP for auth)
	otp_length: int=6
	otp_expiry_minutes: int=10
	otp_max_attempts: int=3
	
	# JWT / OIDC Configuration
	jwt_secret_key: Optional[str]=None
	jwt_secret_name: Optional[str]=None
	jwt_private_key: Optional[str]=None
	jwt_public_key: Optional[str]=None
	jwt_algorithm: str="HS256"
	jwt_issuer: str="http://localhost:8005"
	jwt_audience: str="ominsights-clients"
	jwt_key_id: str="ominsights-default"
	access_token_expire_minutes: int=1440  # 24 hours
	refresh_token_expire_days: int=7
	
	# Email Configuration (SMTP)
	smtp_host: str="smtp.gmail.com"
	smtp_port: int=587
	smtp_user: Optional[str]=None
	smtp_password: Optional[str]=None
	from_email: str="noreply@ominsights.in"
	from_name: str="OmInsights"
	
	# Business Configuration
	default_domain: str="all"
	default_subdomain: str="general"
	
	# AWS Configuration (for Lambda)
	aws_region: str="ap-south-1"
	document_processing_input_queue_url: Optional[str]=None
	
	# OpenAI Configuration (for AI enrichment)
	openai_api_key: Optional[str]=None
	openai_model: str="gpt-4o-mini"

	# Frontend / public ingress configuration
	frontend_url: Optional[str]=None
	
	# Enrichment Configuration
	enrichment_timeout_seconds: int=300
	max_pages_to_crawl: int=5
	max_file_size_mb: int=10
	max_files_per_business: int=5
	max_custom_tools_per_business: int=5
	
	# File Storage
	# Storage: "s3" (default for prod/dev) or "local" (only for ENVIRONMENT=local).
	# Override via FILE_STORAGE_TYPE env var.
	file_storage_type: str="s3"
	s3_bucket_name: str="ominsights-documents"
	local_upload_dir: str="./uploads/documents"
	
	# Context Engine (for cache invalidation on document changes)
	context_engine_url: str="http://localhost:8000"
	
	# MCP Server (for cache invalidation on tool changes)
	mcp_server_url: str="http://localhost:8001"
	
	@property
	def is_production(self) -> bool:
		"""Check if running in production environment."""
		return self.environment.lower() in {"prod", "production"}


@lru_cache
def get_settings() -> Settings:
	"""
	Get cached settings instance.
	
	Uses lru_cache to ensure settings are only loaded once.
	"""
	settings=Settings()
	settings.mongodb_uri=settings.mongodb_uri or _resolve_secret_env_value(settings.mongodb_secret_name)
	settings.jwt_secret_key=settings.jwt_secret_key or _resolve_secret_env_value(settings.jwt_secret_name)
	return settings


@lru_cache
def _resolve_secret_env_value(secret_name: Optional[str]) -> Optional[str]:
	if not secret_name:
		return None
	region=os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1"
	client=boto3.client("secretsmanager", region_name=region)
	payload=client.get_secret_value(SecretId=secret_name).get("SecretString", "")
	if not payload:
		return None
	try:
		data=json.loads(payload)
		if isinstance(data, dict):
			return data.get("value") or data.get("secret") or payload
	except json.JSONDecodeError:
		pass
	return payload
