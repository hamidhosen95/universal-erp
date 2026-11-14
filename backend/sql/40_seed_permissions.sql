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
