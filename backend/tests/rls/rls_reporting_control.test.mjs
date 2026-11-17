/**
 * Negative controls for statements, close and imports (epic E04b).
 *
 * Each control disables one guard inside a transaction that is rolled back, shows the
 * forbidden operation **succeeds** while it is disabled, and shows it is refused again
 * afterwards. Without this, "a revenue account cannot be reported as an asset" would be a
 * claim about a test rather than a statement about the software.
 *
 *   A. drop the mapping trigger        -> revenue maps to the balance sheet
 *   B. drop the import guard           -> a posted batch can be rewritten
 *   C. drop the closure unique index   -> one period is closed twice
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const A = '0192f0aa-0000-7000-8000-00000000000a';

let failures = 0;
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
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A],
);
await db.query(
  `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable)
   values (gen_random_uuid(),$1,'1010','Cash','ASSET','DEBIT',true),
          (gen_random_uuid(),$1,'4000','Revenue','INCOME','CREDIT',true)`,
  [A],
);
await db.query(
  `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order)
   values (gen_random_uuid(),$1,'BS','BS-ASSET-CURRENT','Current assets','DEBIT',20)`,
  [A],
);
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
  [A],
);
const accounts = (await db.query(`select id, code from fin.account where tenant_id=$1`, [A])).rows;
const idOf = (code) => accounts.find((a) => a.code === code).id;
const sectionId = (await db.query(`select id from fin.statement_section where tenant_id=$1`, [A])).rows[0].id;
const periodId = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;

const attempt = async (sql, params = []) => {
  try {
    await db.query(sql, params);
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
};

const mapRevenue = `insert into fin.account_mapping (tenant_id,account_id,section_id) values ($1,$2,$3)`;

// ------------------------------------------------------------------- control A
console.log('# control A: disable the mapping trigger\n');
const baselineMap = await attempt(mapRevenue, [A, idOf('4000'), sectionId]);
check('baseline — revenue cannot be mapped to the balance sheet', (baselineMap ?? '').includes('FIN-SECTION-TYPE-MISMATCH'),
  (baselineMap ?? 'no error').slice(0, 80));

await db.exec('begin');
await db.exec('drop trigger trg_mapping_valid on fin.account_mapping');
const withTriggerOff = await attempt(mapRevenue, [A, idOf('4000'), sectionId]);
check('with the trigger dropped, the same mapping succeeds', withTriggerOff === null, withTriggerOff ?? 'mapped');
const mapped = (
  await db.query(`select count(*)::int n from fin.account_mapping where account_id=$1`, [idOf('4000')])
).rows[0].n;
check('and the revenue account really reports into an asset section', mapped === 1, `rows=${mapped}`);
await db.exec('rollback');
const afterRollback = await attempt(mapRevenue, [A, idOf('4000'), sectionId]);
check('after rollback the guard refuses again', (afterRollback ?? '').includes('FIN-SECTION-TYPE-MISMATCH'),
  (afterRollback ?? 'no error').slice(0, 80));

// ------------------------------------------------------------------- control B
console.log('\n# control B: disable the import guard\n');
await db.query(
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,posted_at)
   values (gen_random_uuid(),$1,1,'2026-11-01',$2,'BDT','opening','POSTED',now())`,
  [A, periodId],
);
const entryId = (await db.query(`select id from fin.journal_entry where tenant_id=$1`, [A])).rows[0].id;
await db.query(
  `insert into fin.import_batch (id,tenant_id,kind,status,entry_date,currency,row_count,total_debit,total_credit,entry_id,posted_at)
   values (gen_random_uuid(),$1,'OPENING','POSTED','2026-11-01','BDT',2,100,100,$2,now())`,
  [A, entryId],
);
const batchId = (await db.query(`select id from fin.import_batch where tenant_id=$1`, [A])).rows[0].id;
const rewrite = `update fin.import_batch set total_debit=1, total_credit=1 where id=$1`;
const baselineEdit = await attempt(rewrite, [batchId]);
check('baseline — a posted batch cannot be rewritten', (baselineEdit ?? '').includes('FIN-IMPORT-ALREADY-POSTED'),
  (baselineEdit ?? 'no error').slice(0, 80));

await db.exec('begin');
await db.exec('drop trigger trg_import_batch_guard on fin.import_batch');
const edited = await attempt(rewrite, [batchId]);
check('with the guard dropped, a posted batch is rewritten', edited === null, edited ?? 'rewritten');
await db.exec('rollback');
const restored = await attempt(rewrite, [batchId]);
check('after rollback the guard refuses again', (restored ?? '').includes('FIN-IMPORT-ALREADY-POSTED'),
  (restored ?? 'no error').slice(0, 80));

// ------------------------------------------------------------------- control C
console.log('\n# control C: disable the closure uniqueness rule\n');
const close = `insert into fin.close_run (id,tenant_id,period_id,status,finished_at)
               values (gen_random_uuid(),$1,$2,'CLOSED',now())`;
await db.query(close, [A, periodId]);
const baselineClose = await attempt(close, [A, periodId]);
check('baseline — a period cannot be closed twice', baselineClose !== null, baselineClose ?? 'no error');

await db.exec('begin');
await db.exec('drop index fin.close_run_one_closed_idx');
const twice = await attempt(close, [A, periodId]);
check('with the index dropped, the period closes twice', twice === null, twice ?? 'closed twice');
await db.exec('rollback');
const afterIndex = await attempt(close, [A, periodId]);
check('after rollback the rule refuses again', afterIndex !== null, afterIndex ?? 'no error');
const closedRuns = (
  await db.query(`select count(*)::int n from fin.close_run where status='CLOSED' and period_id=$1`, [periodId])
).rows[0].n;
check('exactly one closure is recorded', closedRuns === 1, `runs=${closedRuns}`);

console.log(`\n${failures === 0 ? 'RESULT: PASS (every guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
