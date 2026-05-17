from datetime import timedelta
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from security.jwt_provider import JWTProvider


def _settings_for(**overrides):
    config = {
        "jwt_algorithm": "HS256",
        "jwt_issuer": "https://auth.example.com/",
        "jwt_audience": "ominsights",
        "jwt_key_id": "unit-kid",
        "jwt_secret_key": "super-secret",
        "jwt_private_key": None,
        "jwt_public_key": None,
    }
    config.update(overrides)
    return SimpleNamespace(**config)


def test_hs256_encode_decode_roundtrip():
    provider = JWTProvider(_settings_for())
    payload = {"sub": "user-1", "role": "owner"}

    token = provider.encode(payload, timedelta(minutes=5), token_type="access")
    decoded = provider.decode(token)

    assert decoded["sub"] == "user-1"
    assert decoded["type"] == "access"
    assert decoded["iss"] == "https://auth.example.com"


def test_hs256_decode_checks_expected_type():
    provider = JWTProvider(_settings_for())
    token = provider.encode({"sub": "user-1"}, timedelta(minutes=5), token_type="refresh")

    assert provider.decode(token, expected_type="refresh") is not None
    assert provider.decode(token, expected_type="access") is None


def test_hs256_get_jwks_returns_empty_list():
    provider = JWTProvider(_settings_for())
    assert provider.get_jwks() == {"keys": []}


def test_hs256_requires_secret_for_signing():
    provider = JWTProvider(_settings_for(jwt_secret_key=""))  # missing key

    with pytest.raises(ValueError, match="JWT_SECRET_KEY is required"):
        provider.encode({"sub": "u1"}, timedelta(minutes=1), token_type="access")


def _rsa_settings(private_key_pem: str, public_key_pem: str):
    return _settings_for(
        jwt_algorithm="RS256",
        jwt_private_key=private_key_pem,
        jwt_public_key=public_key_pem,
    )


def _rsa_keypair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


def test_rs256_encode_decode_roundtrip_and_jwks():
    private_pem, public_pem = _rsa_keypair()
    provider = JWTProvider(_rsa_settings(private_pem, public_pem))
    token = provider.encode({"sub": "user-2"}, timedelta(minutes=15), token_type="access")
    decoded = provider.decode(token)

    jwks = provider.get_jwks()
    assert decoded["sub"] == "user-2"
    assert isinstance(jwks["keys"], list) and len(jwks["keys"]) == 1
    assert jwks["keys"][0]["use"] == "sig"
    assert jwks["keys"][0]["alg"] == "RS256"
    assert jwks["keys"][0]["kid"] == "unit-kid"


def test_rs256_get_openid_configuration_maps_from_issuer():
    private_pem, public_pem = _rsa_keypair()
    provider = JWTProvider(_rsa_settings(private_pem, public_pem))
    config = provider.get_openid_configuration()

    assert config["issuer"] == "https://auth.example.com"
    assert config["jwks_uri"] == "https://auth.example.com/.well-known/jwks.json"
    assert config["id_token_signing_alg_values_supported"] == ["RS256"]


def test_rs256_accepts_escaped_newlines_in_pem_keys():
    private_pem, public_pem = _rsa_keypair()
    escaped = private_pem.replace("\n", "\\n"), public_pem.replace("\n", "\\n")
    provider = JWTProvider(_rsa_settings(escaped[0], escaped[1]))

    token = provider.encode({"sub": "user-3"}, timedelta(minutes=10), token_type="access")
    assert provider.decode(token)["sub"] == "user-3"


def test_rs256_missing_private_key_is_rejected_for_signing():
    private_pem, public_pem = _rsa_keypair()
    with pytest.raises(ValueError, match="JWT_PRIVATE_KEY is required"):
        JWTProvider(_rsa_settings(None, public_pem)).encode({"sub": "x"}, timedelta(minutes=1), token_type="access")
