/**
 * Reporting, close and import evidence (epic E04b).
 *
 * Runs the canonical DDL against a real PostgreSQL engine (PGlite, PostgreSQL compiled to
 * WASM) and asserts, as the runtime role:
 *
 *   1. every new table fails closed without tenant context and is RLS-forced;
 *   2. one tenant cannot read or write another's statements, mappings, imports or close runs;
 *   3. an account cannot be mapped to the wrong statement, to a computed line, or across tenants;
 *   4. a section with mapped accounts cannot silently change statement;
 *   5. a posted import batch, and its rows, are history;
 *   6. a period can have only one recorded closure.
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
for (const tenant of [A, B]) {
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable)
     values (gen_random_uuid(),$1,'1010','Cash','ASSET','DEBIT',true),
            (gen_random_uuid(),$1,'4000','Revenue','INCOME','CREDIT',true),
            (gen_random_uuid(),$1,'3000','Retained earnings','EQUITY','CREDIT',true)`,
    [tenant],
  );
  await db.query(
    `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order)
     values (gen_random_uuid(),$1,'BS','BS-ASSET-CURRENT','Current assets','DEBIT',20),
            (gen_random_uuid(),$1,'BS','BS-EQUITY-RESULT','Current period result','CREDIT',60)`,
    [tenant],
  );
  await db.query(
    `update fin.statement_section set is_current_result = true
      where tenant_id=$1 and code='BS-EQUITY-RESULT'`,
    [tenant],
  );
  await db.query(
    `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order)
     values (gen_random_uuid(),$1,'PL','PL-INCOME','Operating income','CREDIT',10)`,
    [tenant],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [tenant],
  );
}

// ------------------------------------------------------------ structural assertions
const tables = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname='fin' and c.relkind='r'
        and c.relname in ('statement_section','account_mapping','close_run','close_step','import_batch','import_row')
      order by 1`,
  )
).rows;
check('the reporting layer adds six tables', tables.length === 6, tables.map((t) => t.relname).join(','));
for (const t of tables) {
  check(`RLS enabled on fin.${t.relname}`, t.relrowsecurity === true);
  check(`RLS forced on fin.${t.relname}`, t.relforcerowsecurity === true);
}

const deletable = (
  await db.query(
    `select table_name from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and privilege_type='DELETE'
        and table_name in ('close_run','close_step','import_batch','import_row','statement_section')`,
  )
).rows;
check('close runs and imports carry no DELETE privilege', deletable.length === 0, JSON.stringify(deletable));
const mappingDelete = (
  await db.query(
    `select 1 from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and privilege_type='DELETE' and table_name='account_mapping'`,
  )
).rows;
check('a wrong mapping can be removed (mapping is configuration, not history)', mappingDelete.length === 1);

// B's section id is captured before the runtime role takes over: under RLS, tenant A must
// not be able to read it, which is exactly what the next assertion proves.
const bSectionId = (
  await db.query(`select id from fin.statement_section where tenant_id=$1 and code='BS-ASSET-CURRENT'`, [B])
).rows[0].id;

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

for (const table of ['statement_section', 'account_mapping', 'close_run', 'close_step', 'import_batch', 'import_row']) {
  const n = (await db.query(`select count(*)::int n from fin.${table}`)).rows[0].n;
  check(`no tenant context: fin.${table} is empty`, n === 0, `rows=${n}`);
}

await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);

const sections = (await db.query(`select code from fin.statement_section order by code`)).rows.map((r) => r.code);
check('the tenant sees its own sections only', sections.length === 3 && !sections.includes('ZZ'), sections.join(','));
const accounts = (await db.query(`select id, code from fin.account where tenant_id=$1`, [A])).rows;
const idOf = (code) => accounts.find((a) => a.code === code).id;
const sectionRows = (await db.query(`select id, code, statement from fin.statement_section where tenant_id=$1`, [A])).rows;
const sectionOf = (code) => sectionRows.find((s) => s.code === code).id;

// a correct mapping is accepted
await db.query(`insert into fin.account_mapping (tenant_id,account_id,section_id) values ($1,$2,$3)`, [
  A,
  idOf('1010'),
  sectionOf('BS-ASSET-CURRENT'),
]);
check('an asset maps to a balance-sheet section', true);

await expectRejected(
  'revenue cannot be mapped to the balance sheet',
  `insert into fin.account_mapping (tenant_id,account_id,section_id) values ($1,$2,$3)`,
  [A, idOf('4000'), sectionOf('BS-ASSET-CURRENT')],
  'FIN-SECTION-TYPE-MISMATCH',
);
await expectRejected(
  'no account may map to a computed line',
  `insert into fin.account_mapping (tenant_id,account_id,section_id) values ($1,$2,$3)`,
  [A, idOf('1010'), sectionOf('BS-EQUITY-RESULT')],
  'FIN-SECTION-TYPE-MISMATCH',
);
const otherSection = bSectionId;
// RLS hides the other tenant's section, so the mapping fails as "unknown" rather than
// "wrong tenant" — the refusal that reveals the least is the right one.
await expectRejected(
  'a mapping cannot join a section from another tenant',
  `insert into fin.account_mapping (tenant_id,account_id,section_id) values ($1,$2,$3)`,
  [A, idOf('1010'), otherSection],
  'FIN-SECTION-UNKNOWN',
);
await expectRejected(
  'a section with mapped accounts cannot change statement',
  `update fin.statement_section set statement='PL' where id=$1`,
  [sectionOf('BS-ASSET-CURRENT')],
  'FIN-SECTION-IN-USE',
);

// imports ---------------------------------------------------------------------
const batch = async (debit, credit, status = 'STAGED') => {
  await db.query(
    `insert into fin.import_batch (id,tenant_id,kind,status,entry_date,currency,row_count,total_debit,total_credit)
     values (gen_random_uuid(),$1,'OPENING',$2,'2026-11-01','BDT',2,$3,$4)`,
    [A, status, debit, credit],
  );
  return (await db.query(`select id from fin.import_batch where tenant_id=$1 order by created_at desc limit 1`, [A]))
    .rows[0].id;
};

const staged = await batch(100, 100);
await db.query(
  `insert into fin.import_row (id,tenant_id,batch_id,row_no,account_code,debit,credit)
   values (gen_random_uuid(),$1,$2,1,'1010',100,0),(gen_random_uuid(),$1,$2,2,'3000',0,100)`,
  [A, staged],
);
check('a balanced opening batch can be staged with rows', true);

await expectRejected(
  'a posted batch may not claim unbalanced totals',
  `insert into fin.import_batch (id,tenant_id,kind,status,entry_date,currency,row_count,total_debit,total_credit,entry_id)
   values (gen_random_uuid(),$1,'OPENING','POSTED','2026-11-01','BDT',2,100,90,gen_random_uuid())`,
  [A],
);
await expectRejected(
  'a posted batch must point at the entry it produced',
  `insert into fin.import_batch (id,tenant_id,kind,status,entry_date,currency,row_count,total_debit,total_credit)
   values (gen_random_uuid(),$1,'OPENING','POSTED','2026-11-01','BDT',2,100,100)`,
  [A],
);

// posting the batch for real, then proving it is history
await db.query(
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status)
   values (gen_random_uuid(),$1,1,'2026-11-01',
           (select id from fin.fiscal_period where tenant_id=$1),'BDT','opening','DRAFT')`,
  [A],
);
const entryId = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=1`, [A])).rows[0].id;
await db.query(
  `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
   values (gen_random_uuid(),$1,$2,1,$3,100,0,'BDT'),(gen_random_uuid(),$1,$2,2,$4,0,100,'BDT')`,
  [A, entryId, idOf('1010'), idOf('3000')],
);
await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [entryId]);
await db.query(
  `update fin.import_batch set status='POSTED', entry_id=$1, posted_at=now() where id=$2`,
  [entryId, staged],
);
check('a balanced batch can be marked posted', true);
await expectRejected(
  'a posted batch cannot be edited',
  `update fin.import_batch set failure_detail='rewritten' where id=$1`,
  [staged],
  'FIN-IMPORT-ALREADY-POSTED',
);
await expectRejected(
  'rows of a posted batch cannot be added',
  `insert into fin.import_row (id,tenant_id,batch_id,row_no,account_code,debit,credit)
   values (gen_random_uuid(),$1,$2,3,'4000',0,50)`,
  [A, staged],
  'FIN-IMPORT-ALREADY-POSTED',
);

// close runs ------------------------------------------------------------------
const periodId = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;
const closeRun = async (status) => {
  await db.query(
    `insert into fin.close_run (id,tenant_id,period_id,status,finished_at,failure_code)
     values (gen_random_uuid(),$1,$2,$3,now(),$4)`,
    [A, periodId, status, status === 'FAILED' ? 'FIN-CLOSE-BLOCKED' : null],
  );
};
await closeRun('CLOSED');
await expectRejected(
  'a period cannot be closed twice',
  `insert into fin.close_run (id,tenant_id,period_id,status,finished_at)
   values (gen_random_uuid(),$1,$2,'CLOSED',now())`,
  [A, periodId],
);
await closeRun('FAILED');
check('a failed attempt is recorded alongside the closure', true);

const runId = (
  await db.query(`select id from fin.close_run where tenant_id=$1 and status='CLOSED'`, [A])
).rows[0].id;
await db.query(
  `insert into fin.close_step (id,tenant_id,run_id,code,status,detail)
   values (gen_random_uuid(),$1,$2,'PERIOD_OPEN','PASSED','period 2026-11 is open')`,
  [A, runId],
);
await expectRejected(
  'a checklist step is recorded once per run',
  `insert into fin.close_step (id,tenant_id,run_id,code,status) values (gen_random_uuid(),$1,$2,'PERIOD_OPEN','PASSED')`,
  [A, runId],
);

// cross tenant -----------------------------------------------------------------
const seenB = (await db.query(`select count(*)::int n from fin.import_batch where tenant_id=$1`, [B])).rows[0].n;
check('tenant A sees none of tenant B imports', seenB === 0, `rows=${seenB}`);
await expectRejected(
  'tenant A cannot stage an import for tenant B',
  `insert into fin.import_batch (id,tenant_id,kind,status,entry_date,currency,row_count,total_debit,total_credit)
   values (gen_random_uuid(),$1,'OPENING','STAGED','2026-11-01','BDT',0,0,0)`,
  [B],
);

await db.exec('commit');
await db.exec('reset role');
console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
