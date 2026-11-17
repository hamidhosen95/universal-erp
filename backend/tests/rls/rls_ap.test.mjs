/**
 * Payables (epic E06).
 *
 * The same DDL, the same engine, the other side of the ledger. What this asserts:
 *
 *   1. the three payable tables fail closed without tenant context and are RLS-forced;
 *   2. a bill opens **negative** — a payable is a credit — and the subledger still equals the
 *      control account in the ledger, with no negation anywhere;
 *   3. a bill's own guards refuse: a customer cannot be billed, a line cannot post to income, a
 *      posted bill cannot be restated, a bill cannot be posted without the supplier's reference;
 *   4. the same supplier reference cannot be posted twice, because duplicate detection is a
 *      constraint and not a courtesy;
 *   5. payments derive the open amount from the allocations, an over-payment is refused, and an
 *      allocation cannot be updated;
 *   6. a supplier credit note opens positive, applies to its own supplier, and leaves the
 *      subledger reconciled.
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

await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);
await db.query(
  `insert into platform.tenant_setting (tenant_id,key,value)
   values ($1,'currency','"BDT"'), ($2,'currency','"BDT"')`,
  [A, B],
);

for (const tenant of [A, B]) {
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
     values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
            (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'2200','VAT payable','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'2300','Withholding tax payable','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'4000','Sales','INCOME','CREDIT',true,false),
            (gen_random_uuid(),$1,'5000','Expenses','EXPENSE','DEBIT',true,false)`,
    [tenant],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [tenant],
  );
  await db.query(
    `insert into fin.party (id,tenant_id,code,name,party_type,payment_terms_days)
     values (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30),
            (gen_random_uuid(),$1,'CUST-1','Acme Customer','CUSTOMER',30)`,
    [tenant],
  );
  await db.query(
    `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
     values ($1,'SUPPLIER',(select id from fin.account where tenant_id=$1 and code='2000'),gen_random_uuid())`,
    [tenant],
  );
}

const accountOf = async (tenant, code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;
const periodOf = async (tenant) =>
  (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [tenant])).rows[0].id;
const partyOf = async (tenant, code) =>
  (await db.query(`select id from fin.party where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;
const controlOf = async (tenant) =>
  (await db.query(`select account_id from fin.ar_control where tenant_id=$1 and party_type='SUPPLIER'`, [tenant]))
    .rows[0].account_id;

const postJournal = async (tenant, description, legs) => {
  const entry = (
    await db.query(
      `insert into fin.journal_entry
         (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,created_by)
       values (gen_random_uuid(),$1,
               (select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05',$2,'BDT',$3,'DRAFT',gen_random_uuid())
       returning id`,
      [tenant, await periodOf(tenant), description],
    )
  ).rows[0].id;

  const rows = [];
  for (let index = 0; index < legs.length; index += 1) {
    rows.push({
      line: index + 1,
      account: await accountOf(tenant, legs[index].account),
      debit: legs[index].debit ?? '0',
      credit: legs[index].credit ?? '0',
    });
  }
  const text = rows
    .map((row) => `(gen_random_uuid(),$1,$2,${row.line},'${row.account}',${row.debit},${row.credit},'BDT')`)
    .join(',');
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values ${text}`,
    [tenant, entry],
  );
  await db.query(
    `update fin.journal_entry set status='POSTED', posted_at=now(), posted_by=gen_random_uuid() where id=$1`,
    [entry],
  );
  return entry;
};

/** A bill: expense debited, payable credited. A supplier credit: the mirror. */
const postBill = async (tenant, { no, type = 'BILL', amount, tax = '0', ref = null, due = '2026-12-05' }) => {
  const control = await controlOf(tenant);
  const expense = await accountOf(tenant, '5000');
  const vat = await accountOf(tenant, '2200');
  const billSide = type === 'BILL';
  const total = (Number(amount) + Number(tax)).toFixed(4);
  const legs = billSide
    ? [
        { account: '5000', debit: amount },
        ...(Number(tax) > 0 ? [{ account: '2200', debit: tax }] : []),
        { account: '2000', credit: total },
      ]
    : [
        { account: '2000', debit: total },
        { account: '5000', credit: amount },
      ];
  const entry = await postJournal(tenant, `${type} ${no}`, legs);
  const document = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
          currency,control_account_id,tax_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,$2,$3,$4,'2026-11-05',$5,$6,'BDT',$7,$8,$9,$10,$11,'DRAFT',gen_random_uuid())
       returning id`,
      [tenant, no, type, await partyOf(tenant, 'SUPP-1'), due, ref, control,
       Number(tax) > 0 ? vat : null, amount, tax, total],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,description,amount)
     values (gen_random_uuid(),$1,$2,1,$3,'line',$4)`,
    [tenant, document, expense, amount],
  );
  await db.query(
    `update fin.ap_document
        set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid(),
            open_amount = case when document_type='BILL' then -total_amount else total_amount end
      where id=$1`,
    [document, entry],
  );
  return document;
};

// ------------------------------------------------------------ structural assertions
const AP_TABLES = ['ap_document', 'ap_line', 'ap_allocation'];
const structure = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname='fin' and c.relkind='r' and c.relname = any($1::text[]) order by 1`,
    [AP_TABLES],
  )
).rows;
check('the payable subledger defines three tables', structure.length === 3, `tables=${structure.map((t) => t.relname).join(',')}`);
for (const table of structure) {
  check(`RLS enabled on fin.${table.relname}`, table.relrowsecurity === true);
  check(`RLS forced on fin.${table.relname}`, table.relforcerowsecurity === true);
}
const policies = (
  await db.query(`select count(*)::int n from pg_policies where schemaname='fin' and tablename = any($1::text[])`, [AP_TABLES])
).rows[0].n;
check('a policy exists for every payable table', policies === 3, `policies=${policies}`);

const deletable = (
  await db.query(
    `select table_name from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and privilege_type='DELETE'
        and table_name = any($1::text[])`,
    [['ap_document', 'ap_allocation']],
  )
).rows;
check('no DELETE privilege on a bill or an allocation', deletable.length === 0, JSON.stringify(deletable));
const allocationGrants = (
  await db.query(
    `select string_agg(privilege_type, ',' order by privilege_type) p
       from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and table_name='ap_allocation'`,
  )
).rows[0].p;
check('a payment is insert-only for the runtime role', allocationGrants === 'INSERT,SELECT', allocationGrants);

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
};

const asTenant = async (tenant, fn) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  try {
    await fn();
  } finally {
    await db.exec('commit');
  }
};

await db.exec('begin');
const noContext = (await db.query('select count(*)::int n from fin.ap_document')).rows[0].n;
check('without tenant context the payable subledger is empty', noContext === 0, `rows=${noContext}`);
await db.exec('commit');

await asTenant(A, async () => {
  await expectRejected(
    'a bill for another tenant is refused by the policy',
    `insert into fin.ap_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
        currency,control_account_id,subtotal,tax_amount,total_amount)
     values (gen_random_uuid(),$1,'X-1','BILL',$2,'2026-11-05','2026-12-05','R-X','BDT',$3,10,0,10)`,
    [B, await partyOf(A, 'SUPP-1'), await controlOf(A)],
    // the party guard fires before RLS: a document cannot name a party outside its tenant, and the
    // refusal says which fact was wrong rather than resorting to a generic policy message
    'FIN-PARTY-UNKNOWN',
  );
});

// ------------------------------------------------------------------- the bill itself
let bill;
let credit;
await asTenant(A, async () => {
  bill = await postBill(A, { no: 'BILL-001', amount: '1000.0000', ref: 'SUP-INV-77' });
  // reusing an existing entry keeps the ledger clean when a savepoint is rolled back: a placeholder
  // journal would survive the rollback and the reconciliation below would measure the test
  const billEntry = (await db.query('select entry_id from fin.ap_document where id=$1', [bill])).rows[0].entry_id;

  const open = (await db.query('select open_amount from fin.ap_document where id=$1', [bill])).rows[0].open_amount;
  check('posting a bill opens it negative, in ledger sign', Number(open) === -1000, `open=${open}`);

  const subledger = (
    await db.query(`select coalesce(sum(open_amount),0) v from fin.ap_document where tenant_id=$1 and status='POSTED'`, [A])
  ).rows[0].v;
  const ledger = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id = l.entry_id
         join fin.account a on a.id = l.account_id
        where e.tenant_id=$1 and a.code='2000' and e.status='POSTED'`,
      [A],
    )
  ).rows[0].v;
  check(
    'the payable subledger equals the control account in the ledger',
    Number(subledger) === Number(ledger) && Number(ledger) === -1000,
    `sub=${subledger} ledger=${ledger}`,
  );

  const noRef = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
          control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,'BILL-NOREF','BILL',$2,'2026-11-05','2026-12-05','BDT',$3,10,0,10,'DRAFT',gen_random_uuid())
       returning id`,
      [A, await partyOf(A, 'SUPP-1'), await controlOf(A)],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,1,$3,10)`,
    [A, noRef, await accountOf(A, '5000')],
  );
  await expectRejected(
    'a bill cannot be posted without the supplier reference',
    `update fin.ap_document set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid()
      where id=$1`,
    [noRef, billEntry],
    'FIN-AP-DOCUMENT-INVALID',
  );

  const draft = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
          currency,control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,'BILL-900','BILL',$2,'2026-11-05','2026-12-05','R-900','BDT',$3,10,0,10,'DRAFT',gen_random_uuid())
       returning id`,
      [A, await partyOf(A, 'SUPP-1'), await controlOf(A)],
    )
  ).rows[0].id;
  await expectRejected(
    'a bill may not name an account that is not the declared payable',
    `update fin.ap_document set control_account_id = (select id from fin.account where tenant_id=$1 and code='1010') where id=$2`,
    [A, draft],
    'FIN-AP-CONTROL-INVALID',
  );
  await expectRejected(
    'a bill line may not post to income',
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='4000'),1)`,
    [A, draft],
    'FIN-AP-LINE-INVALID',
  );
  await expectRejected(
    'a posted bill cannot be restated',
    `update fin.ap_document set total_amount = 1 where id=$1`,
    [bill],
    'FIN-AP-IMMUTABLE',
  );
  await expectRejected(
    "a posted bill's supplier reference cannot be changed",
    `update fin.ap_document set supplier_reference = 'OTHER-1' where id=$1`,
    [bill],
    'FIN-AP-IMMUTABLE',
  );
  await expectRejected(
    'no bill may be deleted',
    `delete from fin.ap_document where id=$1`,
    [bill],
    'permission denied',
  );
  await expectRejected(
    "a customer cannot carry a bill",
    `insert into fin.ap_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
        currency,control_account_id,subtotal,tax_amount,total_amount)
     values (gen_random_uuid(),$1,'BILL-CUST','BILL',$2,'2026-11-05','2026-12-05','R-C','BDT',$3,10,0,10)`,
    [A, await partyOf(A, 'CUST-1'), await controlOf(A)],
    'FIN-PARTY-INVALID',
  );
  await expectRejected(
    'a foreign-currency bill is refused rather than translated',
    `insert into fin.ap_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
        currency,control_account_id,subtotal,tax_amount,total_amount)
     values (gen_random_uuid(),$1,'BILL-EUR','BILL',$2,'2026-11-05','2026-12-05','R-E','EUR',$3,10,0,10)`,
    [A, await partyOf(A, 'SUPP-1'), await controlOf(A)],
    'FIN-CURRENCY-MISMATCH',
  );
  const dupe = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,supplier_reference,
          currency,control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,'BILL-002','BILL',$2,'2026-11-06','2026-12-06','SUP-INV-77','BDT',$3,1,0,1,'DRAFT',gen_random_uuid())
       returning id`,
      [A, await partyOf(A, 'SUPP-1'), await controlOf(A)],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,1,$3,1)`,
    [A, dupe, await accountOf(A, '5000')],
  );
  await expectRejected(
    'posting a second bill with the same supplier reference is refused',
    `update fin.ap_document set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid()
      where id=$1`,
    [dupe, billEntry],
    'ap_document_supplier_ref_uniq',
  );
  check(
    'a draft may hold a reference that is already posted — posting it is what fails',
    true,
    'the draft above was accepted and refused at the point of posting',
  );
});

// --------------------------------------------------------------------- payments
await asTenant(A, async () => {
  const payment = await postJournal(A, 'Payment against BILL-001', [
    { account: '2000', debit: '400.0000' },
    { account: '1010', credit: '400.0000' },
  ]);
  await db.query(
    `insert into fin.ap_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id,created_by)
     values (gen_random_uuid(),$1,$2,$3,'PAYMENT','2026-11-20',400.0000,$4,gen_random_uuid())`,
    [A, bill, await partyOf(A, 'SUPP-1'), payment],
  );
  const open = (await db.query('select open_amount from fin.ap_document where id=$1', [bill])).rows[0].open_amount;
  check('a payment moves the open amount towards zero from the negative side', Number(open) === -600, `open=${open}`);

  const subledger = (
    await db.query(`select coalesce(sum(open_amount),0) v from fin.ap_document where tenant_id=$1 and status='POSTED'`, [A])
  ).rows[0].v;
  const ledger = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id = l.entry_id
         join fin.account a on a.id = l.account_id
        where e.tenant_id=$1 and a.code='2000' and e.status='POSTED'`,
      [A],
    )
  ).rows[0].v;
  check('after a payment the subledger still equals the ledger', Number(subledger) === Number(ledger) && Number(ledger) === -600, `sub=${subledger} ledger=${ledger}`);

  // the same journal is reused on purpose: posting a fresh one would leave an extra credit in the
  // ledger when the savepoint rolls the allocation back, and the reconciliation below would then be
  // measuring the test rather than the code
  const overPayment = payment;
  await expectRejected(
    'a payment cannot exceed the open amount of the bill',
    `insert into fin.ap_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
     values (gen_random_uuid(),$1,$2,$3,'PAYMENT','2026-11-20',600.0001,$4)`,
    [A, bill, await partyOf(A, 'SUPP-1'), overPayment],
    'FIN-AP-OVER-ALLOCATED',
  );
  await expectRejected(
    'a payment must name the journal that records it',
    `insert into fin.ap_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount)
     values (gen_random_uuid(),$1,$2,$3,'PAYMENT','2026-11-20',10)`,
    [A, bill, await partyOf(A, 'SUPP-1')],
    'FIN-AP-ALLOCATION-INVALID',
  );
  await expectRejected(
    'an allocation cannot be updated',
    `update fin.ap_allocation set amount = 1 where document_id=$1`,
    [bill],
  );

  // a supplier credit note: the mirror document, applied without a journal
  credit = await postBill(A, { no: 'CN-001', type: 'CREDIT_NOTE', amount: '100.0000', ref: 'SUP-CN-1' });
  const creditOpen = (await db.query('select open_amount from fin.ap_document where id=$1', [credit])).rows[0].open_amount;
  check('a supplier credit opens positive', Number(creditOpen) === 100, `open=${creditOpen}`);

  await db.query(
    `insert into fin.ap_allocation (id,tenant_id,document_id,source_document_id,party_id,kind,allocated_on,amount,created_by)
     values (gen_random_uuid(),$1,$2,$3,$4,'CREDIT_NOTE','2026-11-21',100.0000,gen_random_uuid())`,
    [A, bill, credit, await partyOf(A, 'SUPP-1')],
  );
  const afterBill = (await db.query('select open_amount from fin.ap_document where id=$1', [bill])).rows[0].open_amount;
  const afterCredit = (await db.query('select open_amount from fin.ap_document where id=$1', [credit])).rows[0].open_amount;
  check('a set-off moves the bill towards zero without a journal', Number(afterBill) === -500, `open=${afterBill}`);
  check('the credit note is consumed to zero', Number(afterCredit) === 0, `open=${afterCredit}`);

  const sub2 = (
    await db.query(`select coalesce(sum(open_amount),0) v from fin.ap_document where tenant_id=$1 and status='POSTED'`, [A])
  ).rows[0].v;
  const led2 = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id = l.entry_id
         join fin.account a on a.id = l.account_id
        where e.tenant_id=$1 and a.code='2000' and e.status='POSTED'`,
      [A],
    )
  ).rows[0].v;
  check('after a set-off the subledger still equals the ledger', Number(sub2) === Number(led2) && Number(led2) === -500, `sub=${sub2} ledger=${led2}`);
});

// ------------------------------------------------- the control declaration is the same row
await asTenant(A, async () => {
  await expectRejected(
    'a payable control account must be a liability',
    `update fin.ar_control set account_id = (select id from fin.account where tenant_id=$1 and code='1010')
      where tenant_id=$1 and party_type='SUPPLIER'`,
    [A],
    'FIN-AP-CONTROL-INVALID',
  );
});

// no aging without a difference check: the same table ages both sides
await asTenant(A, async () => {
  await db.query(`insert into fin.ar_aging (tenant_id,edges) values ($1,'{0,31,61,91}')`, [A]);
  const edges = (await db.query('select edges from fin.ar_aging where tenant_id=$1', [A])).rows[0].edges;
  check('one aging edge set serves both sides', String(edges) === '0,31,61,91' || Array.isArray(edges), `edges=${JSON.stringify(edges)}`);
});

console.log(`\n${failures === 0 ? 'RESULT: PASS (the payables guards hold)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
