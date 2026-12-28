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


def ledger_projection_check(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Recompute the projection from the lines and fail the run when they disagree (epic E31, ADR-0040).

    E29 made the statements read `fin.account_rollup` and shipped a witness for it, `fin.verify_account_rollup`, plus a
    route an operator can call. Nothing called it on a schedule, which left the same hole E11 was built to close: the
    control existed and nobody remembered it. This handler is the witness with a clock.

    It **reports and fails; it never repairs**. Repair is `fin.rebuild_account_rollup`, which the runtime role cannot even
    execute (ADR-0038) — an application that rebuilds its own projection can hide its own drift, and then this handler
    would be checking that the application had run its repair.

    In the healthy case the detail still says what was checked: how many accounts, how many projected rows, as of when.
    A run that says nothing cannot be told apart from a run that looked at nothing.
    """
    from app.finance import reporting

    check = reporting.verify_projection(tenant_id)
    result: dict[str, Any] = {
        "as_of": check.as_of.isoformat(),
        "consistent": check.consistent,
        "accounts_with_drift": check.accounts_with_drift,
        "projection_rows": check.projection_rows,
        "company_projections_checked": check.company_projections_checked,
        "company_projection_rows": check.company_projection_rows,
    }
    if check.consistent:
        return result

    result["drift"] = [
        {
            "account": row.account_code,
            "projected_debit": str(row.projected_debit),
            "ledger_debit": str(row.ledger_debit),
            "projected_credit": str(row.projected_credit),
            "ledger_credit": str(row.ledger_credit),
            "projected_lines": row.projected_lines,
            "ledger_lines": row.ledger_lines,
        }
        for row in check.drift
    ]
    # Both figures on the alarm, because "an account drifted" sends somebody to a database, and "1010: projected
    # debit 0, ledger debit 800" sends them to the morning's restore — the only two causes there are.
    named = "; ".join(
        f"{f'company {row.company_id}' if row.company_id is not None else 'legacy'} "
        f"{row.account_code or '?'}: projected debit {row.projected_debit} credit {row.projected_credit} "
        f"({row.projected_lines} lines), ledger debit {row.ledger_debit} credit {row.ledger_credit} "
        f"({row.ledger_lines} lines)"
        for row in check.drift[:10]
    )
    raise HandlerFailure(
        "PROJECTION-DRIFT",
        f"{check.accounts_with_drift} account(s) whose projection disagrees with the ledger as of "
        f"{check.as_of.isoformat()}: {named}"
        + (" …" if check.drift_truncated else "")
        + ". The statements read the projection, so they are wrong too; rebuild is an operator's act "
        "(fin.rebuild_account_rollup).",
    ) from None


def role_reconcile(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Do the tenant's system roles still hold what the permission catalogue grants them? (epic E34, ADR-0043)

    `seed_system_roles` runs once, at provisioning, so a release that adds a permission leaves every existing
    installation's roles behind: the route answers 403 and the permission exists everywhere except on the role that
    should hold it (E29 filed it as D-106). This handler is the control that notices on a schedule instead of on the
    day somebody needs the feature.

    It **reports and fails; it never repairs.** Repair is `POST /identity/roles/reconcile`, which needs a human with
    `identity.role.manage`; an application granting itself permissions on a timer is an application that can escalate
    without anybody deciding to.

    The healthy detail still says what was examined — how many roles, against how many catalogue permissions — because
    a run that examined nothing must not read like a run that found nothing.
    """
    from app.platform.identity import reconcile

    report = reconcile.plan(tenant_id)
    result: dict[str, Any] = {
        "roles_checked": report.roles_checked,
        "permissions_expected": report.permissions_expected,
        "missing_grants": report.missing_count,
        "unexpected_grants": report.unexpected_count,
        "retired_grants": report.retired_count,
        "unknown_grants": report.unknown_count,
    }
    if report.consistent:
        return result

    result["gaps"] = [
        {
            "role": gap.role_code,
            "missing": list(gap.missing),
            "unexpected": list(gap.unexpected),
            "retired": list(gap.retired),
            "unknown": list(gap.unknown),
        }
        for gap in report.gaps
    ]
    if report.missing_count:
        raise HandlerFailure(
            "ROLE-DRIFT",
            f"{report.missing_count} catalogue permission(s) missing from this tenant's system roles: "
            f"{report.describe()}. An upgraded installation keeps the grants it was provisioned with; repair is an "
            "operator's act (POST /identity/roles/reconcile, identity.role.manage).",
        ) from None
    raise HandlerFailure(
        "ROLE-DRIFT",
        f"{report.unexpected_count} stale grant(s) on this tenant's roles: {report.describe()}. "
        f"{report.retired_count} of them name a permission this installation retired, and only a person may remove "
        "those (POST /identity/roles/revoke-grants, identity.role.manage); "
        f"{report.unknown_count} name a code this build has never heard of, which usually belongs to a newer "
        "release and is not removed on this build's word.",
    ) from None


def gap_report(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Report immutable, reasoned skips; transactional allocations and skips commit atomically (E49.3)."""
    from app.finance import numbering
    from app.platform.identity.permissions import Permission
    from app.platform.notifications import service as notifications
    from app.platform.notifications.templates import TemplateCode

    report = numbering.gap_report(tenant_id)
    if report["gap_count"]:
        notifications.notify(
            tenant_id,
            code=TemplateCode.NUMBERING_GAPS,
            data={
                "company_count": report["company_count"],
                "gap_count": report["gap_count"],
                "report_key": report["report_key"],
            },
            dedupe_key=f"numbering-gaps:{tenant_id}:{report['report_key']}",
            permission=Permission.NUMBERING_MANAGE,
        )
    return {
        "gap_count": report["gap_count"],
        "company_count": report["company_count"],
        "report_key": report["report_key"],
        "truncated": report["truncated"],
    }


def ledger_stats_check(tenant_id: uuid.UUID) -> dict[str, Any]:
    """Does the planner hold statistics for the tables the reports read? (epic E41, ADR-0050)

    D-110 was filed by E32 as a variance in the drill-down and closed here as a deployment fact: with no statistics for
    `fin.journal_entry` the same query plans as a nested loop driven by every entry the tenant owns — 550,000 probes
    for 2,000 rows — and costs **1,132 ms** against **33.7 ms** on the same book (600,000 entries / 1,200,000 lines,
    `evidence/platform/stats_freshness.txt`). `pg_dump` does not carry statistics, and nothing in this product runs
    `ANALYZE` after a load, so the state is reachable by two routine operations: a bulk import, and restoring a copy to
    read from.

    It **reports and fails; it never repairs.** Repair is `ANALYZE fin.journal_entry, fin.journal_line,
    fin.account_rollup` — the deployment runbook, `DEPLOYMENT.md` — which needs a role that may analyse the tables and
    a person who decided to. A handler that gathers its own statistics runs a maintenance operation on a timer inside
    the application's transaction budget, and would hide the fact that the book had arrived without them.

    The healthy detail still says what was examined. And the answer is a property of the *database*, not of the tenant:
    every tenant shares these three tables, so a tenant whose run fails is being told about the installation. That is
    stated rather than worked around — a control that reported per tenant would have to pretend the tables were per
    tenant too.
    """
    from app.finance import reporting

    try:
        tables = reporting.book_statistics(tenant_id)
    except LookupError as missing:
        raise HandlerFailure("STATS-UNAVAILABLE", f"cannot examine the book: {missing}") from None

    unmeasured = [table for table in tables if table.unmeasured]
    behind = [table for table in tables if table.behind]
    result: dict[str, Any] = {
        "tables_examined": [table.table for table in tables],
        "rows_examined": sum(table.live_rows for table in tables),
        "never_analyzed": [table.table for table in tables if not table.analyzed],
        # Reported, not failed on: E41 measured this state at 10× and 100× under-count and found no cost. A run that
        # failed here would be a guess the measurement refused.
        "behind": [
            {
                "table": table.table,
                "modified_since_analyze": table.modified_since_analyze,
                "autovacuum_allows": table.owes_analyze,
            }
            for table in behind
        ],
    }
    if not unmeasured:
        return result

    result["unmeasured"] = [table.table for table in unmeasured]
    raise HandlerFailure(
        "STATS-MISSING",
        f"{len(unmeasured)} table(s) the reports read have never been analysed: "
        + "; ".join(table.describe() for table in unmeasured)
        + ". The drill-down is planned from them, and E41 measured that state at 30-36x its analysed cost "
        "(1,132 ms against 33.7 ms on 600,000 entries). Repair is ANALYZE on those tables "
        '(DEPLOYMENT.md, "After a bulk load or a restore") — an operator\'s act, which this run does not perform.',
    )


HANDLERS: dict[str, Callable[[uuid.UUID], dict[str, Any]]] = {
    "CONTROL_RECONCILE": control_reconcile,
    "NOTIFY_DELIVER": notify_deliver,
    "WATCH_SCHEDULE": watch_schedule,
    "LEDGER_PROJECTION_CHECK": ledger_projection_check,
    "ROLE_RECONCILE": role_reconcile,
    "LEDGER_STATS_CHECK": ledger_stats_check,
    "GAP_REPORT": gap_report,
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
    "gap_report",
    "handler_for",
    "ledger_projection_check",
    "ledger_stats_check",
    "notify_deliver",
    "role_reconcile",
    "watch_schedule",
]
