/**
 * The approval kernel (epic E07).
 *
 * The same DDL, the same engine, no service in the way. What this asserts:
 *
 *   1. both tables fail closed without tenant context, are RLS-forced, and carry no DELETE grant;
 *   2. a request cannot be created by nobody, in somebody else's name, or in a terminal state, and
 *      a decision cannot be recorded by nobody, in somebody else's name, or as a non-human;
 *   3. **a maker is never the checker** — the sentence the whole epic exists for, refused by a
 *      trigger with the service absent;
 *   4. a decision is final, and the amount, subject, currency and requester are frozen once asked;
 *   5. the checker must hold the permission the policy names, and the policy may only name a
 *      human-only permission — a threshold a machine could satisfy is not a control;
 *   6. one open request per subject, and the record stands as a row rather than a log line.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0aa-0000-7000-8000-00000000000a';
const B = '0192f0aa-0000-7000-8000-00000000000b';
const USERS = {
  a: {
    maker: '0192f0aa-0000-7000-8000-0000000000b1',
    checker: '0192f0aa-0000-7000-8000-0000000000b2',
    clerk: '0192f0aa-0000-7000-8000-0000000000b3',
    ai: '0192f0aa-0000-7000-8000-0000000000b4',
  },
  b: {
    maker: '0192f0aa-0000-7000-8000-0000000000b5',
    checker: '0192f0aa-0000-7000-8000-0000000000b6',
    clerk: '0192f0aa-0000-7000-8000-0000000000b7',
    ai: '0192f0aa-0000-7000-8000-0000000000b8',
  },
};
const MAKER = USERS.a.maker;
const CHECKER = USERS.a.checker;
const CLERK = USERS.a.clerk;
const AI = USERS.a.ai;
const SUBJECT = '0192f0cc-0000-7000-8000-0000000000a1';
const OTHER_SUBJECT = '0192f0cc-0000-7000-8000-0000000000a2';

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

await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);

for (const [tenant, tag] of [[A, 'a'], [B, 'b']]) {
  const who = USERS[tag];
  await db.query(
    `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
     values ($1,$5,$6,'Maker','ACTIVE','HUMAN','x'),
            ($2,$5,$7,'Checker','ACTIVE','HUMAN','x'),
            ($3,$5,$8,'Clerk','ACTIVE','HUMAN','x'),
            ($4,$5,$9,'Agent','ACTIVE','AI',null)`,
    [who.maker, who.checker, who.clerk, who.ai, tenant, `maker@${tag}.test`, `checker@${tag}.test`, `clerk@${tag}.test`, `agent@${tag}.test`],
  );
  await db.query(
    `insert into platform.role (id,tenant_id,code,name,is_system,created_by)
     values (gen_random_uuid(),$1,'CHECKER','Checker',true,gen_random_uuid()),
            (gen_random_uuid(),$1,'CLERK','Clerk',true,gen_random_uuid())`,
    [tenant],
  );
  // The checker holds approval.decide (human-only); the clerk holds only a read permission.
  await db.query(
    `insert into platform.role_permission (tenant_id,role_id,permission_code)
     select $1, r.id, 'platform.approval.decide' from platform.role r
      where r.tenant_id=$1 and r.code='CHECKER'`,
    [tenant],
  );
  await db.query(
    `insert into platform.user_role (tenant_id,user_id,role_id)
     select $1, $2, r.id from platform.role r where r.tenant_id=$1 and r.code='CHECKER'`,
    [tenant, who.checker],
  );
  await db.query(
    `insert into platform.user_role (tenant_id,user_id,role_id)
     select $1, $2, r.id from platform.role r where r.tenant_id=$1 and r.code='CLERK'`,
    [tenant, who.clerk],
  );
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
     values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
            (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'5000','Expenses','EXPENSE','DEBIT',true,false)`,
    [tenant],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values ($2,$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [tenant, tenant === A ? SUBJECT : OTHER_SUBJECT],
  );
  await db.query(
    `insert into fin.party (id,tenant_id,code,name,party_type,payment_terms_days)
     values (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30)`,
    [tenant],
  );
  await db.query(
    `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
     values ($1,'SUPPLIER',(select id from fin.account where tenant_id=$1 and code='2000'),gen_random_uuid())`,
    [tenant],
  );
}

// Tenant B is a one-person shop: its maker also holds the deciding permission.
await db.query(
  `insert into platform.user_role (tenant_id,user_id,role_id)
   select $1,$2,r.id from platform.role r where r.tenant_id=$1 and r.code='CHECKER'`,
  [B, USERS.b.maker],
);

/** One posted bill per tenant, so a request has a real subject to point at. */
const postBill = async (tenant, n = 1) => {
  const control = (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [tenant])).rows[0]
    .account_id;
  const entry = (
    await db.query(
      `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,posted_at,posted_by,created_by)
       values (gen_random_uuid(),$1,$2,'2026-11-05',(select id from fin.fiscal_period where tenant_id=$1),
               'BDT',$3,'DRAFT',null,null,gen_random_uuid()) returning id`,
      [tenant, n, `Bill ${n}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),60000,0,'BDT'),
            (gen_random_uuid(),$1,$2,2,$3,0,60000,'BDT')`,
    [tenant, entry, control],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now(), posted_by=gen_random_uuid() where id=$1`, [entry]);
  const bill = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,control_account_id,
          subtotal,tax_amount,total_amount,open_amount,status,supplier_reference)
       values (gen_random_uuid(),$1,$3,'BILL',(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
               '2026-11-05','2026-12-05','BDT',$2,60000,0,60000,0,'DRAFT',$4)
       returning id`,
      [tenant, control, `BILL-${n}`, `SUP-INV-${n}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),60000)`,
    [tenant, bill],
  );
  await db.query(
    `update fin.ap_document set status='POSTED', entry_id=$2, posted_at=now(), open_amount=-60000 where id=$1`,
    [bill, entry],
  );
  return bill;
};

const billOf = await postBill(A);
const secondBill = await postBill(A, 2);
const thirdBill = await postBill(A, 3);
await postBill(B);

/** Run as the runtime role, so Row Level Security applies to the assertions inside. */
const asActor = async (tenant, actor, actorType, fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  if (actor) {
    await db.query("select set_config('app.actor_id',$1,true)", [actor]);
    await db.query("select set_config('app.actor_type',$1,true)", [actorType ?? 'HUMAN']);
  }
  try {
    await fn();
    await db.exec('reset role');
    await db.exec('commit');
  } catch (error) {
    await db.exec('rollback');
    throw error;
  }
};

const withActor = async (tenant, actor, actorType = 'HUMAN') => {
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  if (actor) {
    await db.query("select set_config('app.actor_id',$1,true)", [actor]);
    await db.query("select set_config('app.actor_type',$1,true)", [actorType]);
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

const expectValue = async (name, sql, params, predicate) => {
  const value = (await db.query(sql, params)).rows[0];
  check(name, predicate(value), JSON.stringify(value));
};

/** A live policy, written as the owner (there is no tenant GUC requirement on policies). */
const declarePolicy = async (tenant, { kind = 'AP_PAYMENT', threshold = '50000', permission = 'platform.approval.decide', second = true, from = '2026-11-01' } = {}) => {
  await db.query(
    `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,requires_second_human,effective_from,created_by)
     values (gen_random_uuid(),$1,$2,$3,'BDT',$4,$5,$6,gen_random_uuid())`,
    [tenant, kind, threshold, permission, second, from],
  );
};

const makeRequest = async (tenant, subject, { kind = 'AP_PAYMENT', amount = '60000', actor = MAKER } = {}) => {
  await withActor(tenant, actor);
  return (
    await db.query(
      `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
       values (gen_random_uuid(),$1,$2,'fin.ap_document',$3,$4,'BDT',$5) returning id`,
      [tenant, kind, subject, amount, actor],
    )
  ).rows[0].id;
};

// ------------------------------------------------------------ 1. the tables are isolated
const tables = await db.query(
  `select c.relname, c.relrowsecurity, c.relforcerowsecurity,
          (select count(*) from pg_policy p where p.polrelid=c.oid) as policies
     from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname='platform' and c.relname in ('approval_policy','approval_request') order by c.relname`,
);
check('both approval tables exist', tables.rows.length === 2, `${tables.rows.length}`);
for (const row of tables.rows) {
  check(`RLS is enabled on ${row.relname}`, row.relrowsecurity === true);
  check(`RLS is forced on ${row.relname}`, row.relforcerowsecurity === true);
  check(`exactly one policy on ${row.relname}`, Number(row.policies) === 1, `n=${row.policies}`);
}

const grants = await db.query(
  `select table_name, string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='platform'
      and table_name in ('approval_policy','approval_request')
    group by table_name order by table_name`,
);
for (const row of grants.rows) {
  check(`no DELETE grant on ${row.table_name}`, !row.privileges.includes('DELETE'), row.privileges);
}
const requestGrants = grants.rows.find((r) => r.table_name === 'approval_request');
check('the request UPDATE is column-scoped to the decision',
  (await db.query(
    `select column_name from information_schema.column_privileges
      where grantee='app_rw' and table_name='approval_request' and privilege_type='UPDATE'
      order by column_name`,
  )).rows.map((r) => r.column_name).join(',') === 'decided_at,decided_by,decision_reason,status,version',
  requestGrants?.privileges ?? '');

// ------------------------------------------------------------ 2. no context means no rows
await db.query("select set_config('app.tenant_id','',true)");
await expectValue('without tenant context no policy is visible', 'select count(*)::int as n from platform.approval_policy', [], (v) => v.n === 0);
await expectValue('without tenant context no request is visible', 'select count(*)::int as n from platform.approval_request', [], (v) => v.n === 0);

await declarePolicy(A);
// Tenant B writes its own terms: a low threshold, and one person may both ask and answer.
await declarePolicy(B, { threshold: '10', second: false });

await asActor(A, MAKER, 'HUMAN', async () => {
  await expectValue('a tenant sees its own policy', 'select count(*)::int as n from platform.approval_policy', [], (v) => v.n === 1);
});
await asActor(B, USERS.b.maker, 'HUMAN', async () => {
  await expectValue("a tenant cannot see the other's policy", 'select count(*)::int as n from platform.approval_policy', [], (v) => v.n === 1);
  await expectRejected(
    "a request cannot be filed against another tenant's subject",
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,1000,'BDT',$3)`,
    [B, billOf, USERS.b.maker],
    'APPROVAL-SUBJECT-UNKNOWN',
  );
});

// ------------------------------------------------------------ 3. creating a request
await asActor(A, null, null, async () => {
  await expectRejected(
    'a request cannot be created with nobody in scope',
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,1000,'BDT',$3)`,
    [A, billOf, MAKER],
    'APPROVAL-ACTOR-MISSING',
  );
});

await asActor(A, CHECKER, 'HUMAN', async () => {
  await expectRejected(
    "a request cannot be made in somebody else's name",
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,1000,'BDT',$3)`,
    [A, billOf, MAKER],
    'APPROVAL-REQUEST-INVALID',
  );
  await expectRejected(
    'a request cannot be created already decided',
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by,status,decided_by,decided_at)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,1000,'BDT',$3,'APPROVED',$3,now())`,
    [A, billOf, CHECKER],
    'APPROVAL-REQUEST-INVALID',
  );
});

// ------------------------------------------------------------ 4. the one decision
let requestId;
await asActor(A, MAKER, 'HUMAN', async () => {
  const row = await db.query(
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,60000,'BDT',$3) returning id`,
    [A, billOf, MAKER],
  );
  requestId = row.rows[0].id;
  check('a maker files a request in their own name', Boolean(requestId));
  await expectValue(
    'the request starts open and undecided',
    'select status, decided_by from platform.approval_request where id=$1',
    [requestId],
    (v) => v.status === 'REQUESTED' && v.decided_by === null,
  );
  await expectRejected(
    'one open request per subject',
    `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,90000,'BDT',$3)`,
    [A, billOf, MAKER],
    'duplicate key value',
  );
});

const approve = (decidedBy) =>
  db.query(
    `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`,
    [requestId, decidedBy],
  );

await asActor(A, MAKER, 'HUMAN', async () => {
  await expectRejected('a maker cannot decide their own request', `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`, [requestId, MAKER], 'APPROVAL-SELF-DENIED');
});

await asActor(A, null, null, async () => {
  await expectRejected(
    'a decision cannot be recorded without an actor in scope',
    `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`,
    [requestId, CHECKER],
    'APPROVAL-ACTOR-MISSING',
  );
});

await asActor(A, CHECKER, 'HUMAN', async () => {
  await expectRejected(
    "a decision cannot be recorded in somebody else's name",
    `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`,
    [requestId, CLERK],
    'APPROVAL-DECISION-INVALID',
  );
  await expectRejected(
    'the runtime role cannot even name the amount column once asked',
    `update platform.approval_request set amount=1000 where id=$1`,
    [requestId],
    'permission denied',
  );
  // As the owner, the same update is refused by the trigger instead of the grant — that variant
  // lives in backend/tests/integration/test_approval_flow.py, where the owner connection exists.
  await expectRejected(
    'a rejection must say why',
    `update platform.approval_request set status='REJECTED', decided_by=$2, decided_at=now() where id=$1`,
    [requestId, CHECKER],
    'approval_request_reason_chk',
  );
  await approve(CHECKER);
  await expectValue(
    'a second human decides and the row records both people',
    'select status, decided_by, requested_by from platform.approval_request where id=$1',
    [requestId],
    (v) => v.status === 'APPROVED' && v.decided_by === CHECKER && v.requested_by === MAKER,
  );
  await expectRejected(
    'a decision is final: no second decision',
    `update platform.approval_request set status='REJECTED', decided_by=$2, decided_at=now(), decision_reason='late' where id=$1`,
    [requestId, CHECKER],
    'APPROVAL-DECIDED',
  );
});

// ------------------------------------------------------------ 5. who may answer
await asActor(A, MAKER, 'HUMAN', async () => {
  const second = (
    await db.query(
      `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
       values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,1000,'BDT',$3) returning id`,
      [A, secondBill, MAKER],
    )
  ).rows[0].id;
  await withActor(A, CLERK, 'HUMAN');
  await expectRejected(
    'a checker without the permission the policy names cannot approve',
    `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`,
    [second, CLERK],
    'APPROVAL-PERMISSION-MISSING',
  );
});

await asActor(A, AI, 'AI', async () => {
  const third = (
    await db.query(
      `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
       values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',$2,1000,'BDT',$3) returning id`,
      [A, thirdBill, AI],
    )
  ).rows[0].id;
  await expectRejected(
    'an AI identity cannot decide, even named as the decider',
    `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`,
    [third, AI],
    'APPROVAL-AI-DENIED',
  );
});

await asActor(A, CHECKER, 'HUMAN', async () => {
  await expectRejected(
    'a policy cannot name a permission a machine may hold',
  `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from,created_by)
     values (gen_random_uuid(),$1,'JOURNAL_POST',1000,'BDT','platform.approval.request','2026-11-01',gen_random_uuid())`,
    [A],
    'APPROVAL-POLICY-INVALID',
  );

  await expectRejected(
    'a policy cannot name a permission that does not exist',
  `insert into platform.approval_policy (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from,created_by)
     values (gen_random_uuid(),$1,'JOURNAL_POST',1000,'BDT','platform.approval.nonesuch','2026-11-01',gen_random_uuid())`,
    [A],
    'APPROVAL-POLICY-INVALID',
  );
});

// ------------------------------------------------------------ 6. the tenant's own request to skip
await asActor(B, USERS.b.maker, 'HUMAN', async () => {
  const own = (
    await db.query(
      `insert into platform.approval_request (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
       values (gen_random_uuid(),$1,'AP_PAYMENT','fin.ap_document',
               (select id from fin.ap_document where tenant_id=$1),1000,'BDT',$2) returning id`,
      [B, USERS.b.maker],
    )
  ).rows[0].id;
  await db.query(
    `update platform.approval_request set status='APPROVED', decided_by=$2, decided_at=now() where id=$1`,
    [own, USERS.b.maker],
  );
  await expectValue(
    'a policy may allow one person to ask and answer — but the record still says so',
    'select status, decided_by, requested_by from platform.approval_request where id=$1',
    [own],
    (v) => v.status === 'APPROVED' && v.decided_by === v.requested_by,
  );
});

console.log(`\n${failures === 0 ? 'RESULT: PASS (the approval guards hold)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
