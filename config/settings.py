"""
Application settings using Pydantic Settings.

Loads configuration from environment variables with sensible defaults.
"""

from functools import lru_cache
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # Environment
    environment: str = "dev"
    log_level: str = "INFO"
    debug: bool = False
    service_name: str = "business-service"

    # MongoDB Configuration
    mongodb_uri: str
    mongodb_database: str = "business-service"  # Business service owns this database

    # Collection Names - Business Domain
    businesses_collection: str = "businesses"
    verifications_collection: str = "verifications"
    phone_mapping_collection: str = "phone_mapping"
    
    # Collection Names - User/Auth Domain
    users_collection: str = "users"
    sessions_collection: str = "sessions"
    otp_codes_collection: str = "otp_codes"

    # Gupshup Configuration (WhatsApp OTP)
    gupshup_api_key: str
    gupshup_app_name: str = "OmInsights"
    gupshup_source_number: Optional[str] = None  # WhatsApp number registered with Gupshup
    gupshup_base_url: str = "https://api.gupshup.io/wa/api/v1"

    # OTP Configuration
    otp_length: int = 6
    otp_expiry_minutes: int = 10
    otp_max_attempts: int = 3

    # JWT Configuration
    jwt_secret_key: str = "your-super-secret-key-change-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 1440  # 24 hours
    refresh_token_expire_days: int = 7

    # Email Configuration (SMTP)
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    from_email: str = "noreply@ominsights.in"
    from_name: str = "OmInsights"

    # Business Configuration
    default_domain: str = "food_beverage"
    default_subdomain: str = "cafe"

    # AWS Configuration (for Lambda)
    aws_region: str = "ap-south-1"
    
    # OpenAI Configuration (for AI enrichment)
    openai_api_key: Optional[str] = None
    openai_model: str = "gpt-4o-mini"
    
    # Enrichment Configuration
    enrichment_timeout_seconds: int = 300
    max_pages_to_crawl: int = 5
    max_file_size_mb: int = 10
    max_files_per_business: int = 5
    
    # File Storage
    file_storage_type: str = "local"  # "s3" or "local"
    s3_bucket_name: str = "ominsights-documents"
    local_upload_dir: str = "./uploads/documents"

    @property
    def is_production(self) -> bool:
        """Check if running in production environment."""
        return self.environment.lower() == "prod"


@lru_cache
def get_settings() -> Settings:
    """
    Get cached settings instance.
    
    Uses lru_cache to ensure settings are only loaded once.
    """
    return Settings()
