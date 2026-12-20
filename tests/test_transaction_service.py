from datetime import datetime, timedelta, timezone

from app.parsers.models import ParsedTransaction
from app.services import transaction_service


class DuplicateQuery:
    data = [{"id": "existing-transaction"}]

    def select(self, _columns):
        return self

    def eq(self, _column, _value):
        return self

    def limit(self, _count):
        return self

    def execute(self):
        return self


class DuplicateSupabase:
    def table(self, _name):
        return DuplicateQuery()


class AccountQuery:
    def __init__(self, account, updates):
        self.data = [account]
        self.updates = updates

    def select(self, _columns):
        return self

    def eq(self, _column, _value):
        return self

    def limit(self, _count):
        return self

    def update(self, payload):
        self.updates.append(payload)
        return self

    def execute(self):
        return self


class AccountSupabase:
    def __init__(self, account):
        self.updates = []
        self.account = account

    def table(self, _name):
        return AccountQuery(self.account, self.updates)


BKK_TZ = timezone(timedelta(hours=7))


def test_duplicate_email_still_refreshes_account_balance(monkeypatch):
    upserted = []
    monkeypatch.setattr(transaction_service, "get_supabase", lambda: DuplicateSupabase())
    monkeypatch.setattr(
        transaction_service,
        "_upsert_account",
        lambda user_id, tx: upserted.append((user_id, tx.current_balance)) or "account-1",
    )
    tx = ParsedTransaction(
        reference_id="duplicate-ref",
        amount=50,
        merchant="Shop",
        current_balance=712.13,
        tx_date=datetime(2026, 12, 20, tzinfo=timezone.utc),
    )

    _, status, _ = transaction_service.save_or_merge_transaction("user-1", tx)

    assert status == "duplicate"
    assert upserted == [("user-1", 712.13)]


def test_account_balance_ignores_older_email(monkeypatch):
    supabase = AccountSupabase(
        {
            "id": "account-1",
            "current_balance": 712.13,
            "balance_as_of": "2026-12-20T04:14:24+07:00",
        }
    )
    monkeypatch.setattr(transaction_service, "get_supabase", lambda: supabase)
    tx = ParsedTransaction(
        amount=20,
        merchant="Shop",
        bank_name="KBank",
        account_no="masked-account",
        current_balance=762.13,
        tx_date=datetime(2026, 12, 20, 3, 31, tzinfo=BKK_TZ),
    )

    transaction_service._upsert_account("user-1", tx)

    assert supabase.updates == []


def test_account_balance_updates_from_newer_email(monkeypatch):
    supabase = AccountSupabase(
        {
            "id": "account-1",
            "current_balance": 762.13,
            "balance_as_of": "2026-12-20T03:31:00+07:00",
        }
    )
    monkeypatch.setattr(transaction_service, "get_supabase", lambda: supabase)
    tx = ParsedTransaction(
        amount=50,
        merchant="Shop",
        bank_name="KBank",
        account_no="masked-account",
        current_balance=712.13,
        tx_date=datetime(2026, 12, 20, 4, 14, tzinfo=BKK_TZ),
    )

    transaction_service._upsert_account("user-1", tx)

    assert supabase.updates[0]["current_balance"] == 712.13
    assert supabase.updates[0]["balance_as_of"] == tx.tx_date.isoformat()
