/**
 * Isolation evidence (ADR-0003, ADR-0008, ADR-0015).
 *
 * Runs the *canonical* SQL from backend/sql against a real PostgreSQL engine
 * (PGlite = PostgreSQL compiled to WASM — no mocks, no SQLite) and asserts that:
 *
 *   1. every tenant table fails closed when no tenant context is set;
 *   2. two tenants cannot see or touch each other's rows (tenancy, users, roles,
 *      role assignments, audit trail);
 *   3. an AI actor can never be granted a human-only permission (ADR-0008);
 *   4. the audit trail cannot be altered or deleted;
 *   5. the privilege boundary is grant-based, not convention-based.
 *
 * Every assertion prints its result; the process exits non-zero on any failure.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0aa-0000-7000-8000-00000000000a';
const B = '0192f0aa-0000-7000-8000-00000000000b';
const ROLE_OWNER_A = '0192f0aa-0000-7000-8000-0000000000a1';
const ROLE_AI_A = '0192f0aa-0000-7000-8000-0000000000a2';
const USER_HUMAN_A = '0192f0aa-0000-7000-8000-0000000000b1';
const USER_AI_A = '0192f0aa-0000-7000-8000-0000000000b2';
const USER_HUMAN_B = '0192f0aa-0000-7000-8000-0000000000b3';

let failures = 0;
let savepoints = 0;
const check = (name, ok, detail = '') => {
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  [${detail}]` : ''}`);
};

const db = await PGlite.create();
for (const file of readdirSync(sqlDir).sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) {
  await db.exec(readFileSync(resolve(sqlDir, file), 'utf8'));
}
console.log('# applied canonical DDL from backend/sql');
console.log(`# engine: ${(await db.query('select version()')).rows[0].version.split(' on ')[0]}\n`);

// ---------------------------------------------------------------- fixture data
await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);
await db.query(
  `insert into platform.tenant_setting (tenant_id,key,value) values ($1,'currency','"BDT"'),($2,'currency','"USD"')`,
  [A, B],
);
await db.query(
  `insert into platform.role (id,tenant_id,code,name,is_system)
   values ($1,$3,'OWNER','Owner',true),($2,$3,'AI_AGENT','AI agent',true)`,
  [ROLE_OWNER_A, ROLE_AI_A, A],
);
await db.query(
  `insert into platform.role_permission (tenant_id,role_id,permission_code)
   values ($1,$2,'tenancy.settings.write'),($1,$2,'audit.event.read')`,
  [A, ROLE_OWNER_A],
);
await db.query(
  `insert into platform.role_permission (tenant_id,role_id,permission_code)
   values ($1,$2,'tenancy.tenant.read'),($1,$2,'audit.event.read')`,
  [A, ROLE_AI_A],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$4,'owner@a.test','Owner A','ACTIVE','HUMAN','scrypt$x'),
          ($2,$4,'agent@a.test','Agent A','ACTIVE','AI',null),
          ($3,$5,'owner@b.test','Owner B','ACTIVE','HUMAN','scrypt$y')`,
  [USER_HUMAN_A, USER_AI_A, USER_HUMAN_B, A, B],
);
await db.query(`insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3)`, [
  A,
  USER_HUMAN_A,
  ROLE_OWNER_A,
]);
await db.query(`insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3)`, [
  A,
  USER_AI_A,
  ROLE_AI_A,
]);
await db.query(
  `insert into platform.audit_event (id,tenant_id,actor_type,actor_label,action,entity_type,outcome)
   values (gen_random_uuid(),$1,'HUMAN','owner@a.test','tenancy.setting.write','tenant_setting','SUCCESS'),
          (gen_random_uuid(),$2,'HUMAN','owner@b.test','tenancy.setting.write','tenant_setting','SUCCESS')`,
  [A, B],
);

// ------------------------------------------------------- structural assertions
const tables = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname='platform' and c.relkind='r' order by 1`,
  )
).rows;
// Three tables are not tenant data, and they are two different cases:
//
//   * the **reference** tables — the permission catalogue and the wording of the messages — which a
//     reader needs in order to know what a tenant row means, and which have no `tenant_id` to scope by;
//   * the **fleet** (epic E13) — a runner serves every tenant, so scoping its row to one would be a lie
//     in every query that read it, and the row carries nothing about a tenant.
//
// Everything else must be scoped, and this list is the only place the exception is allowed to exist.
const globalReference = new Set(['permission', 'notification_template', 'runner']);
for (const t of tables) {
  if (globalReference.has(t.relname)) {
    check(
      `platform.${t.relname} is global reference data (no RLS by design)`,
      t.relrowsecurity === false,
    );
    continue;
  }
  check(`RLS enabled on platform.${t.relname}`, t.relrowsecurity === true);
  check(`RLS forced on platform.${t.relname}`, t.relforcerowsecurity === true);
}
const policyCount = (await db.query(`select count(*)::int n from pg_policies where schemaname='platform'`))
  .rows[0].n;
check(
  'a policy exists for every tenant table',
  policyCount === tables.length - globalReference.size,
  `policies=${policyCount}`,
);

const perms = (await db.query('select count(*)::int n from platform.permission')).rows[0].n;
// Derived from the seed file rather than hard-coded: adding a permission must not require
// editing a number in three places. `tests/unit/test_permissions.py` keeps the seed and the
// Python catalogue in step, so this stays a real check and not a tautology.
const seed = readFileSync(resolve(sqlDir, '40_seed_permissions.sql'), 'utf8');
const seeded = [...seed.matchAll(/\('([a-z_.]+)',\s*'[a-z]+',\s*'[^']*',\s*(true|false)\)/g)];
const humanSeeded = seeded.filter((row) => row[2] === 'true').length;
check('permission catalogue seeded', perms === seeded.length, `n=${perms} seeded=${seeded.length}`);
const humanOnly = (await db.query('select count(*)::int n from platform.permission where human_only')).rows[0].n;
check('human-only permissions marked', humanOnly === humanSeeded, `n=${humanOnly} seeded=${humanSeeded}`);

// ------------------------------------------------------------ as the runtime role
await db.exec('set role app_rw');

const expectRejected = async (name, sql, params = []) => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    await db.query(sql, params);
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  check(name, error !== null, error ?? 'no error raised');
  return error;
};

// 1. fail closed with no tenant context
for (const table of ['tenant', 'tenant_setting', 'app_user', 'role', 'role_permission', 'user_role', 'audit_event']) {
  const n = (await db.query(`select count(*)::int n from platform.${table}`)).rows[0].n;
  check(`no tenant context: platform.${table} is empty`, n === 0, `rows=${n}`);
}
const catalogue = (await db.query('select count(*)::int n from platform.permission')).rows[0].n;
check(
  'global permission catalogue readable without tenant context',
  catalogue === seeded.length,
  `n=${catalogue} seeded=${seeded.length}`,
);

// 2. tenant A sees only its own data
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);

const tenants = (await db.query('select slug from platform.tenant')).rows;
check('tenant A sees exactly one tenant', tenants.length === 1 && tenants[0].slug === 'tenant-a');

const users = (await db.query('select email from platform.app_user order by email')).rows.map((r) => r.email);
check('tenant A sees only its own users', users.length === 2 && !users.includes('owner@b.test'), users.join(','));

const roles = (await db.query('select code from platform.role order by code')).rows.map((r) => r.code);
check('tenant A sees only its own roles', roles.length === 2 && roles.includes('OWNER'), roles.join(','));

const events = (await db.query(`select actor_label from platform.audit_event`)).rows.map((r) => r.actor_label);
check('tenant A sees only its own audit trail', events.length === 1 && events[0] === 'owner@a.test', events.join(','));

const direct = (await db.query('select 1 from platform.app_user where tenant_id=$1', [B])).rows;
check('direct lookup of tenant B users returns nothing', direct.length === 0);

const update = await db.query(`update platform.app_user set display_name='hijacked' where tenant_id=$1`, [B]);
check('update of another tenant affects zero rows', update.affectedRows === 0, `affected=${update.affectedRows}`);

await expectRejected(
  'insert of a user into another tenant is rejected',
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values (gen_random_uuid(),$1,'x@b.test','X','ACTIVE','HUMAN','scrypt$z')`,
  [B],
);
await expectRejected(
  'insert of an audit event for another tenant is rejected',
  `insert into platform.audit_event (id,tenant_id,actor_type,actor_label,action,entity_type,outcome)
   values (gen_random_uuid(),$1,'HUMAN','forger','tenancy.setting.write','tenant_setting','SUCCESS')`,
  [B],
);
await expectRejected(
  'app_rw cannot delete a user record',
  'delete from platform.app_user where id = $1',
  [USER_HUMAN_A],
);
await expectRejected('app_rw cannot delete tenants', 'delete from platform.tenant where id=$1', [A]);

await db.exec('commit');

// 3. context is transaction-local
const afterCommit = (await db.query('select count(*)::int n from platform.app_user')).rows[0].n;
check('tenant context cleared after commit (fail closed again)', afterCommit === 0, `rows=${afterCommit}`);

// 4. AI authority boundary — the database refuses the grant itself
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
const err = await expectRejected(
  'DB refuses a human-only role for an AI actor',
  `insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3)`,
  [A, USER_AI_A, ROLE_OWNER_A],
);
check('refusal names the offending permission', (err ?? '').includes('AI-AUTHORITY-DENIED'),
  (err ?? '').slice(0, 90));
await db.exec('commit');

// 5. audit immutability
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
await expectRejected('audit event UPDATE is refused', `update platform.audit_event set outcome='FAILED'`);
await expectRejected('audit event DELETE is refused', `delete from platform.audit_event`);
await db.exec('commit');

await db.exec('reset role');

// 6. an AI identity cannot carry a password (it must authenticate as a service actor)
let pwErr = null;
try {
  await db.query(`update platform.app_user set actor_type='AI' where id=$1`, [USER_HUMAN_A]);
} catch (e) {
  pwErr = e.message.split('\n')[0];
}
check('an AI identity cannot retain a password', pwErr !== null, pwErr ?? 'no error');

// 7. provisioning role still sees everything (BYPASSRLS path)
const all = (await db.query('select count(*)::int n from platform.app_user')).rows[0].n;
check('provisioning role (BYPASSRLS) sees every tenant', all === 3, `rows=${all}`);

console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
