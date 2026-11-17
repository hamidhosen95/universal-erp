/**
 * Negative control for the isolation harness (ADR-0015).
 *
 * A test that cannot fail proves nothing. This script applies the same DDL, then
 * removes a protection, and asserts that the leak *is* observed — so a passing
 * result from rls_isolation.test.mjs is attributable to the protections themselves.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const A = '0192f0aa-0000-7000-8000-00000000000a';
const B = '0192f0aa-0000-7000-8000-00000000000b';

let failures = 0;
const check = (name, ok, detail = '') => {
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  [${detail}]` : ''}`);
};

const db = await PGlite.create();
for (const file of readdirSync(sqlDir).sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) {
  await db.exec(readFileSync(resolve(sqlDir, file), 'utf8'));
}
await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values (gen_random_uuid(),$1,'a@a.test','A','ACTIVE','HUMAN','scrypt$x'),
          (gen_random_uuid(),$2,'b@b.test','B','ACTIVE','HUMAN','scrypt$y')`,
  [A, B],
);

await db.exec('set role app_rw');
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
let n = (await db.query('select count(*)::int n from platform.app_user')).rows[0].n;
check('control: with RLS, tenant A sees only its own user', n === 1, `rows=${n}`);
await db.exec('rollback');

// Mutation A: RLS disabled on the identity table (the realistic regression: a new table
// ships without ENABLE ROW LEVEL SECURITY, or a migration disables it to "fix" a query).
await db.exec('reset role');
await db.exec('alter table platform.app_user disable row level security');
await db.exec('set role app_rw');
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
n = (await db.query('select count(*)::int n from platform.app_user')).rows[0].n;
check('mutation A: RLS disabled leaks both tenants', n === 2, `rows=${n}`);
await db.exec('rollback');

// Mutation B: policies dropped but RLS left enabled → PostgreSQL default-denies.
// Worth asserting: the failure mode is denial of service, not disclosure.
await db.exec('reset role');
await db.exec('alter table platform.app_user enable row level security');
await db.exec('drop policy app_user_scope on platform.app_user');
await db.exec('set role app_rw');
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
n = (await db.query('select count(*)::int n from platform.app_user')).rows[0].n;
check('mutation B: missing policy default-denies (fail closed, not open)', n === 0, `rows=${n}`);
await db.exec('rollback');

// Mutation C: audit trigger removed → the trail becomes editable.
await db.exec('reset role');
await db.exec('drop trigger trg_audit_no_update on platform.audit_event');
await db.query(
  `insert into platform.audit_event (id,tenant_id,actor_type,actor_label,action,entity_type,outcome)
   values (gen_random_uuid(),$1,'HUMAN','a@a.test','test','x','SUCCESS')`,
  [A],
);
let editable = false;
try {
  const r = await db.query(`update platform.audit_event set outcome='FAILED' where tenant_id=$1`, [A]);
  editable = r.affectedRows > 0;
} catch {
  editable = false;
}
check('mutation C: without the trigger, an audit event can be rewritten', editable === true);

console.log(
  `\n${failures === 0 ? 'RESULT: PASS (the harness detects leak, denial and audit-tampering)' : `RESULT: FAIL (${failures})`}`,
);
await db.close();
process.exit(failures === 0 ? 0 : 1);
