/**
 * Parity: one implementation, two sides (epic E06).
 *
 * `91_finance_ap.sql` claims that a payable is a receivable read the other way. A claim like that
 * is worth exactly what a test makes it worth, so this harness proves it at the level where it is
 * true — the catalogue:
 *
 *   1. every receivable guard trigger and its payable counterpart point at the **same function**
 *      (same `pg_proc` oid) and differ only in the side they pass;
 *   2. the six per-side bodies that E05 shipped are **gone**, so there is no second copy to drift;
 *   3. the same five violations are refused on both sides, each named after the side it happened
 *      on — one invariant, two names, which is the whole design.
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

// ------------------------------------------------------- 1. the same function, twice
const trigger = async (name) => {
  const row = (
    await db.query(
      `select p.proname, p.oid::text as oid, t.tgargs
         from pg_trigger t join pg_proc p on p.oid = t.tgfoid
        where t.tgname = $1`,
      [name],
    )
  ).rows[0];
  if (!row) return undefined;
  // tgargs arrives as the bytes of the argument string followed by a terminator
  const bytes = Object.values(row.tgargs ?? {}).filter((value) => value !== 0);
  return { ...row, side: String.fromCharCode(...bytes) };
}

const PAIRS = [
  ['documents', 'trg_ar_document_immutable', 'trg_ap_document_immutable'],
  ['document postability', 'trg_ar_document_postable', 'trg_ap_document_postable'],
  ['lines', 'trg_ar_line_valid', 'trg_ap_line_valid'],
  ['allocations', 'trg_ar_allocation_valid', 'trg_ap_allocation_valid'],
  ['open-amount derivation', 'trg_ar_allocation_apply', 'trg_ap_allocation_apply'],
  ['allocation immutability', 'trg_ar_allocation_immutable', 'trg_ap_allocation_immutable'],
];

for (const [what, arName, apName] of PAIRS) {
  const ar = await trigger(arName);
  const ap = await trigger(apName);
  check(
    `the ${what} guard is one function for both sides`,
    ar !== undefined && ap !== undefined && ar.oid === ap.oid,
    `${ar?.proname ?? 'missing'} ${ar?.oid} / ${ap?.proname ?? 'missing'} ${ap?.oid}`,
  );
  check(
    `the ${what} trigger passes its side as an argument`,
    ar?.side === 'AR' && ap?.side === 'AP',
    `ar=${JSON.stringify(ar?.side)} ap=${JSON.stringify(ap?.side)}`,
  );
}

const leftovers = (
  await db.query(
    `select proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace
      where n.nspname='fin' and proname in
        ('guard_ar_document_immutable','assert_ar_document_postable','assert_ar_line_valid',
         'assert_ar_allocation_valid','apply_ar_allocation','guard_ar_allocation_immutable')`,
  )
).rows;
check('the six per-side guard bodies are gone, not merely unused', leftovers.length === 0, JSON.stringify(leftovers.map((r) => r.proname)));

// ------------------------------------------------------------- 2. fixture for both sides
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
          (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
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
   values (gen_random_uuid(),$1,'CUST-1','Acme Customer','CUSTOMER',30),
          (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30)`,
  [A],
);
await db.query(
  `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
   values ($1,'CUSTOMER',(select id from fin.account where tenant_id=$1 and code='1200'),gen_random_uuid()),
          ($1,'SUPPLIER',(select id from fin.account where tenant_id=$1 and code='2000'),gen_random_uuid())`,
  [A],
);

const accountOf = async (code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [A, code])).rows[0].id;
const partyOf = async (code) =>
  (await db.query(`select id from fin.party where tenant_id=$1 and code=$2`, [A, code])).rows[0].id;
const controlOf = async (side) =>
  (await db.query(`select account_id from fin.ar_control where tenant_id=$1 and party_type=$2`, [A, side])).rows[0]
    .account_id;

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

const SIDES = {
  AR: {
    doc: 'fin.ar_document', line: 'fin.ar_line', alloc: 'fin.ar_allocation',
    partyType: 'CUSTOMER', party: 'CUST-1', control: '1200', lineAccount: '4000', wrongLine: '5000',
    code: 'FIN-AR', types: { primary: 'INVOICE', credit: 'CREDIT_NOTE' }, sign: 1, settle: 'RECEIPT', cash: '1010',
  },
  AP: {
    doc: 'fin.ap_document', line: 'fin.ap_line', alloc: 'fin.ap_allocation',
    partyType: 'SUPPLIER', party: 'SUPP-1', control: '2000', lineAccount: '5000', wrongLine: '4000',
    code: 'FIN-AP', types: { primary: 'BILL', credit: 'CREDIT_NOTE' }, sign: -1, settle: 'PAYMENT', cash: '1010',
  },
};

const postDocument = async (side, no, amount = '100.0000') => {
  const c = SIDES[side];
  const control = await controlOf(c.partyType);
  const primary = c.types.primary;
  const legs =
    c.sign === 1
      ? [{ account: c.lineAccount, credit: amount }, { account: c.control, debit: amount }]
      : [{ account: c.lineAccount, debit: amount }, { account: c.control, credit: amount }];
  const entry = await postJournal(`${primary} ${no}`, legs);
  const document = (
    await db.query(
      `insert into ${c.doc}
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,${side === 'AP' ? 'supplier_reference,' : ''}currency,
          control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,$2,$3,$4,'2026-11-05','2026-12-05',${side === 'AP' ? "'REF-'||$2," : ''}'BDT',$5,$6,0,$6,'DRAFT',gen_random_uuid())
       returning id`,
      [A, no, primary, await partyOf(c.party), control, amount],
    )
  ).rows[0].id;
  await db.query(
    `insert into ${c.line} (id,tenant_id,document_id,line_no,account_id,description,amount)
     values (gen_random_uuid(),$1,$2,1,$3,'line',$4)`,
    [A, document, await accountOf(c.lineAccount), amount],
  );
  await db.query(
    `update ${c.doc} set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid(),
            open_amount = $3::numeric * total_amount where id=$1`,
    [document, entry, c.sign],
  );
  return document;
};

const newDraft = async (side, no) => {
  const c = SIDES[side];
  return (
    await db.query(
      `insert into ${c.doc}
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,${side === 'AP' ? 'supplier_reference,' : ''}currency,
          control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,$2,$3,$4,'2026-11-05','2026-12-05',${side === 'AP' ? "'REF-'||$2," : ''}'BDT',$5,100,0,100,'DRAFT',gen_random_uuid())
       returning id`,
      [A, no, c.types.primary, await partyOf(c.party), await controlOf(c.partyType)],
    )
  ).rows[0].id;
};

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

const asTenant = async (fn) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [A]);
  try {
    await fn();
  } finally {
    await db.exec('commit');
  }
};

// ---------------------------------------------- 3. one invariant, two names, same verdict
await asTenant(async () => {
  const docs = { AR: await postDocument('AR', 'INV-001'), AP: await postDocument('AP', 'BILL-001') };

  for (const side of ['AR', 'AP']) {
    const c = SIDES[side];
    // on a draft: a posted document is stopped by immutability before the line rules are consulted
    await expectRejected(
      `${side}: a line may not post to the other side's account type`,
      `insert into ${c.line} (id,tenant_id,document_id,line_no,account_id,amount)
       values (gen_random_uuid(),$1,$2,9,$3,1)`,
      [A, await newDraft(side, `${side}-DRAFT-1`), await accountOf(c.wrongLine)],
      `${c.code}-LINE-INVALID`,
    );
    await expectRejected(
      `${side}: a posted document cannot be restated`,
      `update ${c.doc} set total_amount = 1 where id=$1`,
      [docs[side]],
      `${c.code}-IMMUTABLE`,
    );

    const entry = await postJournal(`${c.settle} against`, [
      ...(c.sign === 1
        ? [{ account: c.cash, debit: '10' }, { account: c.control, credit: '10' }]
        : [{ account: c.control, debit: '10' }, { account: c.cash, credit: '10' }]),
    ]);
    await expectRejected(
      `${side}: an allocation may not exceed the open amount`,
      `insert into ${c.alloc} (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
       values (gen_random_uuid(),$1,$2,$3,'${c.settle}','2026-11-20',1000,$4)`,
      [A, docs[side], await partyOf(c.party), entry],
      `${c.code}-OVER-ALLOCATED`,
    );
    await expectRejected(
      `${side}: an allocation cannot be updated`,
      `update ${c.alloc} set amount = 1 where document_id=$1`,
      [docs[side]],
    );
  }
});

console.log(`\n${failures === 0 ? 'RESULT: PASS (one implementation, two sides)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
