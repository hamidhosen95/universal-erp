"""Permission catalogue and system role definitions (ADR-0008).

The same catalogue is seeded into `platform.permission` by
`backend/sql/40_seed_permissions.sql`; `tests/unit/test_permission_catalogue.py`
fails if the two ever disagree.
"""

from __future__ import annotations

from enum import StrEnum


class Permission(StrEnum):
    """Every permission the platform currently understands."""

    TENANT_READ = "tenancy.tenant.read"
    TENANT_MANAGE = "tenancy.tenant.manage"
    SETTINGS_WRITE = "tenancy.settings.write"
    ORG_READ = "platform.organisation.read"
    ORG_MANAGE = "platform.organisation.manage"
    USER_READ = "identity.user.read"
    USER_MANAGE = "identity.user.manage"
    ROLE_READ = "identity.role.read"
    ROLE_MANAGE = "identity.role.manage"
    AUDIT_READ = "audit.event.read"
    AUDIT_EXPORT = "audit.event.export"
    # --- finance (epic E04) ----------------------------------------------
    ACCOUNT_READ = "finance.account.read"
    ACCOUNT_MANAGE = "finance.account.manage"
    NUMBERING_MANAGE = "finance.numbering.manage"
    ENTRY_READ = "finance.entry.read"
    ENTRY_DRAFT = "finance.entry.draft"
    ENTRY_POST = "finance.entry.post"
    ENTRY_REVERSE = "finance.entry.reverse"
    #: Epic E29: running the projection's verifier is a full aggregate over the tenant's book. Whoever may read the
    #: trial balance may read it; only this permission may re-derive it and compare.
    LEDGER_VERIFY = "finance.ledger.verify"
    PERIOD_MANAGE = "finance.period.manage"
    PERIOD_CLOSE = "finance.period.close"
    RD_PROJECT_MANAGE = "finance.rd_project.manage"
    # --- parties and receivables (epic E05) ------------------------------
    PARTY_READ = "finance.party.read"
    PARTY_MANAGE = "finance.party.manage"
    AR_READ = "finance.ar.read"
    AR_DRAFT = "finance.ar.draft"
    AR_POST = "finance.ar.post"
    AR_SETTLE = "finance.ar.settle"
    AR_MANAGE = "finance.ar.manage"
    # --- payables (epic E06) ---------------------------------------------
    AP_READ = "finance.ap.read"
    AP_DRAFT = "finance.ap.draft"
    AP_POST = "finance.ap.post"
    AP_PAY = "finance.ap.pay"
    AP_MANAGE = "finance.ap.manage"
    # --- approval kernel (epic E07) --------------------------------------
    APPROVAL_READ = "platform.approval.read"
    APPROVAL_REQUEST = "platform.approval.request"
    APPROVAL_DECIDE = "platform.approval.decide"
    APPROVAL_MANAGE = "platform.approval.manage"
    # --- procurement (epic E08) ------------------------------------------
    ORDERS_READ = "procurement.order.read"
    ORDERS_DRAFT = "procurement.order.draft"
    ORDERS_APPROVE = "procurement.order.approve"
    ORDERS_MANAGE = "procurement.order.manage"
    RECEIPT_POST = "procurement.receipt.post"
    # --- the GR/IR declaration (epic E09) --------------------------------
    SETTINGS_READ = "procurement.settings.read"
    SETTINGS_MANAGE = "procurement.settings.manage"
    # --- releasing an accrual (epic E24) ---------------------------------
    GRIR_WRITE_OFF = "procurement.gr_ir.write_off"
    # --- accruing what was received before the declaration (epic E26) -----
    GRIR_CATCH_UP = "procurement.gr_ir.catch_up"
    # --- inventory quantity ledger (epic E46) -----------------------------
    INVENTORY_READ = "inventory.stock.read"
    INVENTORY_ITEM_MANAGE = "inventory.item.manage"
    INVENTORY_WAREHOUSE_MANAGE = "inventory.warehouse.manage"
    INVENTORY_RECEIVE = "inventory.movement.receive"
    INVENTORY_ISSUE = "inventory.movement.issue"
    INVENTORY_TRANSFER = "inventory.movement.transfer"
    INVENTORY_ADJUST = "inventory.movement.adjust"
    INVENTORY_VERIFY = "inventory.balance.verify"
    INVENTORY_VALUATION_MANAGE = "inventory.valuation.manage"
    # --- the scheduler (epic E11) ----------------------------------------
    JOB_READ = "platform.job.read"
    JOB_MANAGE = "platform.job.manage"
    # --- notifications (epic E12) ----------------------------------------
    NOTIFICATION_READ = "platform.notification.read"
    NOTIFICATION_MONITOR = "platform.notification.monitor"
    #: Epic E27: putting a buried email delivery back in the queue mails somebody again, on the
    #: strength of a person's judgement. Human-only, like every authority over a dead letter.
    NOTIFICATION_REPLAY = "platform.notification.replay"


#: Permissions an AI actor may never hold. ADR-0008: AI drafts; humans decide.
#: Enforced in three places on purpose — token issue, request authorisation, and a
#: database trigger that refuses the grant itself.
HUMAN_ONLY: frozenset[Permission] = frozenset(
    {
        Permission.TENANT_MANAGE,
        Permission.SETTINGS_WRITE,
        Permission.ORG_MANAGE,
        Permission.USER_MANAGE,
        Permission.ROLE_MANAGE,
        Permission.AUDIT_EXPORT,
        # ADR-0008 for money: a machine may draft, only a human may post or reverse.
        Permission.ACCOUNT_MANAGE,
        Permission.NUMBERING_MANAGE,
        Permission.ENTRY_POST,
        Permission.ENTRY_REVERSE,
        Permission.PERIOD_MANAGE,
        Permission.PERIOD_CLOSE,
        Permission.RD_PROJECT_MANAGE,
        Permission.PARTY_MANAGE,
        # ADR-0008 for receivables: a machine may draft an invoice, only a human may post it
        # or settle it against a receipt.
        Permission.AR_POST,
        Permission.AR_SETTLE,
        Permission.AR_MANAGE,
        # ADR-0008 for payables: a machine may read a photographed bill into a draft — that is the
        # one genuinely valuable AI task in AP — and may never post it, pay it, or create the
        # supplier it is paid to.
        Permission.AP_POST,
        Permission.AP_PAY,
        Permission.AP_MANAGE,
        # ADR-0008 for approvals: a machine may ask, only a human may answer. A threshold that a
        # machine could satisfy would make the whole control decorative.
        Permission.APPROVAL_DECIDE,
        Permission.APPROVAL_MANAGE,
        # ADR-0008 for procurement: a machine may draft an order from a quotation, and may never
        # release the commitment, confirm that goods arrived, or close what remains.
        Permission.ORDERS_APPROVE,
        Permission.ORDERS_MANAGE,
        Permission.RECEIPT_POST,
        # ADR-0008 for the GR/IR declaration: choosing which account goods are accrued to is a
        # decision about a balance sheet, so a machine may read it and never set it.
        Permission.SETTINGS_MANAGE,
        # ADR-0008 for a written-off accrual: cancelling a liability the business owes is a decision about
        # the balance sheet, so a machine may read the schedule and never release a balance from it.
        Permission.GRIR_WRITE_OFF,
        # ADR-0008 for a catch-up: it writes a missing accrual into a period and declares the account it accrues
        # to, which is the balance-sheet decision of E09 taken for history. A machine may read what is stranded
        # and may never accrue it.
        Permission.GRIR_CATCH_UP,
        # ADR-0008 for inventory: receiving, issuing, transferring, and adjusting stock change a physical asset.
        Permission.INVENTORY_ITEM_MANAGE,
        Permission.INVENTORY_WAREHOUSE_MANAGE,
        Permission.INVENTORY_RECEIVE,
        Permission.INVENTORY_ISSUE,
        Permission.INVENTORY_TRANSFER,
        Permission.INVENTORY_ADJUST,
        Permission.INVENTORY_VERIFY,
        Permission.INVENTORY_VALUATION_MANAGE,
        # ADR-0008 for the scheduler: a machine may read the schedule and the run history, and may
        # never declare that a job exists, run one now, or decide that a failure should be retried.
        Permission.JOB_MANAGE,
        # ADR-0008 for notifications: reading one's own inbox is reading, and a machine may do it. Who
        # was told what — and, more usefully, who **could not be reached** — is a fact about people, so
        # enumerating it is a human act.
        Permission.NOTIFICATION_MONITOR,
        # ADR-0008 for a replayed alarm (epic E27): a machine that can put its own dead letter back in the queue can
        # replay it until somebody believes it. Only a person decides that those people should be mailed again.
        Permission.NOTIFICATION_REPLAY,
    }
)

READ_ONLY: frozenset[Permission] = frozenset(p for p in Permission if p not in HUMAN_ONLY)

#: Roles created for every tenant at provisioning. `is_system` = cannot be deleted.
SYSTEM_ROLES: dict[str, tuple[str, frozenset[Permission]]] = {
    "OWNER": ("Owner", frozenset(Permission)),
    "ADMIN": (
        "Administrator",
        frozenset(p for p in Permission if p is not Permission.TENANT_MANAGE),
    ),
    "MEMBER": (
        "Member",
        frozenset(
            {
                Permission.TENANT_READ,
                Permission.ORG_READ,
                Permission.USER_READ,
                Permission.ROLE_READ,
                Permission.ACCOUNT_READ,
                Permission.ENTRY_READ,
                Permission.PARTY_READ,
                Permission.AR_READ,
                Permission.INVENTORY_READ,
            }
        ),
    ),
    # Grants exactly the non-human-only permissions — see HUMAN_ONLY above.
    "AI_AGENT": ("AI agent (drafting only)", READ_ONLY),
}


def is_human_only(code: str) -> bool:
    return code in HUMAN_ONLY
