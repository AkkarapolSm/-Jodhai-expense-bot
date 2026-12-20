import pytest
from fastapi import HTTPException

from app.routers import email_webhook


class UpdateQuery:
    def __init__(self, updates):
        self.updates = updates

    def update(self, payload):
        self.updates.append(payload)
        return self

    def eq(self, _column, _value):
        return self

    def execute(self):
        return self


class FakeSupabase:
    def __init__(self):
        self.updates = []

    def table(self, _name):
        return UpdateQuery(self.updates)


def test_pending_notification_is_sent_and_recorded(monkeypatch):
    sent = []
    supabase = FakeSupabase()
    monkeypatch.setattr(
        email_webhook,
        "push_tx_notification",
        lambda user_id, transaction, confidence: sent.append(transaction["id"]),
    )

    status = email_webhook._send_pending_line_notification(
        supabase,
        "line-user",
        {"id": "tx-1", "line_notified_at": None},
        0.9,
    )

    assert status == "sent"
    assert sent == ["tx-1"]
    assert "line_notified_at" in supabase.updates[0]


def test_already_notified_transaction_is_not_sent_again(monkeypatch):
    supabase = FakeSupabase()
    monkeypatch.setattr(
        email_webhook,
        "push_tx_notification",
        lambda *_args: pytest.fail("notification should not be sent twice"),
    )

    status = email_webhook._send_pending_line_notification(
        supabase,
        "line-user",
        {"id": "tx-1", "line_notified_at": "2026-12-20T01:00:00+00:00"},
        0.9,
    )

    assert status == "already_sent"
    assert supabase.updates == []


def test_failed_line_push_returns_retryable_error(monkeypatch):
    supabase = FakeSupabase()
    monkeypatch.setattr(
        email_webhook,
        "push_tx_notification",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("LINE API unavailable")),
    )

    with pytest.raises(HTTPException) as exc_info:
        email_webhook._send_pending_line_notification(
            supabase,
            "line-user",
            {"id": "tx-1", "line_notified_at": None},
            0.9,
        )

    assert exc_info.value.status_code == 502
    assert supabase.updates == []
