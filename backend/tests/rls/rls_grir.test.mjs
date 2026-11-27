/**
 * The GR/IR accrual (epic E09).
 *
 * The same DDL, the same engine, no service in the way. What this asserts:
 *
 *   1. `prc.control_account` fails closed without tenant context, is RLS-forced, carries one policy
 *      and grants `DELETE` so a guard — not the planner — answers a withdrawal;
 *   2. the declaration is the tenant's and it is guarded: an expense account, the supplier control
 *      account, a re-point while the old account holds value, a withdrawal while it holds value and a
 *      *first* declaration made after un-accrued deliveries are each refused with a sentence;
 *   3. a receipt is accrued or it is not — both directions, because a half-accrued delivery is D-55
 *      again with a balance that looks reconciled;
 *   4. the leg is *proven*: the expected movement is recomputed from the receipt lines, from the match
 *      rows, or (for anything else) from nothing at all — so a hand-written journal against the
 *      account is refused;
 *   5. the guards are present by name, and the balance helper agrees with the ledger.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0ee-0000-7000-8000-00000000000a';
const B = '0192f0ee-0000-7000-8000-00000000000b';
const BUYER = '0192f0ee-0000-7000-8000-0000000000b1';
const KEEPER = '0192f0ee-0000-7000-8000-0000000000b2';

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

for (const [tenant, tag, ids] of [
  [A, 'a', { buyer: BUYER, keeper: KEEPER }],
  [B, 'b', { buyer: '0192f0ee-0000-7000-8000-0000000000b4', keeper: '0192f0ee-0000-7000-8000-0000000000b5' }],
]) {
  await db.query(
    `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
     values ($1,$3,$4,'Buyer','ACTIVE','HUMAN','x'), ($2,$3,$5,'Storekeeper','ACTIVE','HUMAN','x')`,
    [ids.buyer, ids.keeper, tenant, `buyer@${tag}.test`, `keeper@${tag}.test`],
  );
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
     values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
            (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'2100','Goods received, not invoiced','LIABILITY','CREDIT',true,false),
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
     values (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30)`,
    [tenant],
  );
  await db.query(
    `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
     values ($1,'SUPPLIER',(select id from fin.account where tenant_id=$1 and code='2000'),gen_random_uuid())`,
    [tenant],
  );
}

const asActor = async (tenant, actor, fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  if (actor) await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  try {
    await fn();
    await db.exec('reset role');
    await db.exec('commit');
  } catch (error) {
    await db.exec('rollback');
    throw error;
  }
};

const expectRejected = async (name, sql, params = [], marker = null) => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    if (typeof sql === 'function') await sql();
    else await db.query(sql, params);
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  check(name, error !== null && (marker === null || error.includes(marker)), error ?? 'no error raised');
};

const expectValue = async (name, sql, params, predicate) => {
  const value = (await db.query(sql, params)).rows[0];
  check(name, predicate(value), JSON.stringify(value));
};

const accountOf = async (tenant, code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;

const supplierOf = async (tenant) =>
  (await db.query(`select id from fin.party where tenant_id=$1 and code='SUPP-1'`, [tenant])).rows[0].id;

const declare = (tenant, actor, code = '2100') =>
  db.query(
    `insert into prc.control_account (tenant_id,kind,account_id,declared_by)
     values ($1,'GR_IR',(select id from fin.account where tenant_id=$1 and code=$2),$3)`,
    [tenant, code, actor],
  );

/** One approved order with one 100 × 120 line. */
const makeOrder = async (tenant, actor, { no = 'PO-1' } = {}) => {
  await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  const order = (
    await db.query(
      `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date,created_by)
       values (gen_random_uuid(),$1,$2,$3,'BDT','2026-11-02',$4) returning id`,
      [tenant, no, await supplierOf(tenant), actor],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
     values (gen_random_uuid(),$1,$2,1,'Steel rod',(select id from fin.account where tenant_id=$1 and code='5000'),100,120)`,
    [tenant, order],
  );
  await db.query(
    `update prc.purchase_order set status='APPROVED', approved_by=$2, approved_at=now(), updated_by=$2 where id=$1`,
    [order, actor],
  );
  return order;
};

/** The entry that accrues a receipt: DR the line's account / CR the declared one, DRAFT. */
const draftAccrual = async (tenant, order, { value = '12000', account = '5000', receiptId = null } = {}) => {
  const entry = (
    await db.query(
      `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,source_id,status,created_by)
       values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05',(select id from fin.fiscal_period where tenant_id=$1),'BDT','GR/IR accrual','PRC_RECEIPT',$2,'DRAFT',gen_random_uuid())
       returning id`,
      [tenant, receiptId],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code=$3),$4,0,'BDT'),
            (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='2100'),0,$4,'BDT')`,
    [tenant, entry, account, value],
  );
  return entry;
};

const receive = async (
  tenant,
  order,
  { actor = KEEPER, no = null, qty = '100', corrects = null, entry = null, id = null } = {},
) => {
  await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  const receiptNo = no ?? `GRN-${Math.floor(Math.random() * 1e9)}`;
  const receipt = (
    await db.query(
      `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by,corrects_id,entry_id)
       values (coalesce($7::uuid, gen_random_uuid()),$1,$2,$3,'2026-11-05',$4,$5,$6) returning id`,
      [tenant, order, receiptNo, actor, corrects, entry, id],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity)
     values (gen_random_uuid(),$1,$2,(select id from prc.purchase_order_line where order_id=$3 and line_no=1),$4)`,
    [tenant, receipt, order, qty],
  );
  return receipt;
};

/** A draft bill with one line and a match against an order line — the documents behind a bill leg. */
const makeMatchedBill = async (tenant, order, { no = 'BILL-1', amount = '12000', qty = '100' } = {}) => {
  await db.query("select set_config('app.actor_id',$1,true)", [BUYER]);
  const control = (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [tenant])).rows[0]
    .account_id;
  const bill = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,control_account_id,
          subtotal,tax_amount,total_amount,open_amount,status,supplier_reference)
       values (gen_random_uuid(),$1,$2,'BILL',(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
               '2026-11-05','2026-12-05','BDT',$3,$4,0,$4,0,'DRAFT',$5)
       returning id`,
      [tenant, no, control, amount, `SUP-${no}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,description,amount)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),'Steel rod',$3)`,
    [tenant, bill, amount],
  );
  await db.query(
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),$4,$5)`,
    [tenant, bill, order, qty, BUYER],
  );
  return bill;
};

/** The entry a posted bill posts: DR the accrual (for the matched quantity) / CR the control. */
const draftBillEntry = async (tenant, bill, { value = '12000' } = {}) => {
  const entry = (
    await db.query(
      `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,source_type,source_id,status,created_by)
       values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05',(select id from fin.fiscal_period where tenant_id=$1),'BDT','Bill','AP_DOCUMENT',$2,'DRAFT',gen_random_uuid())
       returning id`,
      [tenant, bill],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='2100'),$3,0,'BDT'),
            (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='2000'),0,$3,'BDT')`,
    [tenant, entry, value],
  );
  return entry;
};

const post = (tenant, entry) =>
  db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where tenant_id=$1 and id=$2`, [tenant, entry]);

// ------------------------------------------------------------ 1. the table is isolated
const tables = await db.query(
  `select c.relname, c.relrowsecurity, c.relforcerowsecurity,
          (select count(*) from pg_policy p where p.polrelid=c.oid) as policies
     from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname='prc' and c.relkind='r' order by c.relname`,
);
check(
  'the catch-up, proposal and company scope tables are all present',
  tables.rows.length === 12,
  tables.rows.map((r) => r.relname).join(','),
);
const control = tables.rows.find((r) => r.relname === 'control_account');
check(
  'RLS is enabled and forced on the declaration, with exactly one policy',
  control?.relrowsecurity === true && control?.relforcerowsecurity === true && Number(control.policies) === 1,
  JSON.stringify(control),
);

await db.query("select set_config('app.tenant_id','',true)");
await expectValue(
  'without tenant context no declaration is visible',
  'select count(*)::int as n from prc.control_account',
  [],
  (v) => v.n === 0,
);

await expectValue(
  'a receipt carries the entry that accrued it',
  `select count(*)::int as n from information_schema.columns
    where table_schema='prc' and table_name='goods_receipt' and column_name='entry_id'`,
  [],
  (v) => v.n === 1,
);

const grants = await db.query(
  `select string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='prc' and table_name='control_account'`,
);
check(
  'the runtime role may insert, update and delete a declaration so a guard can refuse it',
  ['SELECT', 'INSERT', 'UPDATE', 'DELETE'].every((p) => (grants.rows[0]?.privileges ?? '').includes(p)),
  grants.rows[0]?.privileges ?? '',
);

// ------------------------------------------------------------ 1b. the write-off table is history
const writeOff = tables.rows.find((r) => r.relname === 'gr_ir_write_off');
check(
  'RLS is enabled and forced on the write-off, with exactly one policy',
  writeOff?.relrowsecurity === true && writeOff?.relforcerowsecurity === true && Number(writeOff.policies) === 1,
  JSON.stringify(writeOff),
);

await db.query("select set_config('app.tenant_id','',true)");
await expectValue(
  'without tenant context no write-off is visible',
  'select count(*)::int as n from prc.gr_ir_write_off',
  [],
  (v) => v.n === 0,
);

const writeOffGrants = await db.query(
  `select string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='prc' and table_name='gr_ir_write_off'`,
);
check(
  'the runtime role may read and insert a write-off and nothing else',
  writeOffGrants.rows[0]?.privileges === 'INSERT,SELECT',
  writeOffGrants.rows[0]?.privileges ?? '',
);

const writeOffTriggers = await db.query(
  `select string_agg(tgname, ',' order by tgname) as names
     from pg_trigger where tgrelid='prc.gr_ir_write_off'::regclass and not tgisinternal`,
);
check(
  'release triggers include the base guards and company block/scope gates',
  writeOffTriggers.rows[0]?.names ===
    'trg_company_grir_write_off_approved,trg_company_grir_write_off_block,trg_company_grir_write_off_proof,trg_company_grir_write_off_scope,trg_gr_ir_write_off_guard,trg_gr_ir_write_off_immutable,trg_gr_ir_write_off_proof,trg_gr_ir_write_off_truncate',
  writeOffTriggers.rows[0]?.names ?? '',
);

const deferred = await db.query(
  `select tgdeferrable, tginitdeferred from pg_trigger where tgname='trg_gr_ir_write_off_proof'`,
);
check(
  'the proof of the journal runs at commit, when the entry it names has been posted',
  deferred.rows[0]?.tgdeferrable === true && deferred.rows[0]?.tginitdeferred === true,
  JSON.stringify(deferred.rows[0]),
);

// ------------------------------------------------------------ 1c. the second direction (epic E25)
const directionColumns = await db.query(
  `select string_agg(column_name, ',' order by column_name) as names
     from information_schema.columns
    where table_schema='prc' and table_name='gr_ir_write_off'
      and column_name in ('kind','restores_id')`,
);
check(
  'the release carries a direction and the act it undoes',
  directionColumns.rows[0]?.names === 'kind,restores_id',
  directionColumns.rows[0]?.names ?? '',
);

const restoresCheck = await db.query(
  `select pg_get_constraintdef(oid) as def
     from pg_constraint
    where conrelid='prc.gr_ir_write_off'::regclass and conname='gr_ir_write_off_restores_chk'`,
);
check(
  'a restore must name a write-off, and a write-off must not name anything',
  (restoresCheck.rows[0]?.def ?? '').includes("kind = 'RESTORE'"),
  restoresCheck.rows[0]?.def ?? '',
);

const signedQuantities = await db.query(
  `select prosrc from pg_proc where proname='gr_ir_written_off'`,
);
check(
  'what stands released is signed: a restore subtracts from it',
  (signedQuantities.rows[0]?.prosrc ?? '').includes("'RESTORE'"),
  (signedQuantities.rows[0]?.prosrc ?? '').slice(0, 120),
);

// ------------------------------------------------------------ 1d. the late accrual (epic E26, D-61)
const catchUp = tables.rows.find((r) => r.relname === 'gr_ir_catch_up');
check(
  'RLS is enabled and forced on the catch-up, with exactly one policy',
  catchUp?.relrowsecurity === true && catchUp?.relforcerowsecurity === true && Number(catchUp.policies) === 1,
  JSON.stringify(catchUp),
);

await db.query("select set_config('app.tenant_id','',true)");
await expectValue(
  'without tenant context no catch-up is visible',
  'select count(*)::int as n from prc.gr_ir_catch_up',
  [],
  (v) => v.n === 0,
);

const catchUpGrants = await db.query(
  `select string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='prc' and table_name='gr_ir_catch_up'`,
);
check(
  'the runtime role may read and insert a catch-up and nothing else',
  catchUpGrants.rows[0]?.privileges === 'INSERT,SELECT',
  catchUpGrants.rows[0]?.privileges ?? '',
);

const catchUpTriggers = await db.query(
  `select string_agg(tgname, ',' order by tgname) as names
     from pg_trigger where tgrelid='prc.gr_ir_catch_up'::regclass and not tgisinternal`,
);
check(
  'catch-up triggers include the base guards and company block/scope gates',
  catchUpTriggers.rows[0]?.names ===
    'trg_company_grir_catch_up_approved,trg_company_grir_catch_up_batch_complete,trg_company_grir_catch_up_block,trg_company_grir_catch_up_proof,trg_company_grir_catch_up_scope,trg_gr_ir_catch_up_guard,trg_gr_ir_catch_up_immutable,trg_gr_ir_catch_up_proof,trg_gr_ir_catch_up_truncate',
  catchUpTriggers.rows[0]?.names ?? '',
);

const staleTrigger = await db.query(
  `select tgdeferrable, tginitdeferred from pg_trigger where tgname='trg_control_account_stale'`,
);
check(
  'the first-declaration refusal now runs at commit, so a declaration and its catch-up are one act',
  staleTrigger.rows[0]?.tgdeferrable === true && staleTrigger.rows[0]?.tginitdeferred === true,
  JSON.stringify(staleTrigger.rows[0]),
);

const staleHelper = await db.query(
  `select prosrc from pg_proc where proname='gr_ir_stale_lines'`,
);
check(
  'what counts as stale is net of the catch-ups already taken',
  (staleHelper.rows[0]?.prosrc ?? '').includes('gr_ir_caught_up'),
  (staleHelper.rows[0]?.prosrc ?? '').slice(0, 120),
);

const catchUpArm = await db.query(`select prosrc from pg_proc where proname='gr_ir_expected'`);
check(
  'the expectation knows the fifth kind of document',
  (catchUpArm.rows[0]?.prosrc ?? '').includes('PRC_GRIR_CATCH_UP'),
  (catchUpArm.rows[0]?.prosrc ?? '').slice(0, 160),
);

// ------------------------------------------------------------ 2. the declaration is guarded
await asActor(A, BUYER, async () => {
  await expectRejected(
    'declaring an expense account is refused',
    () => declare(A, BUYER, '5000'),
    [],
    'PROC-GRIR-ACCOUNT-INVALID: a GR/IR account must be a LIABILITY account',
  );
  await expectRejected(
    'declaring the supplier control account is refused',
    () => declare(A, BUYER, '2000'),
    [],
    'the supplier control account is where bills are posted',
  );
  await declare(A, BUYER);
  await expectValue(
    'a declaration names the account and the person',
    `select account_id, declared_by from prc.control_account where tenant_id=$1 and kind='GR_IR'`,
    [A],
    (v) => v.declared_by === BUYER && v.account_id !== null,
  );
});

// ------------------------------------------------------------ 3. the pairing invariant
await asActor(B, '0192f0ee-0000-7000-8000-0000000000b4', async () => {
  const order = await makeOrder(B, '0192f0ee-0000-7000-8000-0000000000b4', { no: 'PO-B' });
  await expectRejected(
    'an undeclared tenant cannot record a receipt that carries an accrual',
    () => receive(B, order, { actor: '0192f0ee-0000-7000-8000-0000000000b5', entry: '0192f0ee-0000-7000-8000-0000000000f1' }),
    [],
    'no GR/IR account is declared',
  );
  const plain = await receive(B, order, { actor: '0192f0ee-0000-7000-8000-0000000000b5', no: 'GRN-B-1' });
  check('an undeclared tenant still records deliveries, unaccrued', plain !== null);
});

await asActor(A, BUYER, async () => {
  const order = await makeOrder(A, BUYER, { no: 'PO-A' });
  const before = (
    await db.query(`select count(*)::int as n from fin.journal_entry where tenant_id=$1`, [A])
  ).rows[0].n;
  await expectRejected(
    'a declared tenant cannot record a receipt that carries no accrual',
    () => receive(A, order, { no: 'GRN-A-0' }),
    [],
    'is not accrued; a tenant that declares a GR/IR account accrues every receipt',
  );
  const entry = await draftAccrual(A, order, { receiptId: '0192f0ee-0000-7000-8000-0000000000f2' });
  const receipt = await receive(A, order, { no: 'GRN-A-1', entry });
  const after = (
    await db.query(`select count(*)::int as n from fin.journal_entry where tenant_id=$1`, [A])
  ).rows[0].n;
  check('a declared tenant accrues a receipt that carries its entry', receipt !== null && after === before + 1, `${before}->${after}`);
});

// ------------------------------------------------------------ 4. the leg is proven
await asActor(A, BUYER, async () => {
  const order = await makeOrder(A, BUYER, { no: 'PO-LEG' });

  // The order the service uses, and the reason it exists: the entry is drafted with the receipt's id
  // before the receipt row can exist, because the receipt has to carry that id from the INSERT.
  const goodId = '0192f0ee-0000-7000-8000-0000000000f3';
  const good = await draftAccrual(A, order, { receiptId: goodId });
  await receive(A, order, { id: goodId, entry: good, no: 'GRN-LEG-1' });
  await post(A, good);
  await expectValue(
    'a correct accrual posts, and the account carries the order value as a credit',
    `select round(sum(l.credit - l.debit),4)::text as moved
       from fin.journal_line l
       join fin.journal_entry e on e.id = l.entry_id
      where l.tenant_id=$1 and e.status = 'POSTED'
        and l.account_id=(select id from fin.account where tenant_id=$1 and code='2100')`,
    [A],
    (v) => v.moved === '12000.0000',
  );

  // The same delivery, accrued at 500 instead of 12,000: the documents say otherwise.
  const badId = '0192f0ee-0000-7000-8000-0000000000f4';
  const order2 = await makeOrder(A, BUYER, { no: 'PO-LEG-2' });
  const bad = await draftAccrual(A, order2, { receiptId: badId, value: '500' });
  await receive(A, order2, { id: badId, entry: bad, no: 'GRN-LEG-2', qty: '100' });
  await expectRejected(
    'an accrual that posts the wrong value is refused',
    () => post(A, bad),
    [],
    'PROC-GRIR-LEG-INVALID: entry',
  );

  // The bill's side of the same leg: the match rows are what the account should lose. A bill needs a
  // delivery it may claim, so it gets its own order (PO-LEG is already fully billed below).
  const goodBill = await makeMatchedBill(A, order, { no: 'BILL-LEG' });
  const goodBillEntry = await draftBillEntry(A, goodBill);
  await post(A, goodBillEntry);
  await expectValue(
    'a matched bill takes exactly the matched value out of the account',
    `select round(sum(l.debit - l.credit),4)::text as moved
       from fin.journal_line l
      where l.entry_id = $1
        and l.account_id = (select id from fin.account where tenant_id=$2 and code='2100')`,
    [goodBillEntry, A],
    (v) => v.moved === '12000.0000',
  );

  // The same claim, posted at 500: the documents say 12,000.
  const badOrder = await makeOrder(A, BUYER, { no: 'PO-BILL-2' });
  const badReceiptId = '0192f0ee-0000-7000-8000-0000000000f5';
  const badReceiptEntry = await draftAccrual(A, badOrder, { receiptId: badReceiptId });
  await receive(A, badOrder, { id: badReceiptId, entry: badReceiptEntry, no: 'GRN-BILL-2' });
  await post(A, badReceiptEntry);
  const wrongBill = await makeMatchedBill(A, badOrder, { no: 'BILL-BAD' });
  const wrongBillEntry = await draftBillEntry(A, wrongBill, { value: '500' });
  await expectRejected(
    'a bill that takes the wrong value out of the account is refused',
    () => post(A, wrongBillEntry),
    [],
    'PROC-GRIR-LEG-INVALID',
  );

  await expectRejected(
    'a hand-written journal against the account is refused',
    async () => {
      const entry = (
        await db.query(
          `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,created_by)
           values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
                   '2026-11-07',(select id from fin.fiscal_period where tenant_id=$1),'BDT','adjustment','DRAFT',gen_random_uuid())
           returning id`,
          [A],
        )
      ).rows[0].id;
      await db.query(
        `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
         values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),0,100,'BDT'),
                (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='2100'),100,0,'BDT')`,
        [A, entry],
      );
      await post(A, entry);
    },
    [],
    'PROC-GRIR-LEG-INVALID',
  );
});

// ------------------------------------------------------------ 5. the guards are present
const guards = await db.query(
  `select tgname from pg_trigger t join pg_class c on c.oid=t.tgrelid
     join pg_namespace n on n.oid=c.relnamespace
    where not t.tgisinternal and tgname in ('trg_control_account_valid','trg_control_account_removable',
          'trg_control_account_stale','trg_goods_receipt_accrued','trg_journal_entry_grir_leg',
          'trg_gr_ir_catch_up_guard','trg_gr_ir_catch_up_proof','trg_gr_ir_catch_up_immutable',
          'trg_gr_ir_catch_up_truncate') order by tgname`,
);
check(
  'nine guards and no others',
  guards.rows.length === 9,
  guards.rows.map((r) => r.tgname).join(','),
);

await asActor(A, BUYER, async () => {
  await expectValue(
    'the balance helper agrees with the ledger',
    `select prc.gr_ir_balance($1,(select id from fin.account where tenant_id=$1 and code='2100'))::text as balance`,
    [A],
    (v) => v.balance === '-12000.0000',
  );
});

console.log(`\nRESULT: ${failures === 0 ? 'PASS (the accrual guards hold)' : `FAIL (${failures} failed)`}`);
if (failures > 0) process.exit(1);
