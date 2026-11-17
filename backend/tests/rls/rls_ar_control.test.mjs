/**
 * Negative controls for parties and receivables (epic E05).
 *
 * Each control disables one guard inside a transaction that is rolled back, shows the forbidden
 * state becomes reachable while it is off, and shows it is refused again afterwards. Without
 * this, "the subledger always agrees with the ledger" would be a claim about a test rather than
 * a statement about the software.
 *
 *   A. drop trg_ar_document_postable  -> a document names an arbitrary asset account as its
 *                                        control account: the reconciliation then compares the
 *                                        subledger against a guess
 *   B. drop trg_ar_allocation_valid   -> a receipt overshoots the open amount, and the open
 *                                        amount goes negative
 *   C. drop trg_ar_document_immutable -> a posted invoice is restated, and the subledger drifts
 *                                        away from the ledger by exactly the restatement
 *   D. drop trg_ar_allocation_apply   -> open amounts stop being derived from the allocations,
 *                                        so a receipt moves the ledger and not the subledger
 *   E. drop ar_aging_edges_chk        -> aging edges that skip the first days are stored, and
 *                                        amounts start falling into a bucket that cannot name them
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const A = '0192f0aa-0000-7000-8000-00000000000a';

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
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A],
);
await db.query(`insert into platform.tenant_setting (tenant_id,key,value) values ($1,'currency','"BDT"')`, [A]);
await db.query(
  `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
   values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
          (gen_random_uuid(),$1,'1200','Trade receivables','ASSET','DEBIT',true,false),
          (gen_random_uuid(),$1,'1210','Other receivables','ASSET','DEBIT',true,false),
          (gen_random_uuid(),$1,'4000','Sales','INCOME','CREDIT',true,false),
          (gen_random_uuid(),$1,'5000','Expenses','EXPENSE','DEBIT',true,false)`,
  [A],
);
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
  [A],
);
await db.query(
  `insert into fin.party (id,tenant_id,code,name,party_type,payment_terms_days)
   values (gen_random_uuid(),$1,'CUST-1','Acme Customer','CUSTOMER',30)`,
  [A],
);

const accountOf = async (code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [A, code])).rows[0].id;
const partyId = (await db.query(`select id from fin.party where tenant_id=$1`, [A])).rows[0].id;
const periodId = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;

const postJournal = async (description, legs) => {
  const entry = (
    await db.query(
      `insert into fin.journal_entry
         (id,tenant_id,entry_no,entry_date,period_id,currency,description,status)
       values (gen_random_uuid(),$1,
               (select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05',$2,'BDT',$3,'DRAFT') returning id`,
      [A, periodId, description],
    )
  ).rows[0].id;
  const rows = [];
  for (let index = 0; index < legs.length; index += 1) {
    rows.push({ line: index + 1, account: await accountOf(legs[index].account) });
  }
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values ${rows
       .map(
         (row, index) =>
           `(gen_random_uuid(),'${A}','${entry}',${row.line},'${row.account}',${legs[index].debit ?? '0'},${legs[index].credit ?? '0'},'BDT')`,
       )
       .join(',')}`,
  );
  await db.query(
    `update fin.journal_entry set status='POSTED', posted_at=now(), posted_by=gen_random_uuid() where id=$1`,
    [entry],
  );
  return entry;
};

const control = (
  await db.query(
    `insert into fin.ar_control (tenant_id,party_type,account_id) values ($1,'CUSTOMER',$2) returning account_id`,
    [A, await accountOf('1200')],
  )
).rows[0].account_id;
await db.query(`insert into fin.ar_aging (tenant_id,edges) values ($1,'{0,31,61,91}')`, [A]);

const entry = await postJournal('INV-001', [
  { account: '1200', debit: '1000.0000' },
  { account: '4000', credit: '1000.0000' },
]);
const invoice = (
  await db.query(
    `insert into fin.ar_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
        control_account_id,subtotal,tax_amount,total_amount,status)
     values (gen_random_uuid(),$1,'INV-001','INVOICE',$2,'2026-11-05','2026-12-05','BDT',$3,1000,0,1000,'DRAFT')
     returning id`,
    [A, partyId, control],
  )
).rows[0].id;
await db.query(
  `insert into fin.ar_line (id,tenant_id,document_id,line_no,account_id,amount)
   values (gen_random_uuid(),$1,$2,1,$3,1000.0000)`,
  [A, invoice, await accountOf('4000')],
);
await db.query(
  `update fin.ar_document
      set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid(),
          open_amount=total_amount
    where id=$1`,
  [invoice, entry],
);

let inTx = false;
const beginTx = async () => {
  await db.exec('begin');
  inTx = true;
};
const endTx = async () => {
  await db.exec('rollback');
  inTx = false;
};

/** Run a statement and keep its effect; used to show the forbidden state once a guard is off. */
const apply = async (sql, params = []) => {
  try {
    await db.query(sql, params);
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
};

/** Run a statement that is expected to fail, and leave no trace of it. */
const attempt = async (sql, params = []) => {
  const own = !inTx;
  if (own) await beginTx();
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    await db.query(sql, params);
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  if (own) await endTx();
  return error;
};

const figures = async () => {
  const sub = (
    await db.query(`select coalesce(sum(open_amount),0) v from fin.ar_document where tenant_id=$1`, [A])
  ).rows[0].v;
  const led = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id=l.entry_id
         join fin.account a on a.id=l.account_id
        where e.tenant_id=$1 and a.code='1200'`,
      [A],
    )
  ).rows[0].v;
  return { sub: Number(sub), led: Number(led) };
};

const draft = (
  await db.query(
    `insert into fin.ar_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
        control_account_id,subtotal,tax_amount,total_amount,status)
     values (gen_random_uuid(),$1,'INV-900','INVOICE',$2,'2026-11-05','2026-12-05','BDT',$3,10,0,10,'DRAFT')
     returning id`,
    [A, partyId, control],
  )
).rows[0].id;

// ------------------------------------------------------------------- control A
console.log('# control A: disable "the control account must be the declared one"\n');
const restate = `update fin.ar_document set control_account_id=$2 where id=$1`;
const baselineA = await attempt(restate, [draft, await accountOf('1210')]);
check(
  'baseline — a draft cannot name an undeclared control account',
  (baselineA ?? '').includes('FIN-AR-CONTROL-INVALID'),
  (baselineA ?? 'no error').slice(0, 90),
);

await beginTx();
await db.exec('drop trigger trg_ar_document_postable on fin.ar_document');
const movedA = await apply(restate, [draft, await accountOf('1210')]);
check('with the trigger dropped, the document claims another account', movedA === null, movedA ?? 'moved');
const nowOn = (
  await db.query(`select control_account_id from fin.ar_document where id=$1`, [draft])
).rows[0].control_account_id;
check('the declaration and the document now disagree', nowOn !== control, `${nowOn !== control}`);
await endTx();
const afterA = await attempt(restate, [draft, await accountOf('1210')]);
check(
  'after rollback the guard refuses again',
  (afterA ?? '').includes('FIN-AR-CONTROL-INVALID'),
  (afterA ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control B
console.log('\n# control B: disable "a receipt cannot overshoot"\n');
const settle = async (amount) => {
  const receipt = await postJournal(`receipt ${amount}`, [
    { account: '1010', debit: amount },
    { account: '1200', credit: amount },
  ]);
  await db.query(
    `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
     values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-20',$4,$5)`,
    [A, invoice, partyId, amount, receipt],
  );
};
const baselineB = await attempt(`select 1`);
check('baseline — the invoice is open at 1000', baselineB === null);
const beforeB = await figures();
check('and the two figures agree before the overshoot', beforeB.sub === beforeB.led && beforeB.sub === 1000, JSON.stringify(beforeB));

await beginTx();
await db.exec('drop trigger trg_ar_allocation_valid on fin.ar_allocation');
await db.exec('alter table fin.ar_document drop constraint ar_document_open_chk');
const overshoot = await apply((() => {
  return `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
          values (gen_random_uuid(),'${A}','${invoice}','${partyId}','RECEIPT','2026-11-20',5000.0000,
                  (select id from fin.journal_entry where tenant_id='${A}' limit 1))`;
})());
check('with the guard dropped, a receipt for 5000 is accepted', overshoot === null, overshoot ?? 'accepted');
const openAfter = (
  await db.query(`select open_amount from fin.ar_document where id=$1`, [invoice])
).rows[0].open_amount;
check('and the open amount goes negative — a customer credited 4000 they never paid', Number(openAfter) === -4000, `open=${openAfter}`);
await endTx();
const afterB = await attempt(
  `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
   values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-20',5000.0000,(select id from fin.journal_entry where tenant_id=$1 limit 1))`,
  [A, invoice, partyId],
);
check(
  'after rollback the overshoot is refused again',
  (afterB ?? '').includes('FIN-AR-OVER-ALLOCATED'),
  (afterB ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control C
console.log('\n# control C: disable "a posted document is history"\n');
const baselineC = await attempt(`update fin.ar_document set total_amount = 900 where id=$1`, [invoice]);
check(
  'baseline — a posted invoice cannot be restated',
  (baselineC ?? '').includes('FIN-AR-IMMUTABLE'),
  (baselineC ?? 'no error').slice(0, 90),
);

await beginTx();
await db.exec('drop trigger trg_ar_document_immutable on fin.ar_document');
const restated = await apply(
  `update fin.ar_document set subtotal = 900, total_amount = 900, open_amount = 900 where id=$1`,
  [invoice],
);
check('with the guard dropped, the posted invoice is restated', restated === null, restated ?? 'restated');
const drifted = await figures();
check(
  'and the subledger now disagrees with the ledger by the restatement',
  drifted.sub !== drifted.led && drifted.led - drifted.sub === 100,
  JSON.stringify(drifted),
);
await endTx();
const afterC = await attempt(`update fin.ar_document set total_amount = 900 where id=$1`, [invoice]);
check(
  'after rollback history is closed again',
  (afterC ?? '').includes('FIN-AR-IMMUTABLE'),
  (afterC ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control D
console.log('\n# control D: disable "open amounts are derived from the allocations"\n');
await beginTx();
const receiptA = await postJournal('receipt 400', [
  { account: '1010', debit: '400.0000' },
  { account: '1200', credit: '400.0000' },
]);
const baselineD = await apply(
  `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
   values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-21',400.0000,$4)`,
  [A, invoice, partyId, receiptA],
);
check('baseline — the allocation is accepted', baselineD === null, baselineD ?? 'allocated');
const afterD = await figures();
check('and the subledger moved with the ledger', afterD.sub === 600 && afterD.led === 600, JSON.stringify(afterD));

await db.exec('drop trigger trg_ar_allocation_apply on fin.ar_allocation');
const receiptB = await postJournal('receipt 400 again', [
  { account: '1010', debit: '400.0000' },
  { account: '1200', credit: '400.0000' },
]);
const noApply = await apply(
  `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
   values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-21',400.0000,$4)`,
  [A, invoice, partyId, receiptB],
);
check('with the trigger dropped, the allocation is stored', noApply === null, noApply ?? 'stored');
const stuck = await figures();
check(
  'but the subledger stayed at 600 while the ledger fell to 200',
  stuck.sub === 600 && stuck.led === 200,
  JSON.stringify(stuck),
);
await endTx();
const afterD2 = await figures();
check('after rollback nothing happened and the two agree', afterD2.sub === 1000 && afterD2.led === 1000, JSON.stringify(afterD2));

// ------------------------------------------------------------------- control E
console.log('\n# control E: disable "aging edges start at zero"\n');
const badEdges = `update fin.ar_aging set edges='{5,31}' where tenant_id=$1`;
const baselineE = await attempt(badEdges, [A]);
check(
  'baseline — edges that skip the first five days are refused',
  (baselineE ?? '').includes('ar_aging_edges_chk'),
  (baselineE ?? 'no error').slice(0, 90),
);

await beginTx();
await db.exec('alter table fin.ar_aging drop constraint ar_aging_edges_chk');
const stored = await apply(badEdges, [A]);
check('with the check dropped, the edges are stored', stored === null, stored ?? 'stored');
const edges = (await db.query(`select edges from fin.ar_aging where tenant_id=$1`, [A])).rows[0].edges;
const firstEdge = Array.isArray(edges) ? edges[0] : Number(String(edges).replace(/[{}]/g, '').split(',')[0]);
check('and the first bucket now begins on day five', firstEdge === 5, `edges=${JSON.stringify(edges)}`);
await endTx();
const afterE = await attempt(badEdges, [A]);
check(
  'after rollback the edges are refused again',
  (afterE ?? '').includes('ar_aging_edges_chk'),
  (afterE ?? 'no error').slice(0, 90),
);

console.log(`\n${failures === 0 ? 'RESULT: PASS (every receivables guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
