/**
 * Negative controls for payables (epic E06).
 *
 * A guard that nothing tests is a comment. Each control here drops one payable guard, shows the
 * forbidden state actually appear, restores it, and shows the refusal return. The point is not
 * that the database refuses — it is that it refuses *because of that guard*, and no other.
 *
 *   A. drop trg_ap_document_postable   -> a bill names an arbitrary account as its payable, so the
 *                                         subledger and the ledger stop talking about the same
 *                                         account;
 *   B. drop trg_ap_allocation_valid    -> a payment overshoots the open amount and the payable goes
 *                                         negative-by-overshoot, i.e. the supplier is paid twice;
 *   C. drop trg_ap_document_immutable  -> a posted bill is restated, and the subledger drifts from
 *                                         the ledger by exactly the restatement;
 *   D. drop trg_ap_allocation_apply    -> open amounts stop being derived from the allocations, and
 *                                         a payment leaves the bill looking unpaid.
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
          (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
          (gen_random_uuid(),$1,'2100','Other payables','LIABILITY','CREDIT',true,false),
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
   values (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30)`,
  [A],
);

const accountOf = async (code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [A, code])).rows[0].id;
const partyId = (await db.query(`select id from fin.party where tenant_id=$1`, [A])).rows[0].id;
await db.query(
  `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
   values ($1,'SUPPLIER',$2,gen_random_uuid())`,
  [A, await accountOf('2000')],
);
const control = await accountOf('2000');

const postJournal = async (description, legs) => {
  const period = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;
  const entry = (
    await db.query(
      `insert into fin.journal_entry
         (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,created_by)
       values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05',$2,'BDT',$3,'DRAFT',gen_random_uuid())
       returning id`,
      [A, period, description],
    )
  ).rows[0].id;
  const rows = [];
  for (let index = 0; index < legs.length; index += 1) {
    rows.push({ line: index + 1, account: await accountOf(legs[index].account), debit: legs[index].debit ?? '0', credit: legs[index].credit ?? '0' });
  }
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values ${rows.map((r) => `(gen_random_uuid(),$1,$2,${r.line},'${r.account}',${r.debit},${r.credit},'BDT')`).join(',')}`,
    [A, entry],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now(), posted_by=gen_random_uuid() where id=$1`, [entry]);
  return entry;
};

// Runs as the owner role on purpose: RLS is not what is under test here, the guard functions are,
// and a superuser connection cannot be stopped by a policy from reaching them.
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
  const sub = (await db.query(`select coalesce(sum(open_amount),0) v from fin.ap_document where tenant_id=$1`, [A]))
    .rows[0].v;
  const led = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id=l.entry_id
         join fin.account a on a.id=l.account_id
        where e.tenant_id=$1 and a.code='2000'`,
      [A],
    )
  ).rows[0].v;
  return { sub: Number(sub), led: Number(led) };
};

const newBill = async (no, amount = '1000.0000') => {
  const entry = await postJournal(`BILL ${no}`, [
    { account: '5000', debit: amount },
    { account: '2000', credit: amount },
  ]);
  const document = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
          currency,control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,$2,'BILL',$3,'2026-11-05','2026-12-05','REF-'||$2,'BDT',$4,$5,0,$5,'DRAFT',gen_random_uuid())
       returning id`,
      [A, no, partyId, control, amount],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,1,$3,$4)`,
    [A, document, await accountOf('5000'), amount],
  );
  await db.query(
    `update fin.ap_document set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid(),
            open_amount = -total_amount where id=$1`,
    [document, entry],
  );
  return document;
};

const bill = await newBill('BILL-001');
const draft = (
  await db.query(
    `insert into fin.ap_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
        currency,control_account_id,subtotal,tax_amount,total_amount,status,created_by)
     values (gen_random_uuid(),$1,'BILL-900','BILL',$2,'2026-11-05','2026-12-05','REF-900','BDT',$3,10,0,10,'DRAFT',gen_random_uuid())
     returning id`,
    [A, partyId, control],
  )
).rows[0].id;

// ------------------------------------------------------------------- control A
console.log("# control A: disable 'the bill must be on the declared payable account'\n");
const restateControl = `update fin.ap_document set control_account_id=$2 where id=$1`;
const baselineA = await attempt(restateControl, [draft, await accountOf('2100')]);
check(
  'baseline — a draft cannot name an undeclared payable account',
  (baselineA ?? '').includes('FIN-AP-CONTROL-INVALID'),
  (baselineA ?? 'no error').slice(0, 90),
);

await beginTx();
await db.exec('drop trigger trg_ap_document_postable on fin.ap_document');
const movedA = await apply(restateControl, [draft, await accountOf('2100')]);
check('with the trigger dropped, the bill claims another account', movedA === null, movedA ?? 'moved');
await endTx();
const afterA = await attempt(restateControl, [draft, await accountOf('2100')]);
check(
  'after rollback the guard refuses again',
  (afterA ?? '').includes('FIN-AP-CONTROL-INVALID'),
  (afterA ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control B
console.log("\n# control B: disable 'a payment cannot overshoot the open amount'\n");
const beforeB = await figures();
check('baseline — the subledger and the ledger agree at -1000', beforeB.sub === beforeB.led && beforeB.sub === -1000, JSON.stringify(beforeB));

await beginTx();
await db.exec('drop trigger trg_ap_allocation_valid on fin.ap_allocation');
await db.exec('alter table fin.ap_document drop constraint ap_document_open_chk');
const payment = await postJournal('over-payment', [
  { account: '2000', debit: '5000.0000' },
  { account: '1010', credit: '5000.0000' },
]);
const overshoot = await apply(
  `insert into fin.ap_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
   values (gen_random_uuid(),$1,$2,$3,'PAYMENT','2026-11-20',5000.0000,$4)`,
  [A, bill, partyId, payment],
);
check('with the guard dropped, a payment of 5000 against a 1000 bill is accepted', overshoot === null, overshoot ?? 'accepted');
const openB = (await db.query(`select open_amount from fin.ap_document where id=$1`, [bill])).rows[0].open_amount;
check('the bill now stands at +4000: the supplier was paid four times over', Number(openB) === 4000, `open=${openB}`);
const afterB = await figures();
// The interesting part, and the reason this guard is not a "reconciliation" check: an
// over-allocation does *not* break the reconciliation. Both sides record the same wrong thing and
// agree with each other. A reconciliation proves internal consistency, never correctness — which is
// exactly why the overshoot itself has to be refused.
check(
  'the overshoot leaves both sides agreeing on a nonsense balance (+4000 payable)',
  afterB.sub === afterB.led && afterB.sub === 4000,
  JSON.stringify(afterB),
);
await endTx();
const restoredB = await attempt(
  `insert into fin.ap_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
   values (gen_random_uuid(),$1,$2,$3,'PAYMENT','2026-11-20',5000.0000,$4)`,
  [A, bill, partyId, payment],
);
check(
  'after rollback the guard refuses again',
  (restoredB ?? '').includes('FIN-AP-OVER-ALLOCATED'),
  (restoredB ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control C
console.log("\n# control C: disable 'a posted bill is history'\n");
// both fields: a bypass that restates a bill restates the open amount with it, and that is what
// puts the subledger out of step with the ledger
const restate = `update fin.ap_document set total_amount = 2000.0000, subtotal = 2000.0000, open_amount = -2000.0000 where id=$1`;
const baselineC = await attempt(restate, [bill]);
check(
  'baseline — a posted bill cannot be restated',
  (baselineC ?? '').includes('FIN-AP-IMMUTABLE'),
  (baselineC ?? 'no error').slice(0, 90),
);

await beginTx();
await db.exec('drop trigger trg_ap_document_immutable on fin.ap_document');
const restated = await apply(restate, [bill]);
check('with the trigger dropped, the posted bill is restated', restated === null, restated ?? 'restated');
const afterC = await figures();
check(
  'the subledger drifts from the ledger by exactly the restatement',
  afterC.sub === afterC.led - 1000,
  JSON.stringify(afterC),
);
await endTx();
const restoredC = await attempt(restate, [bill]);
check(
  'after rollback the guard refuses again',
  (restoredC ?? '').includes('FIN-AP-IMMUTABLE'),
  (restoredC ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control D
console.log("\n# control D: disable 'open amounts are derived from the allocations'\n");
const settle = async (amount) => {
  const entry = await postJournal(`payment ${amount}`, [
    { account: '2000', debit: amount },
    { account: '1010', credit: amount },
  ]);
  await db.query(
    `insert into fin.ap_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
     values (gen_random_uuid(),$1,$2,$3,'PAYMENT','2026-11-20',$4,$5)`,
    [A, bill, partyId, amount, entry],
  );
};

await beginTx();
await db.exec('drop trigger trg_ap_allocation_apply on fin.ap_allocation');
await settle('250.0000');
const staleOpen = (await db.query(`select open_amount from fin.ap_document where id=$1`, [bill])).rows[0].open_amount;
check('with the trigger dropped, a payment leaves the bill looking untouched', Number(staleOpen) === -1000, `open=${staleOpen}`);
const staleFigures = await figures();
check(
  'and the subledger now disagrees with the ledger by the payment',
  staleFigures.sub === staleFigures.led - 250,
  JSON.stringify(staleFigures),
);
await endTx();

await beginTx();
await settle('250.0000');
const derivedOpen = (await db.query(`select open_amount from fin.ap_document where id=$1`, [bill])).rows[0].open_amount;
check('with the trigger back, the same payment moves the open amount', Number(derivedOpen) === -750, `open=${derivedOpen}`);
const derivedFigures = await figures();
check('and the two figures agree again', derivedFigures.sub === derivedFigures.led, JSON.stringify(derivedFigures));
await endTx();

console.log(`\n${failures === 0 ? 'RESULT: PASS (every payables guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
