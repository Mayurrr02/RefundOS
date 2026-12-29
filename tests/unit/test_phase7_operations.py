"""Unit tests for Phase 7 notification redaction, templates, metrics, and alerts."""

import pytest
from refundos_api.metrics import MetricsRegistry, evaluate_operational_alerts
from refundos_api.services.notifications import (
    redact_notification_payload,
    render_notification_template,
)
from refundos_database import NotificationEventType

pytestmark = pytest.mark.unit


def test_notification_payload_redaction_and_html_escaping() -> None:
    raw = {
        "refund_request_id": "req-1<script>alert(1)</script>",
        "status": "approved",
        "authorization_id": "secret-auth-id",
        "password_hash": "argon2-secret",
        "access_token": "jwt-secret",
        "nested": {"webhook_secret": "whsec", "note": "<b>ok</b>"},
    }
    cleaned = redact_notification_payload(raw)
    assert "authorization_id" not in cleaned
    assert "password_hash" not in cleaned
    assert "access_token" not in cleaned
    assert "webhook_secret" not in cleaned["nested"]
    assert "<script>" not in cleaned["refund_request_id"]
    assert "&lt;script&gt;" in cleaned["refund_request_id"]

    subject, body = render_notification_template(
        NotificationEventType.REFUND_APPROVED.value,
        cleaned,
    )
    assert subject == "Refund request approved"
    assert "<script>" not in body


def test_metrics_registry_and_operational_alerts() -> None:
    reg = MetricsRegistry()
    reg.inc("http_requests_total", 3)
    reg.observe_latency("http_request", 10.0)
    reg.observe_latency("http_request", 20.0)
    counters, avg = reg.snapshot()
    assert counters["http_requests_total"] == 3
    assert avg["http_request"] == 15.0

    prom = reg.render_prometheus()
    assert "http_requests_total 3" in prom
    assert "http_request_avg_ms 15.0" in prom

    alerts = evaluate_operational_alerts(
        reconciliation_backlog=2,
        dead_letter_notifications=1,
        failed_executions=1,
        api_5xx_count=1,
    )
    codes = {a.code for a in alerts}
    assert codes == {
        "reconciliation_backlog_nonzero",
        "notification_dead_letter_nonzero",
        "refund_execution_failures",
        "api_server_errors",
    }


async def test_smtp_delivery_and_failure_redaction() -> None:
    from unittest.mock import patch

    from pydantic import SecretStr
    from refundos_api.config import Settings
    from refundos_api.services.notifications import get_email_transport

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://localhost/test",
        redis_url="redis://localhost",
        environment="staging",
        auth_token_secret=SecretStr("a" * 40),
        smtp_host="smtp.example.test",
        smtp_username="sender",
        smtp_password=SecretStr("test-password"),
        smtp_from="sender@example.test",
    )
    transport = get_email_transport(settings)
    with patch("smtplib.SMTP_SSL") as smtp:
        client = smtp.return_value.__enter__.return_value
        await transport.send_email(to_email="user@example.test", subject="Status", body="Done")
        client.login.assert_called_once_with("sender", "test-password")
        message = client.send_message.call_args.args[0]
        assert message["To"] == "user@example.test"
        assert message["From"] == "sender@example.test"
        assert message.get_content().strip() == "Done"
        client.send_message.side_effect = OSError("private provider details")
        with pytest.raises(RuntimeError, match="^SMTP delivery failed$"):
            await transport.send_email(to_email="user@example.test", subject="Status", body="Done")
