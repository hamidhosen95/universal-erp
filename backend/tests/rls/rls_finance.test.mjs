/**
 * Ledger evidence (ADR-0004, ADR-0005, ADR-0006).
 *
 * Runs the canonical `fin` DDL from backend/sql against a real PostgreSQL engine (PGlite,
 * PostgreSQL compiled to WASM) and proves, as the runtime role:
 *
 *   1. every ledger table fails closed without tenant context and is RLS-forced;
 *   2. one tenant cannot read or write another tenant's books;
 *   3. an unbalanced, single-line or wrongly-dimensioned entry cannot be stored;
 *   4. a posted entry cannot be edited or deleted — by trigger *and* by grant absence;
 *   5. a closed period refuses new postings; a closed R&D project refuses new allocations;
 *   6. a reversal restores the books to zero without editing history, and its *recording* is the
 *      only write a closed period admits besides the closing transfer (epic E21);
 *   7. the database refuses to give an AI actor the right to post.
 *
 * Every assertion prints PASS/FAIL; the process exits non-zero on any failure.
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
const USER_AI_A = '0192f0aa-0000-7000-8000-0000000000b2';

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

// -------------------------------------------------------------------- fixture data
await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);
await db.query(
  `insert into platform.role (id,tenant_id,code,name,is_system) values ($1,$3,'OWNER','Owner',true),($2,$3,'AI_AGENT','AI agent',true)`,
  [ROLE_OWNER_A, ROLE_AI_A, A],
);
await db.query(
  `insert into platform.role_permission (tenant_id,role_id,permission_code) values ($1,$2,'finance.entry.draft')`,
  [A, ROLE_AI_A],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'agent@a.test','Agent A','ACTIVE','AI',null)`,
  [USER_AI_A, A],
);
await db.query(`insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3)`, [
  A,
  USER_AI_A,
  ROLE_AI_A,
]);

// accounts and a period for each tenant
for (const [tenant, prefix] of [
  [A, 'A'],
  [B, 'B'],
]) {
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable)
     values (gen_random_uuid(),$1,'1000',$2,'ASSET','DEBIT',false),
            (gen_random_uuid(),$1,'1010',$2,'ASSET','DEBIT',true),
            (gen_random_uuid(),$1,'4000',$2,'INCOME','CREDIT',true),
            (gen_random_uuid(),$1,'5000',$2,'EXPENSE','DEBIT',true)`,
    [tenant, `Chart ${prefix}`],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [tenant],
  );
}

// ------------------------------------------------------------ structural assertions
const LEDGER_TABLES = ['account', 'entry_sequence', 'fiscal_period', 'journal_entry', 'journal_line', 'rd_project'];
const finTables = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname='fin' and c.relkind='r' and c.relname = any($1::text[]) order by 1`,
    [LEDGER_TABLES],
  )
).rows;
check('the ledger defines six tables', finTables.length === 6, `tables=${finTables.map((t) => t.relname).join(',')}`);
for (const t of finTables) {
  check(`RLS enabled on fin.${t.relname}`, t.relrowsecurity === true);
  check(`RLS forced on fin.${t.relname}`, t.relforcerowsecurity === true);
}
const finPolicies = (
  await db.query(
    `select count(*)::int n from pg_policies where schemaname='fin' and tablename = any($1::text[])`,
    [LEDGER_TABLES],
  )
).rows[0].n;
check('a policy exists for every ledger table', finPolicies === finTables.length, `policies=${finPolicies}`);

const grantees = (
  await db.query(
    `select table_name, string_agg(privilege_type, ',' order by privilege_type) p
       from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and privilege_type='DELETE'
        and table_name = any($1::text[])
      group by table_name`,
    [LEDGER_TABLES],
  )
).rows;
check('app_rw holds no DELETE privilege on any ledger table', grantees.length === 0, JSON.stringify(grantees));

// ---------------------------------------------------------------- as the runtime role
await db.exec('set role app_rw');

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
  return error;
};

// 1. fail closed
for (const table of ['account', 'fiscal_period', 'rd_project', 'journal_entry', 'journal_line', 'entry_sequence']) {
  const n = (await db.query(`select count(*)::int n from fin.${table}`)).rows[0].n;
  check(`no tenant context: fin.${table} is empty`, n === 0, `rows=${n}`);
}

// 2. tenant A works inside its own books
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);

const accountA = (await db.query(`select id, code from fin.account where tenant_id=$1`, [A])).rows;
const idOf = (code) => accountA.find((a) => a.code === code).id;
const periodA = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;

check('tenant A sees exactly its own four accounts', accountA.length === 4, `rows=${accountA.length}`);
const seenB = (await db.query(`select count(*)::int n from fin.account where tenant_id=$1`, [B])).rows[0].n;
check('tenant A cannot see tenant B accounts', seenB === 0, `rows=${seenB}`);

await expectRejected(
  'tenant A cannot create an account for tenant B',
  `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable)
   values (gen_random_uuid(),$1,'9999','Smuggled','ASSET','DEBIT',true)`,
  [B],
);

const post = async (entryNo, debitCode, creditCode, amount, extra = {}) => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  await db.query(
    `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,reversal_of_id)
     values (gen_random_uuid(),$1,$2,'2026-11-15',$3,'BDT','ledger probe',$4,$5,$6)`,
    [A, entryNo, periodA, extra.status ?? 'DRAFT', extra.sourceType ?? 'MANUAL', extra.reversalOf ?? null],
  );
  const entryId = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=$2`, [A, entryNo]))
    .rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,$3,$4,0,'BDT')`,
    [A, entryId, debitCode, amount],
  );
  if (creditCode !== null) {
    await db.query(
      `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
       values (gen_random_uuid(),$1,$2,2,$3,0,$4,'BDT')`,
      [A, entryId, creditCode, extra.creditAmount ?? amount],
    );
  }
  if (extra.tagLine1) {
    // dimension is attached while the entry is still a draft — posted lines are immutable
    await db.query(`update fin.journal_line set rd_project_id=$1 where entry_id=$2 and line_no=1`, [
      extra.tagLine1,
      entryId,
    ]);
  }
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [entryId]);
  return { entryId, sp };
};

const expectPostRejected = async (name, ...args) => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    await post(...args);
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  check(name, error !== null, error ?? 'no error raised');
  return error;
};

await expectPostRejected('an unbalanced entry is refused', 101, idOf('1010'), idOf('4000'), 100, { creditAmount: 90 });
const unbalanced = await (async () => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let message = null;
  try {
    await post(102, idOf('1010'), idOf('4000'), 100, { creditAmount: 90 });
  } catch (e) {
    message = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  return message ?? '';
})();
check('the refusal names FIN-ENTRY-UNBALANCED', unbalanced.includes('FIN-ENTRY-UNBALANCED'), unbalanced.slice(0, 90));

await expectPostRejected('a single-line entry is refused', 103, idOf('1010'), null, 50);

const summary = await (async () => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let message = null;
  try {
    await post(104, idOf('1000'), idOf('4000'), 10);
  } catch (e) {
    message = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  return message ?? '';
})();
check('posting to a summary account is refused', summary.includes('FIN-ACCOUNT-NOT-POSTABLE'), summary.slice(0, 90));

// 3. a good entry posts, then resists tampering
const good = await post(110, idOf('1010'), idOf('4000'), 250);
check('a balanced entry posts', Boolean(good.entryId));
await db.exec(`release savepoint ${good.sp}`);

await expectRejected(
  'a posted entry cannot be edited',
  `update fin.journal_entry set description='tampered' where id=$1`,
  [good.entryId],
  'FIN-ENTRY-IMMUTABLE',
);
await expectRejected(
  'a posted line cannot be edited',
  `update fin.journal_line set debit=1 where entry_id=$1`,
  [good.entryId],
  'FIN-ENTRY-IMMUTABLE',
);
await expectRejected(
  'a posted line cannot be deleted (no DELETE privilege at all)',
  `delete from fin.journal_line where entry_id=$1`,
  [good.entryId],
  'permission denied',
);

await expectRejected(
  'an entry cannot be deleted either',
  `delete from fin.journal_entry where id=$1`,
  [good.entryId],
  'permission denied',
);

// 4. the period lock
await db.query(`update fin.fiscal_period set status='CLOSED', closed_at=now() where id=$1`, [periodA]);
await expectPostRejected('posting into a closed period is refused', 120, idOf('1010'), idOf('4000'), 10);
await db.query(`update fin.fiscal_period set status='OPEN', closed_at=null where id=$1`, [periodA]);

await expectRejected(
  'overlapping fiscal periods are refused',
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-12','2026-11-20','2026-12-20','OPEN')`,
  [A],
  'FIN-PERIOD-OVERLAP',
);

// 5. the R&D dimension
await db.query(
  `insert into fin.rd_project (id,tenant_id,code,name,status) values (gen_random_uuid(),$1,'RD-1','Firmware R&D','ACTIVE')`,
  [A],
);
const rd = (await db.query(`select id from fin.rd_project where tenant_id=$1 and code='RD-1'`, [A])).rows[0].id;
const rdEntry = await post(130, idOf('5000'), idOf('1010'), 40, { tagLine1: rd });
check('an R&D dimension can be attached while the project is active', true);
await db.exec(`release savepoint ${rdEntry.sp}`);
await expectRejected(
  'the dimension on a posted line cannot be changed afterwards',
  `update fin.journal_line set rd_project_id=null where entry_id=$1`,
  [rdEntry.entryId],
  'FIN-ENTRY-IMMUTABLE',
);
await db.query(`update fin.rd_project set status='CLOSED', closed_on=now() where id=$1`, [rd]);
const closedRd = await (async () => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let message = null;
  try {
    await post(131, idOf('5000'), idOf('1010'), 40, { tagLine1: rd });
  } catch (e) {
    message = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  return message ?? '';
})();
check(
  'allocating to a closed R&D project is refused',
  closedRd.includes('FIN-RD-PROJECT-CLOSED'),
  closedRd.slice(0, 90) || 'no error raised',
);

// 6. reversal restores the books without editing them
await db.query(
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,reversal_of_id,posted_at)
   values (gen_random_uuid(),$1,140,'2026-11-15',$2,'BDT','Reversal of 110','POSTED','REVERSAL',$3,now())`,
  [A, periodA, good.entryId],
);
const reversalId = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=140`, [A])).rows[0]
  .id;
await db.query(
  `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
   select gen_random_uuid(),$1,$2,line_no,account_id,credit,debit,currency from fin.journal_line where entry_id=$3`,
  [A, reversalId, good.entryId],
);
await db.query(`update fin.journal_entry set status='REVERSED', reversed_by_id=$1 where id=$2`, [
  reversalId,
  good.entryId,
]);
const totals = (
  await db.query(
    `select coalesce(sum(base_debit),0) d, coalesce(sum(base_credit),0) c
       from fin.journal_line l join fin.journal_entry e on e.id=l.entry_id
      where e.tenant_id=$1 and e.status in ('POSTED','REVERSED') and e.entry_no in (110,140)`,
    [A],
  )
).rows[0];
check(
  'reversal nets the pair to zero without altering the original',
  String(totals.d) === String(totals.c),
  `debit=${totals.d} credit=${totals.c}`,
);

// 6b. the lock's second door (epic E21, defect D-89): a correction is recorded, never re-made
//
// Oct is posted into while open, then closed. From then on the only write the month admits besides the
// closing transfer (E17) is the *recording* of a reversal — and the mark must name the posted reversal of
// that very entry, or it is refused.
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-10','2026-10-01','2026-10-31','OPEN')`,
  [A],
);
const october = (await db.query(`select id from fin.fiscal_period where tenant_id=$1 and code='2026-10'`, [A]))
  .rows[0].id;
const postIn = async (entryNo, date, periodId) => {
  await db.query(
    `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,reversal_of_id)
     values (gen_random_uuid(),$1,$2,$3,$4,'BDT','second-door probe','DRAFT','MANUAL',null)`,
    [A, entryNo, date, periodId],
  );
  const id = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=$2`, [A, entryNo]))
    .rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,$3,70,0,'BDT'),(gen_random_uuid(),$1,$2,2,$4,0,70,'BDT')`,
    [A, id, idOf('1010'), idOf('4000')],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [id]);
  return id;
};
const octoberEntry = await postIn(150, '2026-10-20', october);
await db.query(`update fin.fiscal_period set status='CLOSED', closed_at=now() where id=$1`, [october]);

// the reversal, posted in the open November, is the only acceptable evidence
await db.query(
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,reversal_of_id,posted_at)
   values (gen_random_uuid(),$1,151,'2026-11-02',$2,'BDT','Reversal of 150','POSTED','REVERSAL',$3,now())`,
  [A, periodA, octoberEntry],
);
const octoberReversal = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=151`, [A]))
  .rows[0].id;
const octoberManual = await postIn(152, '2026-11-03', periodA);

await expectRejected(
  'a mark naming no entry is refused',
  `update fin.journal_entry set status='REVERSED', reversed_by_id=null where id=$1`,
  [octoberEntry],
  'FIN-ENTRY-IMMUTABLE',
);
await expectRejected(
  'a mark naming a random identifier is refused',
  `update fin.journal_entry set status='REVERSED', reversed_by_id=gen_random_uuid() where id=$1`,
  [octoberEntry],
  'FIN-ENTRY-IMMUTABLE',
);
await expectRejected(
  'a mark naming a manual entry is refused',
  `update fin.journal_entry set status='REVERSED', reversed_by_id=$1 where id=$2`,
  [octoberManual, octoberEntry],
  'FIN-ENTRY-IMMUTABLE',
);
await expectRejected(
  'a mark that rewrites the description is refused inside the locked month',
  `update fin.journal_entry set status='REVERSED', reversed_by_id=$1, description='rewritten' where id=$2`,
  [octoberReversal, octoberEntry],
  null,
);
await expectRejected(
  'a reversal entry cannot be posted into the locked month',
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,reversal_of_id)
   values (gen_random_uuid(),$1,153,'2026-10-25',$2,'BDT','late reversal','DRAFT','REVERSAL',$3)`,
  [A, october, octoberEntry],
  'FIN-PERIOD-CLOSED',
);
await db.query(`update fin.journal_entry set status='REVERSED', reversed_by_id=$1 where id=$2`, [
  octoberReversal,
  octoberEntry,
]);
const markedStatus = (
  await db.query(`select status, reversed_by_id from fin.journal_entry where id=$1`, [octoberEntry])
).rows[0];
check(
  'the recording of a reversal is admitted into the locked month (E21)',
  markedStatus.status === 'REVERSED' && markedStatus.reversed_by_id === octoberReversal,
  `status=${markedStatus.status}`,
);

// 7. cross-tenant reads of entries
const entriesOfB = (await db.query(`select count(*)::int n from fin.journal_entry where tenant_id=$1`, [B])).rows[0].n;
check('tenant A sees no entries of tenant B', entriesOfB === 0, `rows=${entriesOfB}`);
await expectRejected(
  'tenant A cannot write an entry into tenant B',
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description)
   values (gen_random_uuid(),$1,1,'2026-11-15',gen_random_uuid(),'BDT','cross tenant')`,
  [B],
);

await db.exec('commit');

// 8. the AI authority boundary covers money: entry.post cannot be granted to an agent
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
await db.query(
  `insert into platform.role (id,tenant_id,code,name,is_system) values ($1,$2,'POSTER','Poster',false)`,
  ['0192f0aa-0000-7000-8000-0000000000a3', A],
);
await db.query(`insert into platform.role_permission (tenant_id,role_id,permission_code) values ($1,$2,'finance.entry.post')`, [
  A,
  '0192f0aa-0000-7000-8000-0000000000a3',
]);
const aiErr = await expectRejected(
  'the database refuses to give an AI actor the right to post',
  `insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3)`,
  [A, USER_AI_A, '0192f0aa-0000-7000-8000-0000000000a3'],
);
check('the refusal names AI-AUTHORITY-DENIED', (aiErr ?? '').includes('AI-AUTHORITY-DENIED'), (aiErr ?? '').slice(0, 90));
await db.exec('commit');

await db.exec('reset role');
console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
