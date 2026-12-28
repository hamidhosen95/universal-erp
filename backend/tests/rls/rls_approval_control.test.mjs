/**
 * The approval control (epic E07, ADR-0013).
 *
 * The first harness proves a decision cannot be faked. This one proves the *threshold* is the
 * tenant's declaration and not the product's opinion — the difference between shipping a control
 * and shipping a speed bump:
 *
 *   1. the migration ships **zero** policies: nothing in the schema demands one, and a tenant that
 *      declares nothing is untouched;
 *   2. the vocabulary is closed — an action kind, a currency or a threshold outside the declared set
 *      is refused, not silently ignored;
 *   3. `0` is a legal threshold (every bill needs a second pair of eyes) and a negative one is not;
 *   4. one threshold governs one action in one currency on one date: a second row for the same
 *      three is a mistake, while a later `effective_from` is a version;
 *   5. retiring a policy keeps the row — a control you can silently delete is not a control;
 *   6. the seed grants exactly four approval permissions and exactly two of them are human-only;
 *   7. the database stores the amount that was asked about, and does not re-derive the threshold: the
 *      comparison is the gate's, because the gate is where the policy is read.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0bb-0000-7000-8000-00000000000a';
const B = '0192f0bb-0000-7000-8000-00000000000b';
const MAKER = '0192f0bb-0000-7000-8000-0000000000b1';
const SUBJECT = '0192f0bb-cccc-7000-8000-0000000000a1';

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

// ------------------------------------------------------ 1. nothing is declared on the tenant's behalf
await check(
  'the schema ships no default threshold',
  (await db.query('select count(*)::int as n from platform.approval_policy')).rows[0].n === 0,
);

await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);

await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'maker@a.test','Maker','ACTIVE','HUMAN','x')`,
  [MAKER, A],
);

const asActor = async (tenant, actor, fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  if (actor) await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  try {
    await fn();
    await db.exec('reset role');
    await db.exec('commit');
  } catch (error) {
    await db.exec('rollback');
    throw error;
  }
};

const expectRejected = async (name, sql, params = [], marker = null) => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    await db.query(sql, params);
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  const ok = error !== null && (marker === null || error.includes(marker));
  check(name, ok, error ?? 'no error raised');
};

const declare = (tenant, { kind = 'AP_PAYMENT', threshold = '50000', currency = 'BDT', permission = 'platform.approval.decide', from = '2026-11-01' } = {}) =>
  db.query(
    `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from,created_by)
     values (gen_random_uuid(),$1,$2,$3,$4,$5,$6,gen_random_uuid())`,
    [tenant, kind, threshold, currency, permission, from],
  );

await asActor(A, MAKER, async () => {
  check(
    'a tenant with no declared threshold has none',
    (await db.query('select count(*)::int as n from platform.approval_policy')).rows[0].n === 0,
  );
});

// ------------------------------------------------------ 2. the vocabulary is closed
await asActor(A, MAKER, async () => {
  await expectRejected(
    'a policy for an action nobody gates is refused',
    `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from)
     values (gen_random_uuid(),$1,'AP_INVOICE',1000,'BDT','platform.approval.decide','2026-11-01')`,
    [A],
    'approval_policy_action_chk',
  );
  await expectRejected(
    'a currency that is not a currency code is refused',
    `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from)
     values (gen_random_uuid(),$1,'AP_PAYMENT',1000,'taka','platform.approval.decide','2026-11-01')`,
    [A],
    'approval_policy_currency_chk',
  );
  await expectRejected(
    'a negative threshold is refused',
    `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from)
     values (gen_random_uuid(),$1,'AP_PAYMENT',-1,'BDT','platform.approval.decide','2026-11-01')`,
    [A],
    'approval_policy_threshold_chk',
  );
});

// ------------------------------------------------------ 3. zero is a choice
await asActor(A, MAKER, async () => {
  await declare(A, { kind: 'JOURNAL_POST', threshold: '0' });
  const row = (await db.query(`select threshold_amount, requires_second_human from platform.approval_policy where tenant_id=$1 and action_kind='JOURNAL_POST'`, [A])).rows[0];
  check('zero is a legal threshold: every entry needs a second human', Number(row.threshold_amount) === 0, JSON.stringify(row));
  check('a second human is the default, not an opt-in', row.requires_second_human === true);
});

// ------------------------------------------------------ 4. exactly one threshold governs
await asActor(A, MAKER, async () => {
  await declare(A, { threshold: '50000' });
  await expectRejected(
    'the same action, currency and date cannot carry two thresholds',
    `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from)
     values (gen_random_uuid(),$1,'AP_PAYMENT',90000,'BDT','platform.approval.decide','2026-11-01')`,
    [A],
    'duplicate key',
  );
  await declare(A, { threshold: '500', currency: 'USD' });
  check(
    'a tenant that keeps books in two currencies declares two thresholds',
    (await db.query(`select count(*)::int as n from platform.approval_policy where tenant_id=$1 and action_kind='AP_PAYMENT'`, [A])).rows[0].n === 2,
  );
  await declare(A, { threshold: '25000', from: '2026-12-01' });
  const live = (
    await db.query(
      `select threshold_amount from platform.approval_policy
        where tenant_id=$1 and action_kind='AP_PAYMENT' and currency='BDT' and is_active
        order by effective_from desc limit 1`,
      [A],
    )
  ).rows[0];
  check('a change of terms is a new row, and the newest in force wins', Number(live.threshold_amount) === 25000, JSON.stringify(live));
});

// ------------------------------------------------------ 5. retirement keeps the record
await asActor(A, MAKER, async () => {
  await db.query(
    `update platform.approval_policy set is_active=false, version=version+1, updated_at=now(), updated_by=$2
      where tenant_id=$1 and action_kind='AP_PAYMENT' and currency='BDT' and effective_from='2026-11-01'`,
    [A, MAKER],
  );
  const retired = (
    await db.query(
      `select is_active, version from platform.approval_policy
        where tenant_id=$1 and action_kind='AP_PAYMENT' and currency='BDT' and effective_from='2026-11-01'`,
      [A],
    )
  ).rows[0];
  check('a retired threshold stays on the record, with a version', retired.is_active === false && Number(retired.version) === 2, JSON.stringify(retired));
  await expectRejected(
    'a retirement cannot sneak in a permission a machine may hold',
    `update platform.approval_policy set approver_permission='platform.approval.request'
      where tenant_id=$1 and action_kind='AP_PAYMENT' and currency='BDT'`,
    [A],
    'APPROVAL-POLICY-INVALID',
  );
  await expectRejected(
    'the runtime role cannot delete a threshold at all',
    `delete from platform.approval_policy where tenant_id=$1`,
    [A],
    'permission denied',
  );
});

// ------------------------------------------------------ 6. the seed is the whole vocabulary
const seeded = await db.query(
  `select code, human_only from platform.permission where code like 'platform.approval.%' order by code`,
);
check('exactly four approval permissions are seeded', seeded.rows.length === 4, seeded.rows.map((r) => r.code).join(','));
const humanOnly = seeded.rows.filter((r) => r.human_only).map((r) => r.code);
check(
  'exactly two of them are human-only: decide and manage',
  humanOnly.join(',') === 'platform.approval.decide,platform.approval.manage',
  humanOnly.join(','),
);
check(
  'asking and reading may be delegated to an agent',
  seeded.rows.filter((r) => !r.human_only).map((r) => r.code).join(',') ===
    'platform.approval.read,platform.approval.request',
);
const permissionTotal = await db.query(`select count(*)::int as n from platform.permission`);
// 34 after E07's four, 39 after E08's five procurement permissions, 41 after E09's two GR/IR ones,
// 45 after E12's two notification ones, 46 after E24's write-off, 47 after E26's catch-up, 48 after E27's replay,
// 49 after E29's ledger verifier, 51 after E48's two organisation permissions, 59 after E46's eight inventory
// permissions, 60 after E47's valuation control, and 61 after E49's human-only numbering permission. The
// assertion is about the catalogue growing, never being replaced; it catches a seed file that silently stops
// inserting permissions as epics extend the vocabulary.
check('the permission catalogue includes E48, E46, E47, and E49 permissions', permissionTotal.rows[0].n === 61, `n=${permissionTotal.rows[0].n}`);

// ------------------------------------------------------ 7. the gate, not the table, compares
await asActor(A, MAKER, async () => {
  await expectRejected(
    'a request must name a subject that exists, so a below-threshold amount cannot be parked as a row',
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',gen_random_uuid(),1,'BDT',$2)`,
    [A, MAKER],
    'APPROVAL-SUBJECT-UNKNOWN',
  );
  // The gate compares; the table only records. A request stores the amount exactly as asked, and a
  // threshold of 25,000 does not rewrite it — which is why the comparison can only live in one place.
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values ($1,$2,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [SUBJECT, A],
  );
  await db.query(
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'PERIOD_CLOSE','fin.fiscal_period',$2,0.0001,'BDT',$3)`,
    [A, SUBJECT, MAKER],
  );
  const asked = (
    await db.query(`select amount from platform.approval_request where tenant_id=$1 and subject_id=$2`, [A, SUBJECT])
  ).rows[0];
  check('the request stores the amount it was asked about, untouched', asked.amount === '0.0001', JSON.stringify(asked));
});

// ------------------------------------------------------ and a policy still needs a tenant in scope
await db.exec('begin');
await db.query("select set_config('app.tenant_id','',true)");
await db.exec('set role app_rw');
let noTenant = null;
try {
  await declare(A, { kind: 'PERIOD_CLOSE', threshold: '1' });
} catch (e) {
  noTenant = e.message.split('\n')[0];
}
await db.exec('rollback');
check('a threshold cannot be declared without a tenant in scope', noTenant !== null, noTenant ?? 'no error raised');

console.log(`\n${failures === 0 ? 'RESULT: PASS (the threshold is the tenant\'s, not the product\'s)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
