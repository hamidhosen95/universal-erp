/**
 * Parties and receivables (epic E05).
 *
 * Runs the canonical DDL against a real PostgreSQL engine (PGlite, PostgreSQL as WASM) and
 * asserts what an invoice is allowed to be:
 *
 *   1. the six new tables fail closed without tenant context and are RLS-forced; a tenant
 *      cannot see or touch another tenant's parties or documents;
 *   2. nothing that records money may be deleted, and an allocation may not be updated at all;
 *   3. an invoice posts one balanced journal, and the **subledger equals the ledger** afterwards;
 *   4. the control account must be declared, and it must be the declared one;
 *   5. a receipt cannot overshoot, a set-off moves open amounts without a journal, and open
 *      amounts are derived from the allocations rather than typed;
 *   6. a posted document is immutable and an aging-edge set that does not start at zero is
 *      refused.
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
await db.query(
  `insert into platform.tenant_setting (tenant_id,key,value)
   values ($1,'currency','"BDT"'), ($2,'currency','"BDT"')`,
  [A, B],
);

for (const tenant of [A, B]) {
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
     values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
            (gen_random_uuid(),$1,'1200','Trade receivables','ASSET','DEBIT',true,false),
            (gen_random_uuid(),$1,'2200','VAT payable','LIABILITY','CREDIT',true,false),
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
     values (gen_random_uuid(),$1,'CUST-1','Acme Customer','CUSTOMER',30)`,
    [tenant],
  );
}

const accountOf = async (tenant, code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;
const periodOf = async (tenant) =>
  (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [tenant])).rows[0].id;
const partyOf = async (tenant, code) =>
  (await db.query(`select id from fin.party where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;

/** A balanced, posted journal: the only way money enters this database. */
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
    .map(
      (row) =>
        `(gen_random_uuid(),$1,$2,${row.line},'${row.account}',${row.debit},${row.credit},'BDT')`,
    )
    .join(',');
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values ${text}`,
    [tenant, entry],
  );
  await db.query(
    `update fin.journal_entry set status='POSTED', posted_at=now(), posted_by=gen_random_uuid()
      where id=$1`,
    [entry],
  );
  return entry;
};

/** A document: created as a draft, then posted, exactly as the service does it. */
const postDocument = async (tenant, { no, type = 'INVOICE', amount, tax = '0', due = '2026-12-05' }) => {
  const control = (
    await db.query(
      `select account_id from fin.ar_control where tenant_id=$1 and party_type='CUSTOMER'`,
      [tenant],
    )
  ).rows[0].account_id;
  const income = await accountOf(tenant, '4000');
  const vat = await accountOf(tenant, '2200');
  const debitSide = type !== 'CREDIT_NOTE';
  const total = (Number(amount) + Number(tax)).toFixed(4);
  const legs = debitSide
    ? [
        { account: '1200', debit: total },
        { account: '4000', credit: amount },
        ...(Number(tax) > 0 ? [{ account: '2200', credit: tax }] : []),
      ]
    : [
        { account: '1200', credit: total },
        { account: '4000', debit: amount },
      ];
  const entry = await postJournal(tenant, `${type} ${no}`, legs);
  const document = (
    await db.query(
      `insert into fin.ar_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
          control_account_id,tax_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,$2,$3,$4,'2026-11-05',$5,'BDT',$6,$7,$8,$9,$10,'DRAFT',gen_random_uuid())
       returning id`,
      [tenant, no, type, await partyOf(tenant, 'CUST-1'), due, control, Number(tax) > 0 ? vat : null,
       amount, tax, total],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ar_line (id,tenant_id,document_id,line_no,account_id,description,amount)
     values (gen_random_uuid(),$1,$2,1,$3,'line',$4)`,
    [tenant, document, income, amount],
  );
  await db.query(
    `update fin.ar_document
        set status='POSTED', entry_id=$2, posted_at=now(), posted_by=gen_random_uuid(),
            open_amount = case when document_type='CREDIT_NOTE' then -total_amount else total_amount end
      where id=$1`,
    [document, entry],
  );
  return document;
};

// tenant A: declared control account and aging edges
await db.query(
  `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
   values ($1,'CUSTOMER',$2,gen_random_uuid())`,
  [A, await accountOf(A, '1200')],
);
await db.query(`insert into fin.ar_aging (tenant_id,edges) values ($1, '{0,31,61,91}')`, [A]);

// ------------------------------------------------------------ structural assertions
const AR_TABLES = ['party', 'ar_control', 'ar_aging', 'ar_document', 'ar_line', 'ar_allocation'];
const structure = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname='fin' and c.relkind='r' and c.relname = any($1::text[]) order by 1`,
    [AR_TABLES],
  )
).rows;
check('the receivables subledger defines six tables', structure.length === 6, `tables=${structure.map((t) => t.relname).join(',')}`);
for (const table of structure) {
  check(`RLS enabled on fin.${table.relname}`, table.relrowsecurity === true);
  check(`RLS forced on fin.${table.relname}`, table.relforcerowsecurity === true);
}
const policies = (
  await db.query(
    `select count(*)::int n from pg_policies where schemaname='fin' and tablename = any($1::text[])`,
    [AR_TABLES],
  )
).rows[0].n;
check('a policy exists for every receivables table', policies === structure.length, `policies=${policies}`);

const deletable = (
  await db.query(
    `select table_name from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and privilege_type='DELETE'
        and table_name = any($1::text[])`,
    [['party', 'ar_document', 'ar_allocation']],
  )
).rows;
check('no DELETE privilege on a party, a document or an allocation', deletable.length === 0, JSON.stringify(deletable));
const allocationGrants = (
  await db.query(
    `select string_agg(privilege_type, ',' order by privilege_type) p
       from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and table_name='ar_allocation'`,
  )
).rows[0].p;
check('an allocation is insert-only for the runtime role', allocationGrants === 'INSERT,SELECT', allocationGrants);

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
const noContext = (await db.query('select count(*)::int n from fin.party')).rows[0].n;
check('without tenant context the party master is empty', noContext === 0, `rows=${noContext}`);
await db.exec('commit');

// ------------------------------------------------ tenant isolation and the guards
await asTenant(A, async () => {
  const seen = (await db.query('select count(*)::int n from fin.party')).rows[0].n;
  check('a tenant sees its own parties', seen === 1, `rows=${seen}`);

  await expectRejected(
    'a party for another tenant is refused by the policy',
    `insert into fin.party (id,tenant_id,code,name,party_type)
     values (gen_random_uuid(),$1,'X-1','Sneaky','CUSTOMER')`,
    [B],
    'row-level security',
  );
  await expectRejected(
    'a document cannot name another tenant\'s party',
    `insert into fin.ar_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
        control_account_id,subtotal,tax_amount,total_amount)
     values (gen_random_uuid(),$1,'X-1','INVOICE',$2,'2026-11-05','2026-12-05','BDT',$3,10,0,10)`,
    [B, await partyOf(A, 'CUST-1'), (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [A])).rows[0].account_id],
  );
});

// ------------------------------------------------------------- the invoice itself
let invoice;
let credit;
await asTenant(A, async () => {
  invoice = await postDocument(A, { no: 'INV-001', amount: '1000.0000', tax: '150.0000' });

  const open = (await db.query('select open_amount from fin.ar_document where id=$1', [invoice])).rows[0].open_amount;
  check('posting an invoice opens the full amount', Number(open) === 1150, `open=${open}`);

  const subledger = (
    await db.query(
      `select coalesce(sum(open_amount),0) v from fin.ar_document
        where tenant_id=$1 and status='POSTED'`,
      [A],
    )
  ).rows[0].v;
  const ledger = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id = l.entry_id
         join fin.account a on a.id = l.account_id
        where e.tenant_id=$1 and a.code='1200' and e.status='POSTED'`,
      [A],
    )
  ).rows[0].v;
  check('the subledger equals the control account in the ledger', Number(subledger) === Number(ledger) && Number(ledger) === 1150, `sub=${subledger} ledger=${ledger}`);

  // a draft, so the structure guards are reachable at all: a posted document is stopped by
  // immutability before any of them is consulted
  const draft = (
    await db.query(
      `insert into fin.ar_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
          control_account_id,subtotal,tax_amount,total_amount,status,created_by)
       values (gen_random_uuid(),$1,'INV-900','INVOICE',$2,'2026-11-05','2026-12-05','BDT',$3,10,0,10,'DRAFT',gen_random_uuid())
       returning id`,
      [A, await partyOf(A, 'CUST-1'), (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [A])).rows[0].account_id],
    )
  ).rows[0].id;
  await expectRejected(
    'a document may not name an account that is not the declared control account',
    `update fin.ar_document set control_account_id = (select id from fin.account where tenant_id=$1 and code='1010') where id=$2`,
    [A, draft],
    'FIN-AR-CONTROL-INVALID',
  );
  await expectRejected(
    'a posted document cannot be restated',
    `update fin.ar_document set total_amount = 1 where id=$1`,
    [invoice],
    'FIN-AR-IMMUTABLE',
  );
  await expectRejected(
    'a posted document cannot gain a line',
    `insert into fin.ar_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='4000'),1)`,
    [A, invoice],
    'FIN-AR-IMMUTABLE',
  );
  await expectRejected(
    'a line may not post to an expense account',
    `insert into fin.ar_line (id,tenant_id,document_id,line_no,account_id,amount)
     values (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='5000'),1)`,
    [A, draft],
    'FIN-AR-LINE-INVALID',
  );
  await expectRejected(
    'no document may be deleted',
    `delete from fin.ar_document where id=$1`,
    [invoice],
    'permission denied',
  );

  // a receipt: cash in, control account out
  const receiptEntry = await postJournal(A, 'Receipt against INV-001', [
    { account: '1010', debit: '400.0000' },
    { account: '1200', credit: '400.0000' },
  ]);
  await db.query(
    `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id,created_by)
     values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-20',400.0000,$4,gen_random_uuid())`,
    [A, invoice, await partyOf(A, 'CUST-1'), receiptEntry],
  );
  const afterReceipt = (await db.query('select open_amount from fin.ar_document where id=$1', [invoice])).rows[0].open_amount;
  check('the open amount is derived from the allocation', Number(afterReceipt) === 750, `open=${afterReceipt}`);

  await expectRejected(
    'a receipt beyond the open amount is refused',
    `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
     values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-21',5000.0000,$4)`,
    [A, invoice, await partyOf(A, 'CUST-1'), receiptEntry],
    'FIN-AR-OVER-ALLOCATED',
  );
  await expectRejected(
    'a receipt without a journal is refused',
    `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount)
     values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-21',10.0000)`,
    [A, invoice, await partyOf(A, 'CUST-1')],
    'FIN-AR-ALLOCATION-INVALID',
  );
  await expectRejected(
    'an allocation cannot be edited',
    `update fin.ar_allocation set amount = 1 where document_id=$1`,
    [invoice],
    'permission denied',
  );

  // a credit note: negative open, no journal when it is set off
  credit = await postDocument(A, { no: 'CN-001', type: 'CREDIT_NOTE', amount: '100.0000', due: '2026-11-10' });
  const creditOpen = (await db.query('select open_amount from fin.ar_document where id=$1', [credit])).rows[0].open_amount;
  check('a credit note opens negatively', Number(creditOpen) === -100, `open=${creditOpen}`);

  const before = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id=l.entry_id
         join fin.account a on a.id=l.account_id
        where e.tenant_id=$1 and a.code='1200'`,
      [A],
    )
  ).rows[0].v;
  await db.query(
    `insert into fin.ar_allocation (id,tenant_id,document_id,source_document_id,party_id,kind,allocated_on,amount,created_by)
     values (gen_random_uuid(),$1,$2,$3,$4,'CREDIT_NOTE','2026-11-21',100.0000,gen_random_uuid())`,
    [A, invoice, credit, await partyOf(A, 'CUST-1')],
  );
  const after = (
    await db.query(
      `select coalesce(sum(l.base_debit - l.base_credit),0) v
         from fin.journal_line l join fin.journal_entry e on e.id=l.entry_id
         join fin.account a on a.id=l.account_id
        where e.tenant_id=$1 and a.code='1200'`,
      [A],
    )
  ).rows[0].v;
  check('a set-off moves open amounts without touching the ledger', Number(before) === Number(after), `${before} -> ${after}`);

  const invoiceOpen = (await db.query('select open_amount from fin.ar_document where id=$1', [invoice])).rows[0].open_amount;
  const creditAfter = (await db.query('select open_amount from fin.ar_document where id=$1', [credit])).rows[0].open_amount;
  check('the invoice is reduced and the credit is consumed', Number(invoiceOpen) === 650 && Number(creditAfter) === 0, `invoice=${invoiceOpen} credit=${creditAfter}`);

  const sub = (
    await db.query(
      `select coalesce(sum(open_amount),0) v from fin.ar_document where tenant_id=$1 and status='POSTED'`,
      [A],
    )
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
  check('after receipt and set-off the two figures still agree', Number(sub) === Number(led) && Number(led) === 650, `sub=${sub} ledger=${led}`);

  await expectRejected(
    'a credit note is not itself a settlement target',
    `insert into fin.ar_allocation (id,tenant_id,document_id,party_id,kind,allocated_on,amount,entry_id)
     values (gen_random_uuid(),$1,$2,$3,'RECEIPT','2026-11-22',10.0000,$4)`,
    [A, credit, await partyOf(A, 'CUST-1'), receiptEntry],
    'FIN-AR-ALLOCATION-INVALID',
  );
});

// a tenant without a declared control account cannot open a document
await asTenant(B, async () => {
  await expectRejected(
    'without a declared control account an invoice is refused',
    `insert into fin.ar_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
        control_account_id,subtotal,tax_amount,total_amount)
     values (gen_random_uuid(),$1,'INV-001','INVOICE',$2,'2026-11-05','2026-12-05','BDT',$3,10,0,10)`,
    [B, await partyOf(B, 'CUST-1'), await accountOf(B, '1200')],
    'FIN-AR-CONTROL-MISSING',
  );
  const hidden = (await db.query('select count(*)::int n from fin.ar_document')).rows[0].n;
  check("tenant B cannot see tenant A's documents", hidden === 0, `rows=${hidden}`);
});

// aging edges are refused when they do not start at zero
await asTenant(A, async () => {
  await expectRejected(
    'aging edges that do not start at zero are refused',
    `update fin.ar_aging set edges = '{5,31}' where tenant_id=$1`,
    [A],
    'ar_aging_edges_chk',
  );
  await expectRejected(
    'aging edges that do not increase are refused',
    `update fin.ar_aging set edges = '{0,31,31}' where tenant_id=$1`,
    [A],
    'ar_aging_edges_chk',
  );
});

// a foreign currency document is refused, because the tenant's books are in BDT
await asTenant(A, async () => {
  await expectRejected(
    'a foreign-currency document is refused rather than translated',
    `insert into fin.ar_document
       (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,
        control_account_id,subtotal,tax_amount,total_amount)
     values (gen_random_uuid(),$1,'EUR-001','INVOICE',$2,'2026-11-05','2026-12-05','EUR',$3,10,0,10)`,
    [A, await partyOf(A, 'CUST-1'), (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [A])).rows[0].account_id],
    'FIN-CURRENCY-MISMATCH',
  );
});

console.log(`\n${failures === 0 ? 'RESULT: PASS (the receivables guards hold)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
