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
    ('finance.entry.read',        'finance', 'Read journal entries and the trial balance',        false),
    ('finance.entry.draft',       'finance', 'Create and edit draft journal entries',             false),
    ('finance.entry.post',        'finance', 'Post a draft entry to the ledger',                  true),
    ('finance.entry.reverse',     'finance', 'Reverse a posted entry',                            true),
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
