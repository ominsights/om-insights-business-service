from types import SimpleNamespace

import pytest

from adapters.email_adapter import EmailAdapter, EmailAdapterError


class _FakeSMTP:
    def __init__(self, *_args, **_kwargs):
        self.args = (_args, _kwargs)
        self.sent = []
        self.started = False
        self.logged_in = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def starttls(self):
        self.started = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def sendmail(self, from_addr, to_addr, payload):
        self.sent.append((from_addr, to_addr, payload))
        return {}


@pytest.mark.asyncio
async def test_send_otp_returns_true_without_smtp_config(monkeypatch):
    provider = EmailAdapter(
        SimpleNamespace(
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user=None,
            smtp_password=None,
        ),
    )
    result = await provider.send_otp("user@example.com", "123456", user_name="Dev")

    assert result is True


@pytest.mark.asyncio
async def test_send_otp_requires_smtp_credentials_in_strict_env():
    provider = EmailAdapter(
        SimpleNamespace(
            environment="prod",
            is_local_development=False,
            is_strict_environment=True,
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user=None,
            smtp_password=None,
        ),
    )

    with pytest.raises(EmailAdapterError, match="SMTP credentials"):
        await provider.send_otp("user@example.com", "123456", user_name="Prod")


@pytest.mark.asyncio
async def test_send_otp_sends_message_when_smtp_configured(monkeypatch):
    instance = _FakeSMTP()
    monkeypatch.setattr(
        "adapters.email_adapter.smtplib.SMTP",
        lambda *a, **k: instance,
    )

    provider = EmailAdapter(
        SimpleNamespace(
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user="noreply@local",
            smtp_password="pass",
            from_email="noreply@ominsights.in",
            from_name="OmInsights",
        ),
    )
    result = await provider.send_otp("user@example.com", "654321", "User")

    assert result is True
    assert instance.started is True
    assert instance.logged_in == ("noreply@local", "pass")
    assert instance.sent and instance.sent[0][1] == "user@example.com"


@pytest.mark.asyncio
async def test_send_welcome_email_returns_false_if_smtp_send_fails(monkeypatch):
    def _smtp_factory(*_args, **_kwargs):
        class FailingSMTP:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def starttls(self):
                pass

            def login(self, _u, _p):
                pass

            def sendmail(self, *_args, **_kwargs):
                raise RuntimeError("smtp down")

        return FailingSMTP()

    monkeypatch.setattr("adapters.email_adapter.smtplib.SMTP", _smtp_factory)

    provider = EmailAdapter(
        SimpleNamespace(
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_user="noreply@local",
            smtp_password="pass",
            from_email="noreply@ominsights.in",
            from_name="OmInsights",
        ),
    )
    result = await provider.send_welcome_email("user@example.com", "User")

    assert result is False
