"""Secret resolution helpers for Business Service settings.

Keep AWS SDK imports out of `config.settings` so simple settings construction,
tests, and Lambda cold imports do not pay for Secrets Manager wiring unless a
secret name is actually configured.
"""

import json
import os
from functools import lru_cache


@lru_cache
def resolve_secret_env_value(secret_name: str | None) -> str | None:
    """Resolve a Secrets Manager secret string into a settings value.

    Secret payloads may be raw strings or small JSON objects. For JSON payloads,
    prefer conventional `value` or `secret` keys while preserving the raw payload
    as a fallback for backwards-compatible secret shapes.
    """
    if not secret_name:
        return None

    import boto3

    region = os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "ap-south-1"
    client = boto3.client("secretsmanager", region_name=region)
    payload = client.get_secret_value(SecretId=secret_name).get("SecretString", "")
    if not payload:
        return None
    try:
        data = json.loads(payload)
        if isinstance(data, dict):
            return data.get("value") or data.get("secret") or payload
    except json.JSONDecodeError:
        pass
    return payload
