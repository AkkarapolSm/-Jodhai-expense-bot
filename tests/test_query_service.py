from datetime import datetime, timezone

from app.services import query_service


class FakeQuery:
    def __init__(self, data):
        self.data = data

    def select(self, _columns):
        return self

    def eq(self, _column, _value):
        return self

    def execute(self):
        return self


class FakeSupabase:
    def __init__(self, account_rows):
        self.account_rows = account_rows

    def rpc(self, _name, _params):
        return FakeQuery([])

    def table(self, _name):
        return FakeQuery(self.account_rows)


def test_summary_includes_available_balance_in_flex_bubble(monkeypatch):
    monkeypatch.setattr(
        query_service,
        "get_supabase",
        lambda: FakeSupabase(
            [
                {"current_balance": 712.13},
                {"current_balance": None},
            ]
        ),
    )

    start = datetime(2026, 12, 20, tzinfo=timezone.utc)
    summary = query_service.get_user_summary("user-1", start, start)
    bubble = query_service.build_summary_flex_bubble("สรุปวันนี้", summary)

    assert summary["total_balance"] == 712.13
    assert "712.13 ฿" in str(bubble)


def test_summary_balance_is_unknown_when_no_account_has_a_balance(monkeypatch):
    monkeypatch.setattr(
        query_service,
        "get_supabase",
        lambda: FakeSupabase([{"current_balance": None}]),
    )

    start = datetime(2026, 12, 20, tzinfo=timezone.utc)
    summary = query_service.get_user_summary("user-1", start, start)
    bubble = query_service.build_summary_flex_bubble("สรุปวันนี้", summary)

    assert summary["total_balance"] is None
    assert "ยังไม่มีข้อมูล" in str(bubble)
