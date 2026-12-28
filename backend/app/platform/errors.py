"""Error contract (ADR-0011 §5): RFC 9457 problem+json with a stable machine code.

Clients, integrations and AI tools switch on `code`; they must never parse
`detail`. Every code here is part of the public contract.
"""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

PROBLEM_JSON = "application/problem+json"


class ErrorCode(StrEnum):
    """Stable error codes. Adding one is a contract change (ADR-0011)."""

    # --- authentication ---------------------------------------------------
    AUTH_MISSING = "AUTH-MISSING"
    AUTH_INVALID = "AUTH-INVALID"
    AUTH_TOKEN_EXPIRED = "AUTH-TOKEN-EXPIRED"
    AUTH_TOKEN_INVALID = "AUTH-TOKEN-INVALID"
    AUTH_CREDENTIALS_INVALID = "AUTH-CREDENTIALS-INVALID"
    AUTH_ACCOUNT_LOCKED = "AUTH-ACCOUNT-LOCKED"
    AUTH_AI_DENIED = "AUTH-AI-DENIED"
    # --- authorisation ----------------------------------------------------
    AUTH_FORBIDDEN = "AUTH-FORBIDDEN"
    ROLE_UNKNOWN = "ROLE-UNKNOWN"
    #: Epic E44 (ADR-0053): a grant may only be removed through the revocation door when the permission it names was
    #: retired. A live permission is not removed there, and a code this build has never heard of is not either.
    PERMISSION_NOT_RETIRED = "PERMISSION-NOT-RETIRED"
    # --- tenancy ----------------------------------------------------------
    TENANT_REQUIRED = "TENANT-REQUIRED"
    TENANT_UNKNOWN = "TENANT-UNKNOWN"
    TENANT_HEADER_FORBIDDEN = "TENANT-HEADER-FORBIDDEN"
    TENANT_NOT_ACTIVE = "TENANT-NOT-ACTIVE"
    # --- validation -------------------------------------------------------
    VALIDATION_FAILED = "VALIDATION-FAILED"
    SLUG_INVALID = "SLUG-INVALID"
    EMAIL_INVALID = "EMAIL-INVALID"
    # --- lifecycle / conflicts -------------------------------------------
    TENANT_SLUG_TAKEN = "TENANT-SLUG-TAKEN"
    TENANT_ISOLATION_MODE_INVALID = "TENANT-ISOLATION-MODE-INVALID"
    # Epic E20: a region names the calendar a tenant keeps; an unknown one has no business day (ADR-0029).
    TENANT_REGION_UNKNOWN = "TENANT-REGION-UNKNOWN"
    TENANT_TRANSITION_INVALID = "TENANT-TRANSITION-INVALID"
    ORG_UNIT_UNKNOWN = "ORG-UNIT-UNKNOWN"
    ORG_PARENT_INVALID = "ORG-PARENT-INVALID"
    ORG_VERSION_OVERLAP = "ORG-VERSION-OVERLAP"
    ORG_CORRECTION_REASON_REQUIRED = "ORG-CORRECTION-REASON-REQUIRED"
    ORG_COMPANY_CONFIG_UNKNOWN = "ORG-COMPANY-CONFIG-UNKNOWN"
    ORG_COMPANY_CONFIG_INVALID = "ORG-COMPANY-CONFIG-INVALID"
    ORG_COMPANY_CONFIG_OVERLAP = "ORG-COMPANY-CONFIG-OVERLAP"
    ORG_COMPANY_CONFIG_INCOMPLETE = "ORG-COMPANY-CONFIG-INCOMPLETE"
    ORG_COMPANY_UNCONFIRMED = "ORG-COMPANY-UNCONFIRMED"
    ORG_ACCOUNT_COMPANY_CONFLICT = "ORG-ACCOUNT-COMPANY-CONFLICT"
    USER_UNKNOWN = "USER-UNKNOWN"
    USER_EMAIL_TAKEN = "USER-EMAIL-TAKEN"
    # --- finance (epic E04) -----------------------------------------------
    FIN_ENTRY_NOT_FOUND = "FIN-ENTRY-NOT-FOUND"
    FIN_ENTRY_UNBALANCED = "FIN-ENTRY-UNBALANCED"
    FIN_ENTRY_TOO_SHORT = "FIN-ENTRY-TOO-SHORT"
    FIN_ENTRY_IMMUTABLE = "FIN-ENTRY-IMMUTABLE"
    FIN_ACCOUNT_UNKNOWN = "FIN-ACCOUNT-UNKNOWN"
    FIN_ACCOUNT_NOT_POSTABLE = "FIN-ACCOUNT-NOT-POSTABLE"
    FIN_ACCOUNT_INACTIVE = "FIN-ACCOUNT-INACTIVE"
    FIN_ACCOUNT_HAS_CHILDREN = "FIN-ACCOUNT-HAS-CHILDREN"
    FIN_ACCOUNT_CODE_TAKEN = "FIN-ACCOUNT-CODE-TAKEN"
    FIN_NUMBERING_NOT_FOUND = "FIN-NUMBERING-NOT-FOUND"
    FIN_NUMBERING_TAKEN = "FIN-NUMBERING-TAKEN"
    FIN_NUMBERING_INVALID = "FIN-NUMBERING-INVALID"
    FIN_NUMBERING_IMMUTABLE = "FIN-NUMBERING-IMMUTABLE"
    FIN_NUMBERING_REVIEW_REQUIRED = "FIN-NUMBERING-REVIEW-REQUIRED"
    FIN_NUMBERING_EXHAUSTED = "FIN-NUMBERING-EXHAUSTED"
    FIN_PERIOD_NOT_FOUND = "FIN-PERIOD-NOT-FOUND"
    FIN_PERIOD_UNKNOWN = "FIN-PERIOD-UNKNOWN"
    FIN_PERIOD_CLOSED = "FIN-PERIOD-CLOSED"
    FIN_PERIOD_OVERLAP = "FIN-PERIOD-OVERLAP"
    FIN_PERIOD_MISMATCH = "FIN-PERIOD-MISMATCH"
    FIN_RD_PROJECT_CLOSED = "FIN-RD-PROJECT-CLOSED"
    FIN_RD_PROJECT_UNKNOWN = "FIN-RD-PROJECT-UNKNOWN"
    FIN_CURRENCY_MISMATCH = "FIN-CURRENCY-MISMATCH"
    FIN_RATE_MISSING = "FIN-RATE-MISSING"
    # --- statements, close and imports (epic E04b) -----------------------
    FIN_SECTION_UNKNOWN = "FIN-SECTION-UNKNOWN"
    FIN_SECTION_TYPE_MISMATCH = "FIN-SECTION-TYPE-MISMATCH"
    FIN_SECTION_IN_USE = "FIN-SECTION-IN-USE"
    FIN_SECTION_MISSING = "FIN-SECTION-MISSING"
    FIN_MAPPING_INCOMPLETE = "FIN-MAPPING-INCOMPLETE"
    FIN_STATEMENT_UNBALANCED = "FIN-STATEMENT-UNBALANCED"
    FIN_CLOSE_BLOCKED = "FIN-CLOSE-BLOCKED"
    FIN_IMPORT_UNBALANCED = "FIN-IMPORT-UNBALANCED"
    FIN_IMPORT_EMPTY = "FIN-IMPORT-EMPTY"
    FIN_IMPORT_ALREADY_POSTED = "FIN-IMPORT-ALREADY-POSTED"
    FIN_RETAINED_EARNINGS_MISSING = "FIN-RETAINED-EARNINGS-MISSING"
    # --- equity, cash flow, comparatives and drill-down (epic E04c) -------
    FIN_EQUITY_UNRECONCILED = "FIN-EQUITY-UNRECONCILED"
    FIN_CASHFLOW_UNCLASSIFIED = "FIN-CASHFLOW-UNCLASSIFIED"
    FIN_CASHFLOW_NO_CASH = "FIN-CASHFLOW-NO-CASH-ACCOUNTS"
    FIN_CASHFLOW_UNRECONCILED = "FIN-CASHFLOW-UNRECONCILED"
    FIN_CASH_ACCOUNT_INVALID = "FIN-CASH-ACCOUNT-INVALID"
    # --- notes, schedules and the statement package (epic E04d) -----------
    FIN_NOTE_UNKNOWN = "FIN-NOTE-UNKNOWN"
    FIN_NOTE_CODE_TAKEN = "FIN-NOTE-CODE-TAKEN"
    FIN_NOTE_INVALID = "FIN-NOTE-INVALID"
    FIN_NOTE_NO_SECTIONS = "FIN-NOTE-NO-SECTIONS"
    FIN_NOTE_SECTION_MISMATCH = "FIN-NOTE-SECTION-MISMATCH"
    FIN_NOTE_SCHEDULE_MISMATCH = "FIN-NOTE-SCHEDULE-MISMATCH"
    #: Epic E18: the four statements in a package disagree with each other. Each validates itself; the
    #: set had no check of its own, so a package whose income statement read nil beside a balance sheet
    #: holding the year's profit would have passed every check it had.
    FIN_PACKAGE_UNRECONCILED = "FIN-PACKAGE-UNRECONCILED"
    # --- parties and receivables (epic E05) -------------------------------
    FIN_PARTY_UNKNOWN = "FIN-PARTY-UNKNOWN"
    FIN_PARTY_CODE_TAKEN = "FIN-PARTY-CODE-TAKEN"
    FIN_PARTY_INVALID = "FIN-PARTY-INVALID"
    FIN_AR_CONTROL_MISSING = "FIN-AR-CONTROL-MISSING"
    FIN_AR_CONTROL_INVALID = "FIN-AR-CONTROL-INVALID"
    FIN_AR_DOCUMENT_UNKNOWN = "FIN-AR-DOCUMENT-UNKNOWN"
    FIN_AR_DOCUMENT_NO_TAKEN = "FIN-AR-DOCUMENT-NO-TAKEN"
    FIN_AR_DOCUMENT_INVALID = "FIN-AR-DOCUMENT-INVALID"
    FIN_AR_LINE_INVALID = "FIN-AR-LINE-INVALID"
    FIN_AR_IMMUTABLE = "FIN-AR-IMMUTABLE"
    FIN_AR_OVER_ALLOCATED = "FIN-AR-OVER-ALLOCATED"
    FIN_AR_ALLOCATION_INVALID = "FIN-AR-ALLOCATION-INVALID"
    FIN_AR_AGING_INVALID = "FIN-AR-AGING-INVALID"
    FIN_AR_UNRECONCILED = "FIN-AR-UNRECONCILED"
    # --- payables (epic E06). Parallel to the FIN-AR-* family on purpose: an operator who learns
    # one side has learned the other, and a test that asserts a refusal names the side it happened
    # on. The party and currency codes are shared, because they are the same facts.
    FIN_AP_CONTROL_MISSING = "FIN-AP-CONTROL-MISSING"
    FIN_AP_CONTROL_INVALID = "FIN-AP-CONTROL-INVALID"
    FIN_AP_DOCUMENT_UNKNOWN = "FIN-AP-DOCUMENT-UNKNOWN"
    FIN_AP_DOCUMENT_NO_TAKEN = "FIN-AP-DOCUMENT-NO-TAKEN"
    FIN_AP_DOCUMENT_INVALID = "FIN-AP-DOCUMENT-INVALID"
    FIN_AP_LINE_INVALID = "FIN-AP-LINE-INVALID"
    FIN_AP_IMMUTABLE = "FIN-AP-IMMUTABLE"
    FIN_AP_OVER_ALLOCATED = "FIN-AP-OVER-ALLOCATED"
    FIN_AP_ALLOCATION_INVALID = "FIN-AP-ALLOCATION-INVALID"
    FIN_AP_DUPLICATE_BILL = "FIN-AP-DUPLICATE-BILL"
    FIN_AP_UNRECONCILED = "FIN-AP-UNRECONCILED"
    # --- approval kernel (epic E07) ---------------------------------------
    APPROVAL_REQUIRED = "APPROVAL-REQUIRED"
    APPROVAL_NOT_APPROVED = "APPROVAL-NOT-APPROVED"
    APPROVAL_SELF_DENIED = "APPROVAL-SELF-DENIED"
    APPROVAL_PERMISSION_MISSING = "APPROVAL-PERMISSION-MISSING"
    APPROVAL_AI_DENIED = "APPROVAL-AI-DENIED"
    APPROVAL_ACTOR_MISSING = "APPROVAL-ACTOR-MISSING"
    APPROVAL_UNKNOWN = "APPROVAL-UNKNOWN"
    APPROVAL_DECIDED = "APPROVAL-DECIDED"
    APPROVAL_IMMUTABLE = "APPROVAL-IMMUTABLE"
    APPROVAL_AMOUNT_CHANGED = "APPROVAL-AMOUNT-CHANGED"
    APPROVAL_REQUEST_EXISTS = "APPROVAL-REQUEST-EXISTS"
    APPROVAL_REQUEST_INVALID = "APPROVAL-REQUEST-INVALID"
    APPROVAL_DECISION_INVALID = "APPROVAL-DECISION-INVALID"
    APPROVAL_SUBJECT_UNKNOWN = "APPROVAL-SUBJECT-UNKNOWN"
    APPROVAL_POLICY_INVALID = "APPROVAL-POLICY-INVALID"
    APPROVAL_POLICY_UNKNOWN = "APPROVAL-POLICY-UNKNOWN"
    # --- procurement (epic E08) -------------------------------------------
    PROC_ORDER_UNKNOWN = "PROC-ORDER-UNKNOWN"
    PROC_ORDER_INVALID = "PROC-ORDER-INVALID"
    PROC_ORDER_IMMUTABLE = "PROC-ORDER-IMMUTABLE"
    PROC_LINE_INVALID = "PROC-LINE-INVALID"
    PROC_RECEIPT_OVER = "PROC-RECEIPT-OVER"
    PROC_RECEIPT_INVALID = "PROC-RECEIPT-INVALID"
    PROC_MATCH_OVER = "PROC-MATCH-OVER"
    PROC_MATCH_PRICE = "PROC-MATCH-PRICE"
    PROC_MATCH_PARTY = "PROC-MATCH-PARTY"
    PROC_MATCH_INVALID = "PROC-MATCH-INVALID"
    PROC_UNMATCHED_BILL = "PROC-UNMATCHED-BILL"
    PROC_PERIOD_CLOSED = "PROC-PERIOD-CLOSED"
    # --- the GR/IR accrual (epic E09) ------------------------------------
    PROC_GRIR_WRITE_OFF_INVALID = "PROC-GRIR-WRITE-OFF-INVALID"
    PROC_GRIR_WRITE_OFF_OVER = "PROC-GRIR-WRITE-OFF-OVER"
    PROC_GRIR_WRITE_OFF_IMMUTABLE = "PROC-GRIR-WRITE-OFF-IMMUTABLE"
    PROC_GRIR_RESTORE_INVALID = "PROC-GRIR-RESTORE-INVALID"
    PROC_GRIR_RESTORE_OVER = "PROC-GRIR-RESTORE-OVER"
    PROC_GRIR_NOT_DECLARED = "PROC-GRIR-NOT-DECLARED"
    PROC_GRIR_ACCOUNT_INVALID = "PROC-GRIR-ACCOUNT-INVALID"
    PROC_GRIR_LEG_INVALID = "PROC-GRIR-LEG-INVALID"
    PROC_GRIR_MISMATCH = "PROC-GRIR-MISMATCH"
    PROC_GRIR_CATCH_UP_INVALID = "PROC-GRIR-CATCH-UP-INVALID"
    PROC_GRIR_CATCH_UP_OVER = "PROC-GRIR-CATCH-UP-OVER"
    PROC_GRIR_CATCH_UP_IMMUTABLE = "PROC-GRIR-CATCH-UP-IMMUTABLE"
    PROC_GRIR_APPROVAL_INVALID = "PROC-GRIR-APPROVAL-INVALID"
    # --- quantity inventory ledger (epic E46) ------------------------------
    INV_ITEM_UNKNOWN = "INV-ITEM-UNKNOWN"
    INV_WAREHOUSE_UNKNOWN = "INV-WAREHOUSE-UNKNOWN"
    INV_CODE_TAKEN = "INV-CODE-TAKEN"
    INV_INVALID = "INV-INVALID"
    INV_SCOPE_CONFLICT = "INV-SCOPE-CONFLICT"
    INV_INSUFFICIENT_STOCK = "INV-INSUFFICIENT-STOCK"
    INV_IDEMPOTENCY_CONFLICT = "INV-IDEMPOTENCY-CONFLICT"
    INV_PERIOD_CLOSED = "INV-PERIOD-CLOSED"
    # --- the scheduler (epic E11) -----------------------------------------
    JOB_UNKNOWN = "JOB-UNKNOWN"
    JOB_INVALID = "JOB-INVALID"
    JOB_DUPLICATE = "JOB-DUPLICATE"
    JOB_LOCKED = "JOB-LOCKED"
    JOB_ACTION_UNKNOWN = "JOB-ACTION-UNKNOWN"
    JOB_IMMUTABLE = "JOB-IMMUTABLE"
    JOB_RUN_UNKNOWN = "JOB-RUN-UNKNOWN"
    JOB_RUN_INVALID = "JOB-RUN-INVALID"
    JOB_REPLAY_INVALID = "JOB-REPLAY-INVALID"
    # --- notifications (epic E12) ------------------------------------------
    NOTIFY_TEMPLATE_UNKNOWN = "NOTIFY-TEMPLATE-UNKNOWN"
    NOTIFY_RENDER_FAILED = "NOTIFY-RENDER-FAILED"
    NOTIFY_INVALID = "NOTIFY-INVALID"
    NOTIFY_DELIVERY_UNKNOWN = "NOTIFY-DELIVERY-UNKNOWN"
    NOTIFY_DELIVERY_NOT_YOURS = "NOTIFY-DELIVERY-NOT-YOURS"
    NOTIFY_DELIVERY_INVALID = "NOTIFY-DELIVERY-INVALID"
    NOTIFY_DELIVERY_IMMUTABLE = "NOTIFY-DELIVERY-IMMUTABLE"
    NOTIFY_DELIVERY_NOT_REPLAYABLE = "NOTIFY-DELIVERY-NOT-REPLAYABLE"
    NOTIFY_CHANNEL_UNAVAILABLE = "NOTIFY-CHANNEL-UNAVAILABLE"
    # --- capacity ----------------------------------------------------------
    #: The request never got a database connection inside its pool timeout (epic E33, ADR-0042). Not a bug in the
    #: request: the server is at its concurrency ceiling, and the answer is to come back, not to retry inside.
    PLATFORM_BUSY = "PLATFORM-BUSY"
    # --- generic ----------------------------------------------------------
    NOT_FOUND = "NOT-FOUND"
    CONFLICT = "CONFLICT"
    RATE_LIMITED = "RATE-LIMITED"
    INTERNAL = "INTERNAL"


_STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.AUTH_MISSING: 401,
    ErrorCode.AUTH_INVALID: 401,
    ErrorCode.AUTH_TOKEN_EXPIRED: 401,
    ErrorCode.AUTH_TOKEN_INVALID: 401,
    ErrorCode.AUTH_CREDENTIALS_INVALID: 401,
    ErrorCode.AUTH_ACCOUNT_LOCKED: 423,
    ErrorCode.AUTH_AI_DENIED: 403,
    ErrorCode.AUTH_FORBIDDEN: 403,
    ErrorCode.ROLE_UNKNOWN: 422,
    ErrorCode.PERMISSION_NOT_RETIRED: 422,
    ErrorCode.TENANT_REQUIRED: 400,
    ErrorCode.TENANT_UNKNOWN: 404,
    ErrorCode.TENANT_HEADER_FORBIDDEN: 400,
    ErrorCode.TENANT_NOT_ACTIVE: 403,
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.SLUG_INVALID: 422,
    ErrorCode.EMAIL_INVALID: 422,
    ErrorCode.TENANT_SLUG_TAKEN: 409,
    ErrorCode.TENANT_ISOLATION_MODE_INVALID: 422,
    ErrorCode.TENANT_REGION_UNKNOWN: 422,
    ErrorCode.TENANT_TRANSITION_INVALID: 409,
    ErrorCode.ORG_UNIT_UNKNOWN: 404,
    ErrorCode.ORG_PARENT_INVALID: 422,
    ErrorCode.ORG_VERSION_OVERLAP: 409,
    ErrorCode.ORG_CORRECTION_REASON_REQUIRED: 422,
    ErrorCode.ORG_COMPANY_CONFIG_UNKNOWN: 404,
    ErrorCode.ORG_COMPANY_CONFIG_INVALID: 422,
    ErrorCode.ORG_COMPANY_CONFIG_OVERLAP: 409,
    ErrorCode.ORG_COMPANY_CONFIG_INCOMPLETE: 409,
    ErrorCode.ORG_COMPANY_UNCONFIRMED: 409,
    ErrorCode.ORG_ACCOUNT_COMPANY_CONFLICT: 409,
    ErrorCode.USER_UNKNOWN: 404,
    ErrorCode.USER_EMAIL_TAKEN: 409,
    ErrorCode.FIN_ENTRY_NOT_FOUND: 404,
    ErrorCode.FIN_ACCOUNT_UNKNOWN: 404,
    ErrorCode.FIN_PERIOD_NOT_FOUND: 404,
    ErrorCode.FIN_PERIOD_UNKNOWN: 404,
    ErrorCode.FIN_RD_PROJECT_UNKNOWN: 404,
    ErrorCode.FIN_ENTRY_UNBALANCED: 422,
    ErrorCode.FIN_ENTRY_TOO_SHORT: 422,
    ErrorCode.FIN_ACCOUNT_NOT_POSTABLE: 422,
    ErrorCode.FIN_ACCOUNT_INACTIVE: 422,
    ErrorCode.FIN_ACCOUNT_CODE_TAKEN: 409,
    ErrorCode.FIN_NUMBERING_NOT_FOUND: 404,
    ErrorCode.FIN_NUMBERING_TAKEN: 409,
    ErrorCode.FIN_NUMBERING_INVALID: 422,
    ErrorCode.FIN_NUMBERING_IMMUTABLE: 409,
    ErrorCode.FIN_NUMBERING_REVIEW_REQUIRED: 409,
    ErrorCode.FIN_NUMBERING_EXHAUSTED: 409,
    ErrorCode.FIN_PERIOD_OVERLAP: 422,
    ErrorCode.FIN_PERIOD_MISMATCH: 422,
    ErrorCode.FIN_CURRENCY_MISMATCH: 422,
    ErrorCode.FIN_RATE_MISSING: 422,
    ErrorCode.FIN_ENTRY_IMMUTABLE: 409,
    ErrorCode.FIN_PERIOD_CLOSED: 409,
    ErrorCode.FIN_RD_PROJECT_CLOSED: 409,
    ErrorCode.FIN_ACCOUNT_HAS_CHILDREN: 409,
    ErrorCode.FIN_SECTION_UNKNOWN: 404,
    ErrorCode.FIN_SECTION_TYPE_MISMATCH: 422,
    ErrorCode.FIN_SECTION_IN_USE: 409,
    ErrorCode.FIN_SECTION_MISSING: 409,
    ErrorCode.FIN_MAPPING_INCOMPLETE: 409,
    ErrorCode.FIN_STATEMENT_UNBALANCED: 422,
    ErrorCode.FIN_CLOSE_BLOCKED: 409,
    ErrorCode.FIN_IMPORT_UNBALANCED: 422,
    ErrorCode.FIN_IMPORT_EMPTY: 422,
    ErrorCode.FIN_IMPORT_ALREADY_POSTED: 409,
    ErrorCode.FIN_RETAINED_EARNINGS_MISSING: 409,
    ErrorCode.FIN_EQUITY_UNRECONCILED: 422,
    ErrorCode.FIN_CASHFLOW_UNCLASSIFIED: 409,
    ErrorCode.FIN_CASHFLOW_NO_CASH: 409,
    ErrorCode.FIN_CASHFLOW_UNRECONCILED: 422,
    ErrorCode.FIN_CASH_ACCOUNT_INVALID: 422,
    ErrorCode.FIN_NOTE_UNKNOWN: 404,
    ErrorCode.FIN_NOTE_CODE_TAKEN: 409,
    ErrorCode.FIN_NOTE_INVALID: 422,
    ErrorCode.FIN_NOTE_NO_SECTIONS: 422,
    ErrorCode.FIN_NOTE_SECTION_MISMATCH: 422,
    ErrorCode.FIN_NOTE_SCHEDULE_MISMATCH: 422,
    ErrorCode.FIN_PACKAGE_UNRECONCILED: 422,
    ErrorCode.FIN_PARTY_UNKNOWN: 404,
    ErrorCode.FIN_PARTY_CODE_TAKEN: 409,
    ErrorCode.FIN_PARTY_INVALID: 422,
    ErrorCode.FIN_AR_CONTROL_MISSING: 409,
    ErrorCode.FIN_AR_CONTROL_INVALID: 422,
    ErrorCode.FIN_AR_DOCUMENT_UNKNOWN: 404,
    ErrorCode.FIN_AR_DOCUMENT_NO_TAKEN: 409,
    ErrorCode.FIN_AR_DOCUMENT_INVALID: 422,
    ErrorCode.FIN_AR_LINE_INVALID: 422,
    ErrorCode.FIN_AR_IMMUTABLE: 409,
    ErrorCode.FIN_AR_OVER_ALLOCATED: 422,
    ErrorCode.FIN_AR_ALLOCATION_INVALID: 422,
    ErrorCode.FIN_AR_AGING_INVALID: 422,
    ErrorCode.FIN_AR_UNRECONCILED: 422,
    ErrorCode.FIN_AP_CONTROL_MISSING: 409,
    ErrorCode.FIN_AP_CONTROL_INVALID: 422,
    ErrorCode.FIN_AP_DOCUMENT_UNKNOWN: 404,
    ErrorCode.FIN_AP_DOCUMENT_NO_TAKEN: 409,
    ErrorCode.FIN_AP_DOCUMENT_INVALID: 422,
    ErrorCode.FIN_AP_LINE_INVALID: 422,
    ErrorCode.FIN_AP_IMMUTABLE: 409,
    ErrorCode.FIN_AP_OVER_ALLOCATED: 422,
    ErrorCode.FIN_AP_ALLOCATION_INVALID: 422,
    ErrorCode.FIN_AP_DUPLICATE_BILL: 409,
    ErrorCode.FIN_AP_UNRECONCILED: 422,
    ErrorCode.APPROVAL_REQUIRED: 409,
    ErrorCode.APPROVAL_NOT_APPROVED: 409,
    ErrorCode.APPROVAL_SELF_DENIED: 403,
    ErrorCode.APPROVAL_PERMISSION_MISSING: 403,
    ErrorCode.APPROVAL_AI_DENIED: 403,
    ErrorCode.APPROVAL_ACTOR_MISSING: 403,
    ErrorCode.APPROVAL_UNKNOWN: 404,
    ErrorCode.APPROVAL_POLICY_UNKNOWN: 404,
    ErrorCode.APPROVAL_DECIDED: 409,
    ErrorCode.APPROVAL_IMMUTABLE: 409,
    ErrorCode.APPROVAL_AMOUNT_CHANGED: 409,
    ErrorCode.APPROVAL_REQUEST_EXISTS: 409,
    ErrorCode.APPROVAL_REQUEST_INVALID: 422,
    ErrorCode.APPROVAL_DECISION_INVALID: 422,
    ErrorCode.APPROVAL_SUBJECT_UNKNOWN: 422,
    ErrorCode.APPROVAL_POLICY_INVALID: 422,
    ErrorCode.PROC_ORDER_UNKNOWN: 404,
    ErrorCode.PROC_ORDER_INVALID: 422,
    ErrorCode.PROC_ORDER_IMMUTABLE: 409,
    ErrorCode.PROC_LINE_INVALID: 422,
    ErrorCode.PROC_RECEIPT_OVER: 409,
    ErrorCode.PROC_RECEIPT_INVALID: 422,
    ErrorCode.PROC_MATCH_OVER: 409,
    ErrorCode.PROC_MATCH_PRICE: 409,
    ErrorCode.PROC_MATCH_PARTY: 409,
    ErrorCode.PROC_MATCH_INVALID: 422,
    ErrorCode.PROC_UNMATCHED_BILL: 409,
    ErrorCode.PROC_PERIOD_CLOSED: 409,
    ErrorCode.PROC_GRIR_WRITE_OFF_INVALID: 422,
    ErrorCode.PROC_GRIR_WRITE_OFF_OVER: 409,
    ErrorCode.PROC_GRIR_WRITE_OFF_IMMUTABLE: 409,
    ErrorCode.PROC_GRIR_RESTORE_INVALID: 422,
    ErrorCode.PROC_GRIR_RESTORE_OVER: 409,
    ErrorCode.PROC_GRIR_NOT_DECLARED: 409,
    ErrorCode.PROC_GRIR_ACCOUNT_INVALID: 422,
    ErrorCode.PROC_GRIR_LEG_INVALID: 409,
    ErrorCode.PROC_GRIR_MISMATCH: 409,
    ErrorCode.PROC_GRIR_CATCH_UP_INVALID: 422,
    ErrorCode.PROC_GRIR_CATCH_UP_OVER: 409,
    ErrorCode.PROC_GRIR_CATCH_UP_IMMUTABLE: 409,
    ErrorCode.PROC_GRIR_APPROVAL_INVALID: 422,
    ErrorCode.INV_ITEM_UNKNOWN: 404,
    ErrorCode.INV_WAREHOUSE_UNKNOWN: 404,
    ErrorCode.INV_CODE_TAKEN: 409,
    ErrorCode.INV_INVALID: 422,
    ErrorCode.INV_SCOPE_CONFLICT: 422,
    ErrorCode.INV_INSUFFICIENT_STOCK: 409,
    ErrorCode.INV_IDEMPOTENCY_CONFLICT: 409,
    ErrorCode.INV_PERIOD_CLOSED: 409,
    ErrorCode.JOB_UNKNOWN: 404,
    ErrorCode.JOB_INVALID: 422,
    ErrorCode.JOB_DUPLICATE: 409,
    ErrorCode.JOB_LOCKED: 409,
    ErrorCode.JOB_ACTION_UNKNOWN: 422,
    ErrorCode.JOB_IMMUTABLE: 409,
    ErrorCode.JOB_RUN_UNKNOWN: 404,
    ErrorCode.JOB_RUN_INVALID: 409,
    ErrorCode.JOB_REPLAY_INVALID: 409,
    ErrorCode.NOTIFY_TEMPLATE_UNKNOWN: 422,
    ErrorCode.NOTIFY_RENDER_FAILED: 422,
    ErrorCode.NOTIFY_INVALID: 422,
    ErrorCode.NOTIFY_DELIVERY_UNKNOWN: 404,
    ErrorCode.NOTIFY_DELIVERY_NOT_YOURS: 403,
    ErrorCode.NOTIFY_DELIVERY_INVALID: 409,
    ErrorCode.NOTIFY_DELIVERY_IMMUTABLE: 409,
    ErrorCode.NOTIFY_DELIVERY_NOT_REPLAYABLE: 409,
    ErrorCode.NOTIFY_CHANNEL_UNAVAILABLE: 503,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.PLATFORM_BUSY: 503,
    ErrorCode.INTERNAL: 500,
}


class Problem(BaseModel):
    """RFC 9457 problem document."""

    model_config = ConfigDict(extra="allow")

    type: str = "about:blank"
    title: str
    status: int
    detail: str | None = None
    instance: str | None = None
    code: str
    correlation_id: str
    errors: list[dict[str, Any]] | None = None


class AppError(Exception):
    """A deliberately raised, contract-bearing error."""

    def __init__(
        self,
        code: ErrorCode,
        detail: str,
        *,
        status: int | None = None,
        title: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.code = code
        self.detail = detail
        self.status = status or _STATUS_BY_CODE.get(code, 500)
        self.title = title or code.name.replace("_", " ").title()
        self.extra = extra or {}
        super().__init__(f"{code}: {detail}")


def _problem_response(problem: Problem, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=problem.status,
        media_type=PROBLEM_JSON,
        content=problem.model_dump(exclude_none=True),
        headers=headers,
    )


def correlation_id(request: Request) -> str:
    """The correlation id for this request.

    Order of preference: the value the middleware already established, then the
    caller-supplied header, then a fresh id. The middleware echoes whatever this
    returns as an ``X-Correlation-Id`` response header, so an error body and the
    response header always agree.
    """
    existing = getattr(request.state, "correlation_id", None)
    if existing:
        return str(existing)
    value = request.headers.get("X-Correlation-Id") or str(uuid.uuid4())
    request.state.correlation_id = value
    return value


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    problem = Problem(
        type=f"https://errors.universal-erp.example/{exc.code}",
        title=exc.title,
        status=exc.status,
        detail=exc.detail,
        instance=str(request.url.path),
        code=str(exc.code),
        correlation_id=correlation_id(request),
        errors=[exc.extra] if exc.extra else None,
    )
    return _problem_response(problem)


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    problem = Problem(
        type=f"https://errors.universal-erp.example/{ErrorCode.VALIDATION_FAILED}",
        title="Request validation failed",
        status=422,
        detail="One or more fields are invalid.",
        instance=str(request.url.path),
        code=str(ErrorCode.VALIDATION_FAILED),
        correlation_id=correlation_id(request),
        errors=[
            {"loc": list(e.get("loc", [])), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ],
    )
    return _problem_response(problem)


async def pool_timeout_handler(request: Request, exc: Exception) -> JSONResponse:
    """A saturated connection pool is a `503 PLATFORM-BUSY`, not a 500 (epic E33, ADR-0042).

    What SQLAlchemy raises when a connection cannot be checked out of the pool inside `db_pool_timeout` is
    `sqlalchemy.exc.TimeoutError`. Until E33 nothing caught it: the request waited SQLAlchemy's 30-second default and
    then answered **500 INTERNAL**, which tells a client "the server has a bug" and tells an operator to look for one.
    Neither is true — the server is at its ceiling — so the answer is a 503 with a stable code and a `Retry-After`,
    which is what a client, a load balancer and a dashboard all already understand.

    The detail names no internals: a client does not need to know how many connections the pool holds, and an attacker
    should not be told.
    """
    problem = Problem(
        title="Server busy",
        status=503,
        detail="The server is at its concurrency limit. Retry after a moment.",
        instance=str(request.url.path),
        code=str(ErrorCode.PLATFORM_BUSY),
        correlation_id=correlation_id(request),
    )
    return _problem_response(problem, headers={"Retry-After": "1"})


async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Never leak internals to the client; the correlation id ties it to the log line.
    problem = Problem(
        title="Internal error",
        status=500,
        detail="An unexpected error occurred. Quote the correlation id when contacting support.",
        instance=str(request.url.path),
        code=str(ErrorCode.INTERNAL),
        correlation_id=correlation_id(request),
    )
    return _problem_response(problem)
