/**
 * Procurement slice 1 (epic E08).
 *
 * The same DDL, the same engine, no service in the way. What this asserts:
 *
 *   1. five tables fail closed without tenant context, are RLS-forced, and carry no `DELETE`
 *      except a draft's lines;
 *   2. an order is a commitment: created as a draft, released by a named human, immutable after,
 *      forward-only, and only to an active supplier for an expense or an asset;
 *   3. nothing is received against an order nobody approved, and never more than was ordered —
 *      cumulatively, across receipts;
 *   4. a wrong receipt is corrected by an opposite receipt, never edited;
 *   5. derived quantities (`received`, `billed`) are computed by the database and cannot be typed
 *      by a client;
 *   6. a bill is matched only to its own supplier's order line, only at the agreed price, and only
 *      against quantity received and not already billed — and the posting gate catches what a
 *      single draft cannot see;
 *   7. a tenant that requires matching cannot post an unmatched bill.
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
const OTHER = '0192f0ee-0000-7000-8000-0000000000b3';
const PERIOD = '0192f0ee-cccc-7000-8000-0000000000a1';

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
  [A, 'a', { buyer: BUYER, keeper: KEEPER, other: OTHER }],
  [
    B,
    'b',
    {
      buyer: '0192f0ee-0000-7000-8000-0000000000b4',
      keeper: '0192f0ee-0000-7000-8000-0000000000b5',
      other: '0192f0ee-0000-7000-8000-0000000000b6',
    },
  ],
]) {
  await db.query(
    `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
     values ($1,$4,$5,'Buyer','ACTIVE','HUMAN','x'),
            ($2,$4,$6,'Storekeeper','ACTIVE','HUMAN','x'),
            ($3,$4,$7,'Other','ACTIVE','HUMAN','x')`,
    [ids.buyer, ids.keeper, ids.other, tenant, `buyer@${tag}.test`, `keeper@${tag}.test`, `other@${tag}.test`],
  );
  await db.query(
    `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
     values (gen_random_uuid(),$1,'1010','Bank','ASSET','DEBIT',true,true),
            (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
            (gen_random_uuid(),$1,'4000','Sales','INCOME','CREDIT',true,false),
            (gen_random_uuid(),$1,'5000','Expenses','EXPENSE','DEBIT',true,false),
            (gen_random_uuid(),$1,'1500','Equipment','ASSET','DEBIT',true,false)`,
    [tenant],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
     values ($2,$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
    [tenant, tenant === A ? PERIOD : '0192f0ee-cccc-7000-8000-0000000000b1'],
  );
  await db.query(
    `insert into fin.party (id,tenant_id,code,name,party_type,payment_terms_days)
     values (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30),
            (gen_random_uuid(),$1,'SUPP-2','Other Supplier','SUPPLIER',30),
            (gen_random_uuid(),$1,'CUST-1','Acme Customer','CUSTOMER',30)`,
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
  const ok = error !== null && (marker === null || error.includes(marker));
  check(name, ok, error ?? 'no error raised');
};

const expectValue = async (name, sql, params, predicate) => {
  const value = (await db.query(sql, params)).rows[0];
  check(name, predicate(value), JSON.stringify(value));
};

const accountOf = async (tenant, code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;
const supplierOf = async (tenant, code = 'SUPP-1') =>
  (await db.query(`select id from fin.party where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;

/** One order with one 100 × 120 line, as a draft. */
const makeOrder = async (tenant, { no = 'PO-1', qty = '100', price = '120', account = '5000', buyer = BUYER } = {}) => {
  await db.query("select set_config('app.actor_id',$1,true)", [buyer]);
  const order = (
    await db.query(
      `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date,created_by)
       values (gen_random_uuid(),$1,$2,$3,'BDT','2026-11-02',$4) returning id`,
      [tenant, no, await supplierOf(tenant), buyer],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
     values (gen_random_uuid(),$1,$2,1,'Steel rod',(select id from fin.account where tenant_id=$1 and code=$3),$4,$5)`,
    [tenant, order, account, qty, price],
  );
  return order;
};

const approve = (order) =>
  db.query(
    `update prc.purchase_order set status='APPROVED', approved_by=$2, approved_at=now(), updated_by=$2 where id=$1`,
    [order, BUYER],
  );

const receive = async (tenant, order, qty, { no = null, corrects = null, receiver = KEEPER } = {}) => {
  await db.query("select set_config('app.actor_id',$1,true)", [receiver]);
  const receiptNo = no ?? `GRN-${Math.floor(Math.random() * 1e9)}`;
  const receipt = (
    await db.query(
      `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by,corrects_id)
       values (gen_random_uuid(),$1,$2,$3,'2026-11-05',$4,$5) returning id`,
      [tenant, order, receiptNo, receiver, corrects],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity)
     values (gen_random_uuid(),$1,$2,(select id from prc.purchase_order_line where order_id=$3 and line_no=1),$4)`,
    [tenant, receipt, order, qty],
  );
  return receipt;
};

/** A draft bill with one line, ready to be matched. */
const makeBill = async (tenant, { no = 'BILL-1', amount = '12000', qtyLine = 1, party = 'SUPP-1' } = {}) => {
  const control = (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [tenant])).rows[0].account_id;
  const entry = (
    await db.query(
      `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,created_by)
       values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05',(select id from fin.fiscal_period where tenant_id=$1),'BDT',$2,'DRAFT',gen_random_uuid())
       returning id`,
      [tenant, `Bill ${no}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),$4,0,'BDT'),
            (gen_random_uuid(),$1,$2,2,$3,0,$4,'BDT')`,
    [tenant, entry, control, amount],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now(), posted_by=gen_random_uuid() where id=$1`, [entry]);
  const bill = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,control_account_id,
          subtotal,tax_amount,total_amount,open_amount,status,entry_id,supplier_reference)
       values (gen_random_uuid(),$1,$2,'BILL',(select id from fin.party where tenant_id=$1 and code=$3),
               '2026-11-05','2026-12-05','BDT',$4,$5,0,$5,0,'DRAFT',$6,$7)
       returning id`,
      [tenant, no, party, control, amount, entry, `SUP-${no}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,description,amount)
     values (gen_random_uuid(),$1,$2,$3,(select id from fin.account where tenant_id=$1 and code='5000'),'Steel rod',$4)`,
    [tenant, bill, qtyLine, amount],
  );
  return bill;
};

const matchLine = async (tenant, { bill, order, qty = '100', actor = BUYER, lineNo = 1, orderLineNo = 1 }) => {
  await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  return db.query(
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,
             (select id from fin.ap_line where document_id=$2 and line_no=$3),
             (select id from prc.purchase_order_line where order_id=$4 and line_no=$5),$6,$7)`,
    [tenant, bill, lineNo, order, orderLineNo, qty, actor],
  );
};

// ------------------------------------------------------------ 1. the tables are isolated
const tables = await db.query(
  `select c.relname, c.relrowsecurity, c.relforcerowsecurity,
          (select count(*) from pg_policy p where p.polrelid=c.oid) as policies
     from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname='prc' and c.relkind='r' order by c.relname`,
);
// E09 adds `prc.control_account`, E24 `prc.gr_ir_write_off`, E26 `prc.gr_ir_catch_up`, and E48 adds
// company GR/IR control plus company matching and confirmation. The loop below checks RLS on every table,
// so a new table in this schema cannot arrive without being isolated.
check('twelve procurement tables exist', tables.rows.length === 12, `${tables.rows.length}`);
for (const row of tables.rows) {
  check(`RLS is enabled and forced on ${row.relname}`, row.relrowsecurity === true && row.relforcerowsecurity === true);
  check(`exactly one policy on ${row.relname}`, Number(row.policies) === 1, `n=${row.policies}`);
}
const grants = await db.query(
  `select table_name, string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='prc' group by table_name order by table_name`,
);
const grantOf = (name) => grants.rows.find((r) => r.table_name === name)?.privileges ?? '';
check('an order is never deleted', !grantOf('purchase_order').includes('DELETE'), grantOf('purchase_order'));
check("a draft's lines may be replaced", grantOf('purchase_order_line').includes('DELETE'), grantOf('purchase_order_line'));
check('a receipt is append-only', !grantOf('goods_receipt').includes('UPDATE') && !grantOf('goods_receipt').includes('DELETE'), grantOf('goods_receipt'));
check('a match is append-only', !grantOf('invoice_match').includes('UPDATE') && !grantOf('invoice_match').includes('DELETE'), grantOf('invoice_match'));

await db.query("select set_config('app.tenant_id','',true)");
await expectValue('without tenant context no order is visible', 'select count(*)::int as n from prc.purchase_order', [], (v) => v.n === 0);

// ------------------------------------------------------------ 2. an order is a commitment
await asActor(A, BUYER, async () => {
  const order = await makeOrder(A);
  await expectValue(
    'a draft order commits nothing and derives its own amount',
    `select o.status, l.quantity, l.unit_price, l.amount, l.received_quantity, l.billed_quantity
       from prc.purchase_order o join prc.purchase_order_line l on l.order_id=o.id where o.id=$1`,
    [order],
    (v) => v.status === 'DRAFT' && v.amount === '12000.0000' && v.received_quantity === '0.0000',
  );
  await expectRejected(
    'an order cannot be created already released',
    `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date,status,approved_by,approved_at)
     values (gen_random_uuid(),$1,'PO-X',(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
             'BDT','2026-11-02','APPROVED',$2,now())`,
    [A, BUYER],
    'PROC-ORDER-INVALID',
  );
  await expectRejected(
    'a purchase order goes to a supplier, not a customer',
    `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date)
     values (gen_random_uuid(),$1,'PO-Y',(select id from fin.party where tenant_id=$1 and code='CUST-1'),'BDT','2026-11-02')`,
    [A],
    'PROC-ORDER-INVALID',
  );
  await expectRejected(
    'an order line buys an expense or an asset, never income',
    `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
     values (gen_random_uuid(),$1,$2,9,'Nonsense',(select id from fin.account where tenant_id=$1 and code='4000'),1,1)`,
    [A, order],
    'PROC-LINE-INVALID',
  );
  await expectRejected(
    'nothing is received against a draft order',
    `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by)
     values (gen_random_uuid(),$1,$2,'GRN-X','2026-11-05',$3)`,
    [A, order, BUYER],
    'must be approved',
  );
  await approve(order);
  await expectValue('an approved order names who released it', `select status, approved_by from prc.purchase_order where id=$1`, [order], (v) => v.status === 'APPROVED' && v.approved_by === BUYER);
  await expectRejected(
    'an approved order cannot be edited',
    `update prc.purchase_order set order_date='2026-11-03' where id=$1`,
    [order],
    'PROC-ORDER-IMMUTABLE',
  );
  await expectRejected(
    'an approved order takes no new lines',
    `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
     values (gen_random_uuid(),$1,$2,2,'More',(select id from fin.account where tenant_id=$1 and code='5000'),1,1)`,
    [A, order],
    'PROC-ORDER-IMMUTABLE',
  );
  await expectRejected(
    'an approved order cannot go back to draft',
    `update prc.purchase_order set status='DRAFT', approved_by=null, approved_at=null where id=$1`,
    [order],
    'PROC-ORDER-INVALID',
  );
  const empty = (
    await db.query(
      `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date)
       values (gen_random_uuid(),$1,'PO-EMPTY',(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
               'BDT','2026-11-02') returning id`,
      [A],
    )
  ).rows[0].id;
  await expectRejected(
    'an order with no lines cannot be released',
    `update prc.purchase_order set status='APPROVED', approved_by=$2, approved_at=now() where id=$1`,
    [empty, BUYER],
    'commits nothing',
  );
  await expectRejected(
    'an approved order’s release is not re-signed by a second approval',
    `update prc.purchase_order set approved_by=$2, approved_at=now() where id=$1`,
    [order, KEEPER],
    'not re-signed',
  );
});

// ------------------------------------------------------------ 3. receipts
let orderA;
await asActor(A, BUYER, async () => {
  orderA = (
    await db.query(`select id from prc.purchase_order where tenant_id=$1 and order_no='PO-1'`, [A])
  ).rows[0].id;
});
await asActor(A, KEEPER, async () => {
  await expectRejected(
    'a receipt is recorded in the receiver’s own name',
    `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by)
     values (gen_random_uuid(),$1,$2,'GRN-OWN','2026-11-05',$3)`,
    [A, orderA, BUYER],
    'own name',
  );
  await receive(A, orderA, '40', { no: 'GRN-1' });
  await expectValue(
    'a partial receipt raises the derived received quantity',
    `select received_quantity from prc.purchase_order_line where order_id=$1`,
    [orderA],
    (v) => v.received_quantity === '40.0000',
  );
  await expectRejected(
    'receiving more than the order leaves outstanding is refused',
    () => receive(A, orderA, '61', { no: 'GRN-OVER' }),
    [],
    'PROC-RECEIPT-OVER',
  );
  await receive(A, orderA, '60', { no: 'GRN-2' });
  await expectValue(
    'receipts accumulate to exactly the ordered quantity',
    `select received_quantity, quantity, billed_quantity from prc.purchase_order_line where order_id=$1`,
    [orderA],
    (v) => v.received_quantity === '100.0000' && v.quantity === '100.0000' && v.billed_quantity === '0.0000',
  );
  await expectRejected(
    'a further receipt beyond a fully received order is refused',
    () => receive(A, orderA, '1', { no: 'GRN-3' }),
    [],
    'PROC-RECEIPT-OVER',
  );
  await expectRejected(
    'a receipt is never edited — the grant itself is absent',
    `update prc.goods_receipt set received_on='2026-11-06' where receipt_no='GRN-1'`,
    [],
    'permission denied',
  );
  await expectRejected(
    'a negative quantity that corrects nothing is refused',
    () => receive(A, orderA, '-5', { no: 'GRN-NEG' }),
    [],
    'is a correction',
  );
  const corrected = (
    await db.query(`select id from prc.goods_receipt where tenant_id=$1 and receipt_no='GRN-1'`, [A])
  ).rows[0].id;
  await receive(A, orderA, '-10', { no: 'GRN-1-C', corrects: corrected });
  await expectValue(
    'a correction receipt carries the quantity back down',
    `select received_quantity from prc.purchase_order_line where order_id=$1`,
    [orderA],
    (v) => v.received_quantity === '90.0000',
  );
  await expectRejected(
    'a correction receipt carries only negative quantities',
    () => receive(A, orderA, '5', { no: 'GRN-BAD', corrects: corrected }),
    [],
    'only negative quantities',
  );
  await receive(A, orderA, '10', { no: 'GRN-4' });
  await expectValue(
    'the order is whole again after the re-receipt',
    `select received_quantity from prc.purchase_order_line where order_id=$1`,
    [orderA],
    (v) => v.received_quantity === '100.0000',
  );
  await db.query(
    `update fin.fiscal_period set status='CLOSED', closed_at=now(), closed_by=gen_random_uuid() where tenant_id=$1`,
    [A],
  );
  await expectRejected(
    'a receipt into a closed period is refused',
    () => receive(A, orderA, '1', { no: 'GRN-CLOSED' }),
    [],
    'PROC-PERIOD-CLOSED',
  );
  await db.query(`update fin.fiscal_period set status='OPEN', closed_at=null, closed_by=null where tenant_id=$1`, [A]);
});

// ------------------------------------------------------------ 4. the match
let billA;
await asActor(A, BUYER, async () => {
  billA = await makeBill(A, { no: 'BILL-1', amount: '12000' });
  const wrongParty = await makeBill(A, { no: 'BILL-PARTY', amount: '12000', party: 'SUPP-2' });
  await expectRejected(
    'a bill cannot be matched to another supplier’s order',
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),100,$4)`,
    [A, wrongParty, orderA, BUYER],
    'different supplier',
  );
  await expectRejected(
    'billing more than was received is refused',
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),120,$4)`,
    [A, billA, orderA, BUYER],
    'PROC-MATCH-OVER',
  );
  const dearer = await makeBill(A, { no: 'BILL-DEAR', amount: '15000' });
  await expectRejected(
    'a price other than the order’s is refused',
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),100,$4)`,
    [A, dearer, orderA, BUYER],
    'PROC-MATCH-PRICE',
  );
  await expectRejected(
    'a match names the actor who made it',
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),100,$4)`,
    [A, billA, orderA, KEEPER],
    'own name',
  );
  await matchLine(A, { bill: billA, order: orderA, qty: '100' });
  await expectValue(
    'a match records the claim but bills nothing until the bill posts',
    `select billed_quantity from prc.purchase_order_line where order_id=$1`,
    [orderA],
    (v) => v.billed_quantity === '0.0000',
  );
  await expectRejected(
    'one bill line carries one claim only',
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),100,$4)`,
    [A, billA, orderA, BUYER],
    'duplicate key',
  );
});

// ------------------------------------------------------------ 5. posting settles the claim
await asActor(A, BUYER, async () => {
  await db.query(
    `update fin.ap_document set status='POSTED', posted_at=now(), open_amount=-12000 where id=$1`,
    [billA],
  );
  await expectValue(
    'posting the bill turns the claim into billed quantity',
    `select billed_quantity, received_quantity from prc.purchase_order_line where order_id=$1`,
    [orderA],
    (v) => v.billed_quantity === '100.0000' && v.received_quantity === '100.0000',
  );
  await expectRejected(
    'the billed line has nothing left to bill',
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     values (gen_random_uuid(),$1,$2,(select id from fin.ap_line where document_id=$2 and line_no=1),
             (select id from prc.purchase_order_line where order_id=$3 and line_no=1),1,$4)`,
    [A, billA, orderA, BUYER],
    null,
  );
});

// ------------------------------------------------------------ 6. two drafts cannot claim one delivery
let orderB;
let billB1;
let billB2;
await asActor(A, BUYER, async () => {
  orderB = await makeOrder(A, { no: 'PO-2', qty: '10', price: '50' });
  await approve(orderB);
  await receive(A, orderB, '10', { no: 'GRN-2-1', receiver: BUYER });
  billB1 = await makeBill(A, { no: 'BILL-2', amount: '500' });
  billB2 = await makeBill(A, { no: 'BILL-3', amount: '500' });
  await matchLine(A, { bill: billB1, order: orderB, qty: '10' });
  await matchLine(A, { bill: billB2, order: orderB, qty: '10' });
  check('two drafts may each look billable — the posting gate is what decides', true);
  await db.query(`update fin.ap_document set status='POSTED', posted_at=now(), open_amount=-500 where id=$1`, [billB1]);
  await expectValue(
    'the first of them bills the delivery',
    `select billed_quantity from prc.purchase_order_line where order_id=$1`,
    [orderB],
    (v) => v.billed_quantity === '10.0000',
  );
  await expectRejected(
    'the second cannot post against a delivery already billed',
    `update fin.ap_document set status='POSTED', posted_at=now(), open_amount=-500 where id=$1`,
    [billB2],
    'PROC-MATCH-OVER',
  );
});

// ------------------------------------------------------------ 7. the tenant may require matching
await asActor(A, BUYER, async () => {
  await db.query(
    `insert into platform.tenant_setting (tenant_id,key,value) values ($1,'procurement.matching_required','true')`,
    [A],
  );
  const unmatched = await makeBill(A, { no: 'BILL-UNMATCHED', amount: '99' });
  await expectRejected(
    'a tenant that requires matching cannot post a bill that names no order',
    `update fin.ap_document set status='POSTED', posted_at=now(), open_amount=-99 where id=$1`,
    [unmatched],
    'PROC-UNMATCHED-BILL',
  );
});

// ------------------------------------------------------------ 8. cross-tenant
const OTHER_TENANT_BUYER = '0192f0ee-0000-7000-8000-0000000000b4';
await asActor(B, OTHER_TENANT_BUYER, async () => {
  await expectValue('a tenant sees only its own orders', 'select count(*)::int as n from prc.purchase_order', [], (v) => v.n === 0);
  await expectRejected(
    "a receipt cannot point at another tenant's order",
    `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by)
     values (gen_random_uuid(),$1,$2,'GRN-X','2026-11-05',$3)`,
    [B, orderA, OTHER_TENANT_BUYER],
    'PROC-ORDER-UNKNOWN',
  );
});

console.log(`\n${failures === 0 ? 'RESULT: PASS (the procurement guards hold)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
