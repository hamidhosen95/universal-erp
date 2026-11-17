/**
 * Negative controls for equity, cash flow and drill-down (epic E04c).
 *
 * Each control disables one guard inside a transaction that is rolled back, shows the
 * forbidden state **becomes reachable** while the guard is off, and shows it is refused
 * again afterwards. Without this, "a liability cannot be cash" would be a claim about a
 * test rather than a statement about the software.
 *
 *   A. drop account_cash_chk            -> a liability can be flagged as cash
 *   B. drop section_cashflow_chk        -> a section can carry a category the statement
 *                                          does not understand (the statement would then
 *                                          reconcile but report nonsense)
 *   C. drop section_cashflow_statement_chk
 *                                       -> a profit-and-loss section takes part in the
 *                                          cash-flow reconciliation instead of the result
 *   D. drop closing_entry_one_per_period
 *                                       -> one period can be closed twice
 *   E. drop entry_closing_target_chk    -> a closing entry loses its period, which is what
 *                                          made E04b's closing cumulative (defect D-19)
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
   values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true),
          (gen_random_uuid(),$1,'2000','Payables','LIABILITY','CREDIT',true)`,
  [A],
);
await db.query(
  `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order,cashflow_category)
   values (gen_random_uuid(),$1,'BS','BS-ASSET-CURRENT','Current assets','DEBIT',20,'OPERATING'),
          (gen_random_uuid(),$1,'PL','PL-INCOME','Operating income','CREDIT',10,null)`,
  [A],
);
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
  [A],
);

const accounts = (await db.query(`select id, code from fin.account where tenant_id=$1`, [A])).rows;
const idOf = (code) => accounts.find((a) => a.code === code).id;
const period = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;

const attempt = async (sql, params = []) => {
  try {
    await db.query(sql, params);
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
};

// ------------------------------------------------------------------- control A
console.log('# control A: disable the "cash is an asset" rule\n');
const flagLiability = `update fin.account set is_cash = true where id=$1`;
const baselineFlag = await attempt(flagLiability, [idOf('2000')]);
check(
  'baseline — a liability cannot be flagged as cash',
  (baselineFlag ?? '').includes('account_cash_chk'),
  (baselineFlag ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('alter table fin.account drop constraint account_cash_chk');
const flagged = await attempt(flagLiability, [idOf('2000')]);
check('with the check dropped, a payable becomes "cash"', flagged === null, flagged ?? 'flagged');
const cashRows = (
  await db.query(`select code from fin.account where tenant_id=$1 and is_cash order by code`, [A])
).rows.map((r) => r.code);
check('and the cash-flow statement would reconcile against a liability', cashRows.join(',') === '2000', cashRows.join(','));
await db.exec('rollback');
const afterFlag = await attempt(flagLiability, [idOf('2000')]);
check(
  'after rollback the rule refuses again',
  (afterFlag ?? '').includes('account_cash_chk'),
  (afterFlag ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control B
console.log('\n# control B: disable the cash-flow category vocabulary\n');
const inventCategory = `update fin.statement_section set cashflow_category = 'PROFIT' where tenant_id=$1 and code='BS-ASSET-CURRENT'`;
const baselineCategory = await attempt(inventCategory, [A]);
check(
  'baseline — an invented category is refused',
  (baselineCategory ?? '').includes('section_cashflow_chk'),
  (baselineCategory ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('alter table fin.statement_section drop constraint section_cashflow_chk');
const invented = await attempt(inventCategory, [A]);
check('with the check dropped, an unknown category is stored', invented === null, invented ?? 'stored');
const inventedRows = (
  await db.query(
    `select cashflow_category from fin.statement_section where tenant_id=$1 and code='BS-ASSET-CURRENT'`,
    [A],
  )
).rows[0].cashflow_category;
check('the section then sits in no cash-flow category at all', inventedRows === 'PROFIT', String(inventedRows));
await db.exec('rollback');
const afterCategory = await attempt(inventCategory, [A]);
check(
  'after rollback the vocabulary is enforced again',
  (afterCategory ?? '').includes('section_cashflow_chk'),
  (afterCategory ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control C
console.log('\n# control C: disable "only balance-sheet sections move cash"\n');
const classifyPL = `update fin.statement_section set cashflow_category = 'INVESTING' where tenant_id=$1 and code='PL-INCOME'`;
const baselinePL = await attempt(classifyPL, [A]);
check(
  'baseline — a profit-and-loss section cannot be classified',
  (baselinePL ?? '').includes('section_cashflow_statement_chk'),
  (baselinePL ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('alter table fin.statement_section drop constraint section_cashflow_statement_chk');
const classified = await attempt(classifyPL, [A]);
check('with the check dropped, an income section is classified', classified === null, classified ?? 'classified');
await db.exec('rollback');
const afterPL = await attempt(classifyPL, [A]);
check(
  'after rollback the statement boundary is enforced again',
  (afterPL ?? '').includes('section_cashflow_statement_chk'),
  (afterPL ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control D
console.log('\n# control D: disable "one closing entry per period"\n');
const close = `insert into fin.journal_entry
                 (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,status,closes_period_id,posted_at)
               values (gen_random_uuid(),$1,$2,'2026-11-30',$3,'BDT','closing 2026-11','CLOSING','POSTED',$3,now())`;
await db.query(close, [A, 901, period]);
const baselineClose = await attempt(close, [A, 902, period]);
check('baseline — a period cannot be closed twice', baselineClose !== null, (baselineClose ?? 'no error').slice(0, 90));

await db.exec('begin');
await db.exec('drop index fin.closing_entry_one_per_period');
const twice = await attempt(close, [A, 903, period]);
check('with the index dropped, the period closes twice', twice === null, twice ?? 'closed twice');
const closedTwice = (
  await db.query(
    `select count(*)::int n from fin.journal_entry where tenant_id=$1 and closes_period_id is not null`,
    [A],
  )
).rows[0].n;
check('and two closing entries now exist for one period', closedTwice === 2, `entries=${closedTwice}`);
await db.exec('rollback');
const afterIndex = await attempt(close, [A, 904, period]);
check('after rollback the rule refuses again', afterIndex !== null, (afterIndex ?? 'no error').slice(0, 90));
const closings = (
  await db.query(
    `select count(*)::int n from fin.journal_entry where tenant_id=$1 and closes_period_id is not null`,
    [A],
  )
).rows[0].n;
check('exactly one closure is recorded', closings === 1, `entries=${closings}`);

// ------------------------------------------------------------------- control E
console.log('\n# control E: disable "a closing entry names its period"\n');
const unscoped = `insert into fin.journal_entry
                    (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,status,posted_at)
                  values (gen_random_uuid(),$1,$2,'2026-11-30',$3,'BDT','unscoped closing','CLOSING','POSTED',now())`;
const baselineUnscoped = await attempt(unscoped, [A, 911, period]);
check(
  'baseline — a closing entry without a period is refused',
  (baselineUnscoped ?? '').includes('entry_closing_target_chk'),
  (baselineUnscoped ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('alter table fin.journal_entry drop constraint entry_closing_target_chk');
const allowed = await attempt(unscoped, [A, 912, period]);
check('with the check dropped, a closing entry loses its period (defect D-19 returns)', allowed === null, allowed ?? 'stored');
await db.exec('rollback');
const afterUnscoped = await attempt(unscoped, [A, 913, period]);
check(
  'after rollback the rule refuses again',
  (afterUnscoped ?? '').includes('entry_closing_target_chk'),
  (afterUnscoped ?? 'no error').slice(0, 90),
);

console.log(`\n${failures === 0 ? 'RESULT: PASS (every new guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
