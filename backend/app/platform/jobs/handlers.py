"""The handler registry (epic E11).

A job names an **action**, and an action is code that ships with the binary. The registry is closed
and mirrored by `JobAction` and by the CHECK constraint in `98_jobs.sql`, so a tenant cannot declare a
job that nothing implements — the alternative is a scheduler that accepts work and silently does none.

Slice 1 ships one handler, and it is not a new computation: **`CONTROL_RECONCILE`** runs the three
reconciliations the earlier epics built and **fails the run when any of them disagrees**. A control
that only runs when a person remembers is a control that runs after that person has gone home; a
nightly run whose *status* is the alarm is the cheapest possible version of the right thing.

A note on repeating a run, because the delivery guarantee is at-least-once (ADR-0020 §1): a handler
must be safe to run twice. This one is read-only. A handler that writes would have to use the ledger's
own idempotency key (E04) rather than trusting the scheduler for exactly-once, which it does not give.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from app.finance import ap, ar
from app.finance import service as fin
from app.platform.errors import AppError, ErrorCode
from app.procurement import grir


class HandlerFailure(Exception):
    """A handler's verdict: this run failed, and here is the code and the sentence."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def control_reconcile(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Reconcile every declared subledger against the ledger. Disagreeing is a failure.

    An **undeclared** control account is not a failure: it means the tenant has not asked for that
    subledger, exactly as the close step records `SKIPPED` rather than guessing. The verdict is
    recorded in the run's detail, so "nothing to check" is visible and is not confused with "checked,
    fine".
    """
    result: dict[str, Any] = {"checks": {}, "problems": []}

    try:
        ap_recon = ap.reconciliation(tenant_id)
        result["checks"]["payables"] = {
            "status": "RECONCILED" if ap_recon.reconciled else "DIFFERENT",
            "su_ledger_open": str(ap_recon.subledger_open),
            "ledger_balance": str(ap_recon.ledger_balance),
            "difference": str(ap_recon.difference),
        }
        if not ap_recon.reconciled:
            result["problems"].append(
                f"payables differ by {ap_recon.difference} "
                f"(subledger {ap_recon.subledger_open}, ledger {ap_recon.ledger_balance})"
            )
    except AppError as exc:
        if exc.code is not ErrorCode.FIN_AP_CONTROL_MISSING:
            raise HandlerFailure(exc.code.value, exc.detail) from exc
        result["checks"]["payables"] = {"status": "SKIPPED", "reason": exc.detail}

    try:
        ar_recon = ar.reconciliation(tenant_id)
        result["checks"]["receivables"] = {
            "status": "RECONCILED" if ar_recon.reconciled else "DIFFERENT",
            "su_ledger_open": str(ar_recon.subledger_open),
            "ledger_balance": str(ar_recon.ledger_balance),
            "difference": str(ar_recon.difference),
        }
        if not ar_recon.reconciled:
            result["problems"].append(
                f"receivables differ by {ar_recon.difference} "
                f"(subledger {ar_recon.subledger_open}, ledger {ar_recon.ledger_balance})"
            )
    except AppError as exc:
        if exc.code is not ErrorCode.FIN_AR_CONTROL_MISSING:
            raise HandlerFailure(exc.code.value, exc.detail) from exc
        result["checks"]["receivables"] = {"status": "SKIPPED", "reason": exc.detail}

    grir_recon = grir.reconcile(tenant_id)
    if not grir_recon.declared:
        result["checks"]["gr_ir"] = {"status": "SKIPPED", "reason": "no GR/IR account declared"}
    else:
        result["checks"]["gr_ir"] = {
            "status": "RECONCILED" if grir_recon.agrees else "DIFFERENT",
            "ledger_balance": str(grir_recon.ledger_balance),
            "schedule_value": str(grir_recon.schedule_value),
            "difference": str(grir_recon.difference),
            "open_lines": grir_recon.lines,
        }
        if not grir_recon.agrees:
            result["problems"].append(
                f"GR/IR differs by {grir_recon.difference} "
                f"(ledger {grir_recon.ledger_balance}, schedule {grir_recon.schedule_value})"
            )

    # The period count is context, not a check: a run that reports "0 posted entries" is a tenant that
    # has not started, and an operator reading the run list should be able to tell that apart.
    result["posted_entries"] = fin.count_posted(tenant_id)

    if result["problems"]:
        raise HandlerFailure("CONTROL-UNRECONCILED", "; ".join(result["problems"]))
    return result


def notify_deliver(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Send the tenant's due notification deliveries (epic E12).

    A thin import on purpose: the notifications module owns the sweep, the channels and the delivery
    log, and the scheduler owns **when** it happens and **how often it is retried**. Composing them is
    the whole point — a second retry loop for messaging would be a second set of backoff rules to
    disagree with the first.
    """
    from app.platform.notifications import service as notifications

    return notifications.handler(tenant_id)


def watch_schedule(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Announce the tenant's jobs that were due and never dispatched (epic E13).

    This is the handler that notices a **silence**: the run did not fail, it did not happen. It reports
    rather than fails — a watchdog whose status is the alarm would join the loop it exists to break — and
    the announcement is one message per due instant, through E12.
    """
    from app.platform.supervision import service as supervision

    return supervision.watchdog(tenant_id)


HANDLERS: dict[str, Callable[[uuid.UUID], dict[str, Any]]] = {
    "CONTROL_RECONCILE": control_reconcile,
    "NOTIFY_DELIVER": notify_deliver,
    "WATCH_SCHEDULE": watch_schedule,
}


def handler_for(action: str) -> Callable[[uuid.UUID], dict[str, Any]]:
    handler = HANDLERS.get(action)
    if handler is None:
        raise KeyError(action)
    return handler


__all__ = [
    "HANDLERS",
    "HandlerFailure",
    "control_reconcile",
    "handler_for",
    "notify_deliver",
    "watch_schedule",
]
