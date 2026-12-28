-- Built-in permission catalogue. Kept in sync with
-- backend/app/platform/identity/permissions.py by a drift test.
--
-- human_only = true means an AI actor may never hold it (ADR-0008).

INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('tenancy.tenant.read',      'tenancy',  'Read the tenant record and its settings',              false),
    ('tenancy.tenant.manage',    'tenancy',  'Suspend, reactivate or terminate the tenant',          true),
    ('tenancy.settings.write',   'tenancy',  'Change tenant settings',                               true),
    ('identity.user.read',       'identity', 'Read users and their role assignments',                false),
    ('identity.user.manage',     'identity', 'Invite, disable and re-role users',                    true),
    ('identity.role.read',       'identity', 'Read roles and their permissions',                     false),
    ('identity.role.manage',     'identity', 'Create roles and change their permissions',            true),
    ('audit.event.read',         'audit',    'Read the audit trail',                                 false),
    ('audit.event.export',       'audit',    'Export the audit trail for an auditor',                true)
ON CONFLICT (code) DO NOTHING;

-- Finance (epic E04). ADR-0008 in the permission model: an AI actor may *draft* an entry
-- and read the ledger, but only a human may post it, reverse it or close a period.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('finance.account.read',      'finance', 'Read the chart of accounts',                        false),
    ('finance.account.manage',    'finance', 'Create and amend accounts',                        true),
    ('finance.numbering.manage',  'finance', 'Declare and revise pre-use company document number sequences', true),
    ('finance.entry.read',        'finance', 'Read journal entries and the trial balance',        false),
    ('finance.entry.draft',       'finance', 'Create and edit draft journal entries',             false),
    ('finance.entry.post',        'finance', 'Post a draft entry to the ledger',                  true),
    ('finance.entry.reverse',     'finance', 'Reverse a posted entry',                            true),
    ('finance.ledger.verify',     'finance', 'Recompute the projection behind the statements and compare it with the lines', false),
    ('finance.period.manage',     'finance', 'Create fiscal periods',                               true),
    ('finance.period.close',      'finance', 'Close a fiscal period',                               true),
    ('finance.rd_project.manage', 'finance', 'Create and close R&D projects',                     true)
ON CONFLICT (code) DO NOTHING;

-- Parties and receivables (epic E05). The AI boundary again, one level down: an AI actor may
-- read parties and draft an invoice, and may never post one or settle one with a receipt.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('finance.party.read',        'finance', 'Read the party master',                             false),
    ('finance.party.manage',      'finance', 'Create, amend and retire parties',                    true),
    ('finance.ar.read',           'finance', 'Read receivable documents, aging and reconciliation', false),
    ('finance.ar.draft',          'finance', 'Create and edit draft invoices and credit notes',      false),
    ('finance.ar.post',           'finance', 'Post a receivable document to the ledger',             true),
    ('finance.ar.settle',         'finance', 'Allocate a receipt, write-off or credit note',         true),
    ('finance.ar.manage',         'finance', 'Declare the control account and the aging buckets',     true),
    ('finance.ap.read',           'finance', 'Read payable documents, aging and reconciliation',      false),
    ('finance.ap.draft',          'finance', 'Create and edit draft bills and supplier credits',      false),
    ('finance.ap.post',           'finance', 'Post a bill to the ledger',                             true),
    ('finance.ap.pay',            'finance', 'Pay a bill, or apply a supplier credit to it',           true),
    ('finance.ap.manage',         'finance', 'Declare the payable control account and create suppliers', true)
ON CONFLICT (code) DO NOTHING;

-- Approval kernel (epic E07). Requesting is delegable — an AI may prepare an ask, exactly as it may
-- draft the document the ask is about (ADR-0008). Deciding and setting the threshold are human-only:
-- an approval a machine can give is not an approval.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('platform.approval.read',    'platform', 'Read approval policies and requests',                 false),
    ('platform.approval.request', 'platform', 'Ask for approval of a consequential action',         false),
    ('platform.approval.decide',  'platform', 'Approve or reject a request made by someone else',    true),
    ('platform.approval.manage',  'platform', 'Declare the approval threshold for an action',         true)
ON CONFLICT (code) DO NOTHING;

-- Procurement (epic E08). Drafting an order from a supplier's quotation is the AI task worth having;
-- releasing a commitment, confirming that goods arrived and closing what remains are human-only,
-- because a machine that can receive goods it ordered can invoice itself.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('procurement.order.read',    'procurement', 'Read purchase orders, receipts and matches',        false),
    ('procurement.order.draft',   'procurement', 'Draft a purchase order and its lines',              false),
    ('procurement.order.approve', 'procurement', 'Release a purchase order as a commitment',          true),
    ('procurement.order.manage',  'procurement', 'Cancel or close an order, and declare the terms',   true),
    ('procurement.receipt.post',  'procurement', 'Record that goods arrived against an order',        true)
ON CONFLICT (code) DO NOTHING;

-- The GR/IR declaration (epic E09). Reading whether a tenant accrues is a clerk's question; choosing
-- the account a liability is parked in is a balance-sheet decision, so it is human-only.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('procurement.settings.read',   'procurement', 'Read the GR/IR declaration and the open schedule', false),
    ('procurement.settings.manage', 'procurement', 'Declare, re-point or withdraw the GR/IR account',   true),
    -- Epic E24 / D-60: releasing an accrual that will never be invoiced. Ranked with the declaration,
    -- because both decide what the balance sheet says about goods on the dock.
    ('procurement.gr_ir.write_off',  'procurement', 'Write off an accrual that will never be invoiced',  true),
    -- Epic E26 / D-61: accruing what arrived before the account was declared. Writing a missing accrual into
    -- a period and saying which account it belongs to is the E09 decision, taken for history.
    ('procurement.gr_ir.catch_up',   'procurement', 'Accrue receipts recorded before the GR/IR declaration', true)
ON CONFLICT (code) DO NOTHING;

-- Inventory quantity ledger (epic E46). Posting a physical movement is human-only; read is not.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('inventory.stock.read', 'inventory', 'Read stock items, warehouses, on-hand balances, and movements', false),
    ('inventory.item.manage', 'inventory', 'Create, amend, and retire stock items', true),
    ('inventory.warehouse.manage', 'inventory', 'Create, amend, and retire warehouses', true),
    ('inventory.movement.receive', 'inventory', 'Post stock receipts', true),
    ('inventory.movement.issue', 'inventory', 'Post stock issues', true),
    ('inventory.movement.transfer', 'inventory', 'Transfer stock between warehouses', true),
    ('inventory.movement.adjust', 'inventory', 'Post reasoned stock adjustments', true),
    ('inventory.balance.verify', 'inventory', 'Verify derived on-hand against the quantity ledger', true),
    ('inventory.valuation.manage', 'inventory', 'Configure company inventory valuation and account mappings', true)
ON CONFLICT (code) DO NOTHING;

-- The scheduler (epic E11). Reading the schedule and the run history is a monitoring question; deciding
-- that a job exists, running one now, or deciding that a dead letter deserves another attempt are
-- human-only, because a machine that can schedule its own work can schedule its own mistake away.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('platform.job.read',   'platform', 'Read declared jobs and their run history',               false),
    ('platform.job.manage', 'platform', 'Declare, change, run and replay jobs',                   true)
ON CONFLICT (code) DO NOTHING;

-- Notifications (epic E12). Reading one's own inbox is reading; enumerating who was told what — and who
-- could not be reached — is a fact about people, so it is human-only.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('platform.notification.read',    'platform', 'Read your own notification inbox',               false),
    ('platform.notification.monitor', 'platform', 'See every delivery, including the ones that failed', true)
ON CONFLICT (code) DO NOTHING;

-- The dead-letter door (epic E27, ADR-0036). Seeing that an alarm never reached anybody is monitoring; deciding to
-- mail those people again is an act that puts words in the tenant's mouth, so it is human-only and its own code.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('platform.notification.replay', 'platform', 'Put a buried delivery back in the queue', true)
ON CONFLICT (code) DO NOTHING;

-- Organisation model (epic E48 / ADR-0057). Reading an as-of tree is delegable; creating or correcting
-- the legal and operational hierarchy is human-only.
INSERT INTO platform.permission (code, domain, description, human_only) VALUES
    ('platform.organisation.read',   'platform', 'Read organisation units and effective-dated history', false),
    ('platform.organisation.manage', 'platform', 'Create and correct organisation units and history', true)
ON CONFLICT (code) DO NOTHING;
