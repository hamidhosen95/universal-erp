/**
 * Equity, cash-flow and drill-down invariants (epic E04c).
 *
 * Runs the canonical DDL against a real PostgreSQL engine (PGlite, PostgreSQL compiled to
 * WASM) and asserts the facts the new statements depend on:
 *
 *   1. cash is a flag on an *asset* account, never a guess from a name;
 *   2. a cash-flow category exists only on a balance-sheet section, and only the three
 *      categories the statement understands;
 *   3. a closing entry names the period it closes, and a period has one live closing entry;
 *   4. the indexes the new reports scan exist (dates on entries, accounts on lines);
 *   5. none of this weakens tenant isolation: the new columns are on tables that are
 *      already RLS-forced, and tenant A still cannot read tenant B's classification.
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
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
     values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
            (gen_random_uuid(),$1,'1200','Receivables','ASSET','DEBIT',true,false),
            (gen_random_uuid(),$1,'2000','Payables','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'4000','Sales','INCOME','CREDIT',true,false)`,
    [tenant],
  );
  await db.query(
    `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order,cashflow_category)
     values (gen_random_uuid(),$1,'BS','BS-ASSET-CURRENT','Current assets','DEBIT',20,'OPERATING'),
            (gen_random_uuid(),$1,'BS','BS-LIABILITY-CURRENT','Current liabilities','CREDIT',40,'OPERATING'),
            (gen_random_uuid(),$1,'PL','PL-INCOME','Operating income','CREDIT',10,null)`,
    [tenant],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [tenant],
  );
}

// ------------------------------------------------------------ structural assertions
const columns = (
  await db.query(
    `select table_name, column_name, is_nullable, column_default
       from information_schema.columns
      where table_schema='fin'
        and ((table_name='account' and column_name='is_cash')
          or (table_name='statement_section' and column_name='cashflow_category')
          or (table_name='journal_entry' and column_name='closes_period_id'))
      order by 1,2`,
  )
).rows;
check('the three new columns exist', columns.length === 3, columns.map((c) => `${c.table_name}.${c.column_name}`).join(','));
const isCash = columns.find((c) => c.column_name === 'is_cash');
check('is_cash is NOT NULL and defaults to false', isCash?.is_nullable === 'NO' && /false/.test(isCash?.column_default ?? ''), JSON.stringify(isCash));
check(
  'cashflow_category is nullable (unclassified is a real state)',
  columns.find((c) => c.column_name === 'cashflow_category')?.is_nullable === 'YES',
);

const indexes = (
  await db.query(
    `select indexname from pg_indexes
      where schemaname='fin'
        and indexname in ('closing_entry_one_per_period','entry_status_date_idx','line_account_entry_idx')`,
  )
).rows.map((r) => r.indexname);
for (const name of ['closing_entry_one_per_period', 'entry_status_date_idx', 'line_account_entry_idx']) {
  check(`index fin.${name} exists`, indexes.includes(name), indexes.join(','));
}

const bSectionId = (
  await db.query(`select id from fin.statement_section where tenant_id=$1 and code='BS-ASSET-CURRENT'`, [B])
).rows[0].id;
const accounts = (await db.query(`select id, code from fin.account where tenant_id=$1`, [A])).rows;
const idOf = (code) => accounts.find((a) => a.code === code).id;
const period = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;
const bAccountId = (await db.query(`select id from fin.account where tenant_id=$1 and code='1010'`, [B])).rows[0].id;

// ---------------------------------------------------------------- as the runtime role
await db.exec('set role app_rw');
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);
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

// 1. cash is an asset-only fact
await expectRejected(
  'a liability cannot be flagged as cash',
  `update fin.account set is_cash = true where tenant_id=$1 and code='2000'`,
  [A],
  'account_cash_chk',
);
const cashFlagged = (
  await db.query(`select count(*)::int n from fin.account where tenant_id=$1 and is_cash`, [A])
).rows[0].n;
check('exactly the bank account is cash', cashFlagged === 1, `accounts=${cashFlagged}`);

// 2. a cash-flow category belongs to a balance-sheet section, and to no other value
await expectRejected(
  'a profit-and-loss section cannot carry a cash-flow category',
  `update fin.statement_section set cashflow_category = 'OPERATING' where tenant_id=$1 and code='PL-INCOME'`,
  [A],
  'section_cashflow_statement_chk',
);
await expectRejected(
  'an invented cash-flow category is refused',
  `update fin.statement_section set cashflow_category = 'PROFIT' where tenant_id=$1 and code='BS-ASSET-CURRENT'`,
  [A],
  'section_cashflow_chk',
);
await db.query(
  `update fin.statement_section set cashflow_category = null where tenant_id=$1 and code='BS-ASSET-CURRENT'`,
  [A],
);
const unclassified = (
  await db.query(
    `select count(*)::int n from fin.statement_section where tenant_id=$1 and cashflow_category is null`,
    [A],
  )
).rows[0].n;
check('a section can be left unclassified, which blocks the statement rather than guessing', unclassified === 2, `sections=${unclassified}`);
await db.query(
  `update fin.statement_section set cashflow_category = 'OPERATING' where tenant_id=$1 and code='BS-ASSET-CURRENT'`,
  [A],
);

// 3. a closing entry names its period, and a period closes once
const monthEnd = '2026-11-30';
await expectRejected(
  'a closing entry without a period is refused',
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,status)
   values (gen_random_uuid(),$1,901,$2,$3,'BDT','unscoped closing','CLOSING','DRAFT')`,
  [A, monthEnd, period],
  'entry_closing_target_chk',
);
await expectRejected(
  'an ordinary entry cannot claim to close a period',
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,status,closes_period_id)
   values (gen_random_uuid(),$1,902,$2,$3,'BDT','manual with a period','MANUAL','DRAFT',$3)`,
  [A, monthEnd, period],
  'entry_closing_target_chk',
);
await db.query(
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,status,closes_period_id,posted_at)
   values (gen_random_uuid(),$1,903,$2,$3,'BDT','closing 2026-11','CLOSING','POSTED',$3,now())`,
  [A, monthEnd, period],
);
await expectRejected(
  'the same period cannot be closed twice',
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,status,closes_period_id,posted_at)
   values (gen_random_uuid(),$1,904,$2,$3,'BDT','closing again','CLOSING','POSTED',$3,now())`,
  [A, monthEnd, period],
  'closing_entry_one_per_period',
);
const closings = (
  await db.query(
    `select count(*)::int n from fin.journal_entry where tenant_id=$1 and closes_period_id is not null`,
    [A],
  )
).rows[0].n;
check('exactly one closing entry exists for the period', closings === 1, `entries=${closings}`);

// 4. the classification is tenant data: A cannot see or change B's
const seen = (
  await db.query(
    `select count(*)::int n from fin.statement_section where tenant_id=$1 and cashflow_category is not null`,
    [B],
  )
).rows[0].n;
check('a tenant cannot read another tenant’s cash-flow classification', seen === 0, `visible=${seen}`);
const touched = await db.query(
  `update fin.statement_section set cashflow_category = 'FINANCING' where id=$1`,
  [bSectionId],
);
check('a tenant cannot reclassify another tenant’s section', touched.affectedRows === 0, `rows=${touched.affectedRows}`);
const touchedAccount = await db.query(`update fin.account set is_cash = false where id=$1`, [bAccountId]);
check('a tenant cannot un-flag another tenant’s cash account', touchedAccount.affectedRows === 0, `rows=${touchedAccount.affectedRows}`);
await db.exec('commit');
await db.exec('reset role');

console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
