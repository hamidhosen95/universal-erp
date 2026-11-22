"""The batch door's HTTP boundary (epic E40, ADR-0049).

No database: the service seam is substituted, so what is under test is the guard, the bound and the receipt — the
things that live on the route rather than in the ledger. The batch's own guarantees (one transaction, one number
range, all-or-nothing) are in `tests/integration/test_batch_posting.py`, where a real ledger can answer.

Three properties are worth a gate:

* **posting is still a different authority from drafting**: a batch that posts anything needs `ENTRY_POST`, exactly
  as `POST /finance/entries` does — a second door must not be a second set of rules;
* **the bound is the schema's**: more than `BATCH_LIMIT` vouchers, or an empty batch, is a 422 before any work;
* **the receipt says what happened**: `requested`, `created`, the range of numbers, and one line per voucher in the
  caller's order, with `created=false` for an idempotent replay.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.finance import api as finance_api
from app.finance import service as fin
from app.finance.schemas import BATCH_LIMIT
from app.platform.identity.principal import AI
from tests.conftest import principal


def _voucher(post: bool = True) -> dict[str, Any]:
    return {
        "entry_date": "2026-11-15",
        "currency": "BDT",
        "description": "a voucher in a batch",
        "post": post,
        "lines": [
            {"account_code": "5000", "debit": "100.0000"},
            {"account_code": "1020", "credit": "100.0000"},
        ],
    }


def _receipt(count: int) -> list[fin.PostedVoucher]:
    """What the ledger would hand back: `count` written vouchers, numbered 1..count, plus one replay."""

    def entry(number: int, status: str = "POSTED") -> SimpleNamespace:
        return SimpleNamespace(id=uuid.uuid4(), entry_no=number, status=status)

    receipts = [fin.PostedVoucher(entry=entry(i + 1), created=True) for i in range(count)]
    receipts.append(fin.PostedVoucher(entry=entry(99), created=False))
    return receipts


@pytest.fixture(autouse=True)
def _stubbed_batch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        finance_api.service, "post_batch", lambda tenant_id, cmd, **kw: _receipt(len(cmd.entries))
    )


def test_a_batch_of_drafts_needs_only_the_drafting_authority(client: TestClient, as_principal: Any) -> None:
    as_principal(principal(actor_type=AI))
    r = client.post("/api/v1/finance/entries/batch", json={"entries": [_voucher(post=False)] * 3})
    assert r.status_code == 201, r.text


def test_a_batch_that_posts_needs_the_posting_authority(client: TestClient, as_principal: Any) -> None:
    """The second door inherits the first door's rule: an AI may draft, a human commits."""
    as_principal(principal(actor_type=AI))
    r = client.post("/api/v1/finance/entries/batch", json={"entries": [_voucher(post=False), _voucher()]})
    assert r.status_code == 403
    assert r.json()["code"] == "AUTH-AI-DENIED"


def test_the_receipt_reports_what_was_created_and_what_was_already_there(
    client: TestClient, as_principal: Any
) -> None:
    as_principal(principal())
    r = client.post("/api/v1/finance/entries/batch", json={"entries": [_voucher()] * 4})
    assert r.status_code == 201
    body = r.json()
    assert body["requested"] == 5  # four sent; the stub also returns one replay
    assert body["created"] == 4
    assert body["first_entry_no"] == 1
    assert body["last_entry_no"] == 4
    assert [v["created"] for v in body["entries"]] == [True, True, True, True, False]
    assert [v["entry_no"] for v in body["entries"]] == [1, 2, 3, 4, 99]
    assert body["entries"][-1]["status"] == "POSTED"


def test_a_batch_over_the_bound_is_refused_before_any_work(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    r = client.post("/api/v1/finance/entries/batch", json={"entries": [_voucher()] * (BATCH_LIMIT + 1)})
    assert r.status_code == 422


def test_an_empty_batch_is_refused(client: TestClient, as_principal: Any) -> None:
    as_principal(principal())
    r = client.post("/api/v1/finance/entries/batch", json={"entries": []})
    assert r.status_code == 422


def test_a_voucher_that_does_not_balance_refuses_the_request(client: TestClient, as_principal: Any) -> None:
    """The balance check is the voucher's own schema, applied to every line of the payload before the service runs."""
    as_principal(principal())
    unbalanced = _voucher()
    unbalanced["lines"] = [
        {"account_code": "5000", "debit": "100.0000"},
        {"account_code": "1020", "credit": "90.0000"},
    ]
    r = client.post("/api/v1/finance/entries/batch", json={"entries": [unbalanced]})
    assert r.status_code == 422
