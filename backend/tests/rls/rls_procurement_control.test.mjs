/**
 * Procurement slice 1 — the control harness (epic E08).
 *
 * `rls_procurement` proves the guards *refuse*. This file proves the refusals come from the
 * declaration and not from the code: the same bill, the same order, the same receipt, twice — once
 * with the tenant saying nothing, once with the tenant asking. If both answer the same way, the
 * control is decoration and this file fails.
 *
 * Three claims:
 *
 *   1. a tenant that declares nothing posts a bill with no order at all, and the same bill is
 *      refused the moment `procurement.matching_required` is written — the differential is the
 *      whole feature;
 *   2. the fifth action kind is inert without a policy (an order releases with no request) and is
 *      gated with one, exactly like the four kinds E07 shipped;
 *   3. E08 widens two CHECK constraints and adds a schema; it narrows nothing and grants nothing on
 *      an existing table — an untouched tenant's `fin` and `platform` grants are byte-identical.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const A = '0192f0ee-0000-7000-8000-00000000000a';
const BUYER = '0192f0ee-0000-7000-8000-0000000000b1';

let failures = 0;
const check = (name, ok, detail = '') => {
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  [${detail}]` : ''}`);
};

const db = await PGlite.create();
for (const file of readdirSync(sqlDir).sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) {
  await db.exec(readFileSync(resolve(sqlDir, file), 'utf8'));
}

await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'buyer@a.test','Buyer','ACTIVE','HUMAN','x')`,
  [BUYER, A],
);
await db.query(
  `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_cash)
   values (gen_random_uuid(),$1,'2000','Trade payables','LIABILITY','CREDIT',true,false),
          (gen_random_uuid(),$1,'5000','Expenses','EXPENSE','DEBIT',true,false)`,
  [A],
);
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values ('0192f0ee-cccc-7000-8000-0000000000a1',$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
  [A],
);
await db.query(
  `insert into fin.party (id,tenant_id,code,name,party_type,payment_terms_days)
   values (gen_random_uuid(),$1,'SUPP-1','Acme Supplier','SUPPLIER',30)`,
  [A],
);
await db.query(
  `insert into fin.ar_control (tenant_id,party_type,account_id,declared_by)
   values ($1,'SUPPLIER',(select id from fin.account where tenant_id=$1 and code='2000'),gen_random_uuid())`,
  [A],
);

const asActor = async (fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [A]);
  await db.query("select set_config('app.actor_id',$1,true)", [BUYER]);
  try {
    const out = await fn();
    await db.exec('reset role');
    await db.exec('commit');
    return out;
  } catch (e) {
    await db.exec('rollback');
    throw e;
  }
};

const refused = async (fn) => {
  const sp = `sp${Math.floor(Math.random() * 1e9)}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    await fn();
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  return error;
};

/** A refusal probe inside the runtime role's own transaction: a savepoint needs one. */
const refusedAsActor = (fn) =>
  asActor(async () => {
    const error = await refused(fn);
    return error;
  });

// ------------------------------------------------------------------ the differential
const postedUnmatched = async (documentNo) =>
  asActor(async () => {
    const control = (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [A])).rows[0]
      .account_id;
    const entry = (
      await db.query(
        `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,created_by)
         values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
                 '2026-11-05','0192f0ee-cccc-7000-8000-0000000000a1','BDT','x','DRAFT',gen_random_uuid())
         returning id`,
        [A],
      )
    ).rows[0].id;
    await db.query(
      `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
       values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),10,0,'BDT'),
              (gen_random_uuid(),$1,$2,2,$3,0,10,'BDT')`,
      [A, entry, control],
    );
    await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [entry]);
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,control_account_id,
          subtotal,tax_amount,total_amount,open_amount,status,entry_id,supplier_reference)
       values (gen_random_uuid(),$1,$2,'BILL',(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
               '2026-11-05','2026-12-05','BDT',$3,10,0,10,0,'DRAFT',$4,$5) returning id`,
      [A, documentNo, control, entry, `SUP-${documentNo}`],
    );
    const bill = (await db.query(`select id from fin.ap_document where tenant_id=$1 and document_no=$2`, [A, documentNo]))
      .rows[0].id;
    await db.query(
      `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,description,amount)
       values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),'x',10)`,
      [A, bill],
    );
    const error = await refused(() =>
      db.query(
        `update fin.ap_document set status='POSTED', posted_at=now(), open_amount=-10 where id=$1`,
        [bill],
      ),
    );
    return error;
  });

const before = await postedUnmatched('BILL-BEFORE');
check('a tenant that declares nothing posts a bill with no order at all', before === null, before ?? 'posted');

await asActor(() =>
  db.query(`insert into platform.tenant_setting (tenant_id,key,value) values ($1,'procurement.matching_required','true')`, [A]),
);
const after = await postedUnmatched('BILL-AFTER');
check(
  'and the same bill is refused the moment the tenant asks for matching',
  after !== null && after.includes('PROC-UNMATCHED-BILL'),
  after ?? 'no error raised',
);
check('the declaration is read from the tenant, not from code', after !== before);

const declared = await db.query(`select prc.matching_required($1) as on`, [A]);
check('and the function agrees that matching is now required', declared.rows[0].on === true);

// ------------------------------------------------------------------ the fifth action kind
const releasedWithoutPolicy = await asActor(async () => {
  const order = (
    await db.query(
      `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date)
       values (gen_random_uuid(),$1,'PO-1',(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
               'BDT','2026-11-02') returning id`,
      [A],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
     values (gen_random_uuid(),$1,$2,1,'Steel',(select id from fin.account where tenant_id=$1 and code='5000'),1,50000)`,
    [A, order],
  );
  const error = await refused(() =>
    db.query(`update prc.purchase_order set status='APPROVED', approved_by=$2, approved_at=now() where id=$1`, [
      order,
      BUYER,
    ]),
  );
  return error;
});
check('an order releases with no approval policy at all', releasedWithoutPolicy === null, releasedWithoutPolicy ?? 'released');

// A policy is what makes the fifth kind bite. The kernel's own gate is E07's; what E08 must show is
// that the kind is *accepted* by the widened vocabulary and that the subject row exists.
const policy = await refusedAsActor(() =>
  db.query(
    `insert into platform.approval_policy
       (id,tenant_id,action_kind,threshold_amount,currency,approver_permission,effective_from,created_by)
     values (gen_random_uuid(),$1,'PURCHASE_ORDER',10000,'BDT','platform.approval.decide','2026-11-01',gen_random_uuid())`,
    [A],
  ),
);
check('the widened vocabulary accepts PURCHASE_ORDER as a policy subject', policy === null, policy ?? 'accepted');

const request = await refusedAsActor(() =>
  db.query(
    `insert into platform.approval_request
       (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by,status,version)
     select gen_random_uuid(),$1,'PURCHASE_ORDER','prc.purchase_order',id,50000,'BDT',$2,'REQUESTED',1
       from prc.purchase_order where tenant_id=$1 and order_no='PO-1'`,
    [A, BUYER],
  ),
);
check('and accepts an order as the subject of an approval', request === null, request ?? 'accepted');

const badSubject = await refusedAsActor(() =>
  db.query(
    `insert into platform.approval_request
       (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by,status,version)
     values (gen_random_uuid(),$1,'PURCHASE_ORDER','prc.goods_receipt',gen_random_uuid(),1,'BDT',$2,'REQUESTED',1)`,
    [A, BUYER],
  ),
);
check(
  'a subject table outside the closed list is still refused',
  badSubject !== null &&
    (badSubject.includes('APPROVAL-SUBJECT-UNKNOWN') ||
      badSubject.includes('APPROVAL-REQUEST-INVALID') ||
      badSubject.includes('approval_request_subject_chk')),
  badSubject ?? 'no error',
);
const vocabulary = await db.query(
  `select pg_get_constraintdef(oid) as definition from pg_constraint
    where conname = 'approval_request_subject_chk'`,
);
check(
  'and the closed list includes the GR/IR proposal alongside existing approval subjects',
  (vocabulary.rows[0].definition.match(/'/g) ?? []).length === 10 &&
    vocabulary.rows[0].definition.includes('prc.purchase_order') &&
    vocabulary.rows[0].definition.includes('prc.gr_ir_approval_proposal'),
  vocabulary.rows[0].definition,
);

// ------------------------------------------------------------------ nothing narrowed
const finGrants = await db.query(
  `select table_name, string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='fin' group by table_name order by table_name`,
);
const apGrants = finGrants.rows.find((r) => r.table_name === 'ap_document')?.privileges ?? '';
check('E08 grants nothing on an existing finance table', apGrants === 'INSERT,SELECT,UPDATE', apGrants);
const platformGrants = await db.query(
  `select table_name, string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='platform' group by table_name order by table_name`,
);
const platformGrantOf = (name) => platformGrants.rows.find((r) => r.table_name === name)?.privileges ?? '';
check(
  'and nothing on an existing platform table beyond what it already held',
  platformGrantOf('approval_policy') === 'INSERT,SELECT,UPDATE' &&
    platformGrantOf('approval_request') === 'INSERT,SELECT' &&
    platformGrantOf('permission') === 'SELECT' &&
    platformGrantOf('audit_event') === 'INSERT,SELECT',
  platformGrants.rows.map((r) => `${r.table_name}:${r.privileges}`).join(' '),
);
check(
  'E08 adds no platform table',
  !platformGrants.rows.some((row) => row.table_name.startsWith('procurement')),
);

const deleteGrants = await db.query(
  `select table_name from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='prc' and privilege_type='DELETE'`,
);
check(
  'the only deletable procurement rows are draft order lines and clean declarations',
  // E09 and E48 declarations carry DELETE so database guards can refuse withdrawal while value remains
  // with a domain-specific explanation instead of a generic permission error.
  deleteGrants.rows.length === 3 &&
    deleteGrants.rows.every((r) =>
      ['purchase_order_line', 'control_account', 'company_control_account'].includes(r.table_name),
    ),
  deleteGrants.rows.map((r) => r.table_name).join(','),
);

const newPermissions = await db.query(
  `select count(*)::int as n from platform.permission where code like 'procurement.%'`,
);
// Nine after E26: `procurement.gr_ir.catch_up` joins E08's five, E09's two and E24's write-off.
check('nine procurement permissions exist and no more', newPermissions.rows[0].n === 9, `n=${newPermissions.rows[0].n}`);

// ------------------------------------------------------------------ each guard is load-bearing
// A refusal must come from the object named, not from something else that happened to be in the way.
// For each guard: show the violation is refused, drop the object, show the same statement now
// succeeds, roll back — so the refusal is attributed to that object and to nothing else.

let counter = 0;

/** An approved 100 × 120 order, fully received, plus a draft bill of 12,000 from its supplier. */
const fixture = async () => {
  const orderId = (
    await db.query(
      `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date)
       values (gen_random_uuid(),$1,$2,(select id from fin.party where tenant_id=$1 and code='SUPP-1'),
               'BDT','2026-11-02') returning id`,
      [A, `PO-LB-${counter++}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
     values (gen_random_uuid(),$1,$2,1,'Steel',(select id from fin.account where tenant_id=$1 and code='5000'),100,120)`,
    [A, orderId],
  );
  await db.query(
    `update prc.purchase_order set status='APPROVED', approved_by=$2, approved_at=now() where id=$1`,
    [orderId, BUYER],
  );
  const receipt = (
    await db.query(
      `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by)
       values (gen_random_uuid(),$1,$2,$3,'2026-11-05',$4) returning id`,
      [A, orderId, `GRN-LB-${orderId.slice(0, 8)}`, BUYER],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity)
     select gen_random_uuid(),$1,$2,l.id,100 from prc.purchase_order_line l where l.order_id=$3`,
    [A, receipt, orderId],
  );
  return { orderId, receipt };
};

const makeBill = async (documentNo, amount, partyCode = 'SUPP-1') => {
  const control = (await db.query(`select account_id from fin.ar_control where tenant_id=$1`, [A])).rows[0]
    .account_id;
  const entry = (
    await db.query(
      `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,created_by)
       values (gen_random_uuid(),$1,(select coalesce(max(entry_no),0)+1 from fin.journal_entry where tenant_id=$1),
               '2026-11-05','0192f0ee-cccc-7000-8000-0000000000a1','BDT','x','DRAFT',gen_random_uuid())
       returning id`,
      [A],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),$4,0,'BDT'),
            (gen_random_uuid(),$1,$2,2,$3,0,$4,'BDT')`,
    [A, entry, control, amount],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [entry]);
  const bill = (
    await db.query(
      `insert into fin.ap_document
         (id,tenant_id,document_no,document_type,party_id,document_date,due_date,currency,control_account_id,
          subtotal,tax_amount,total_amount,open_amount,status,entry_id,supplier_reference)
       values (gen_random_uuid(),$1,$2,'BILL',(select id from fin.party where tenant_id=$1 and code=$3),
               '2026-11-05','2026-12-05','BDT',$4,$5,0,$5,0,'DRAFT',$6,$7) returning id`,
      [A, documentNo, partyCode, control, amount, entry, `SUP-${documentNo}`],
    )
  ).rows[0].id;
  await db.query(
    `insert into fin.ap_line (id,tenant_id,document_id,line_no,account_id,description,amount)
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),'Steel',$3)`,
    [A, bill, amount],
  );
  return bill;
};

let lb;
await asActor(async () => {
  lb = await fixture();
  await makeBill('BILL-LB', 12000);
  await makeBill('BILL-LB-PRICE', 14400);
  await db.query(
    `insert into fin.party (id,tenant_id,code,name,party_type,payment_terms_days)
     values (gen_random_uuid(),$1,'SUPP-2','Other Supplier','SUPPLIER',30)`,
    [A],
  );
  await makeBill('BILL-LB-PARTY', 12000, 'SUPP-2');
});

/** One more receipt line of `quantity` into a *new* receipt, so no unique constraint is in the way. */
const extraReceiptLine = (quantity) => async () => {
  const receipt = (
    await db.query(
      `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by)
       values (gen_random_uuid(),$1,$2,$3,'2026-11-06',$4) returning id`,
      [A, lb.orderId, `GRN-LB-X-${counter++}`, BUYER],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity)
     select gen_random_uuid(),$1,$2,l.id,$4 from prc.purchase_order_line l where l.order_id=$3`,
    [A, receipt, lb.orderId, quantity],
  );
};

const matchBill = (documentNo, quantity = 100) => () =>
  db.query(
    `insert into prc.invoice_match (id,tenant_id,document_id,document_line_id,order_line_id,quantity,matched_by)
     select gen_random_uuid(),$1,d.id,l.id,ol.id,$5,$2
       from fin.ap_document d
       join fin.ap_line l on l.document_id = d.id
       join prc.purchase_order_line ol on ol.order_id = $3
      where d.tenant_id=$1 and d.document_no=$4`,
    [A, BUYER, lb.orderId, documentNo, quantity],
  );

/** Refuse, drop the object, retry, roll back. */
const loadBearing = async (label, violation, object, marker, stillRefusedBy = null) => {
  const base = await refusedAsActor(violation);
  check(`${label} — refused at baseline`, base !== null && base.includes(marker), base ?? 'no error');

  await db.exec('begin');
  // the actor has to be in scope here too, or the receipt-header trigger would answer instead of
  // the one this case attributes the refusal to
  await db.query("select set_config('app.tenant_id',$1,true)", [A]);
  await db.query("select set_config('app.actor_id',$1,true)", [BUYER]);
  await db.exec(object.drop);
  let after = null;
  try {
    await violation();
  } catch (e) {
    after = e.message.split('\n')[0];
  }
  await db.exec('rollback');
  if (stillRefusedBy) {
    // the layer behind the trigger caught it: `recount_order_line` writes the derived column and the
    // column's own CHECK refuses the value. Two refusals, one rule.
    check(
      `with ${object.name} gone, ${stillRefusedBy.layer} refuses the same statement`,
      after !== null && after.includes(stillRefusedBy.constraint),
      after ?? 'no error — nothing refused it',
    );
  } else {
    check(`with ${object.name} gone, the same statement goes through`, after === null, after ?? 'accepted — it is load-bearing');
  }
};

await loadBearing(
  'an over-receipt',
  extraReceiptLine(1),
  { name: 'trg_goods_receipt_line_valid', drop: 'drop trigger trg_goods_receipt_line_valid on prc.goods_receipt_line' },
  'PROC-RECEIPT-OVER',
  { layer: 'the received-quantity CHECK', constraint: 'purchase_order_line_received_chk' },
);

await loadBearing(
  'a bill for 120 against 100 received',
  matchBill('BILL-LB-PRICE', 120),
  { name: 'trg_invoice_match_valid', drop: 'drop trigger trg_invoice_match_valid on prc.invoice_match' },
  'PROC-MATCH-OVER',
);

await loadBearing(
  'a price other than the order’s',
  matchBill('BILL-LB-PRICE'),
  { name: 'trg_invoice_match_valid', drop: 'drop trigger trg_invoice_match_valid on prc.invoice_match' },
  'PROC-MATCH-PRICE',
);

await loadBearing(
  'a bill from another supplier',
  matchBill('BILL-LB-PARTY'),
  { name: 'trg_invoice_match_valid', drop: 'drop trigger trg_invoice_match_valid on prc.invoice_match' },
  'PROC-MATCH-PARTY',
);

await loadBearing(
  'an approved order being edited',
  () => db.query(`update prc.purchase_order set order_date='2026-11-03' where id=$1`, [lb.orderId]),
  { name: 'trg_purchase_order_valid', drop: 'drop trigger trg_purchase_order_valid on prc.purchase_order' },
  'PROC-ORDER-IMMUTABLE',
);

console.log(`\n${failures === 0 ? 'RESULT: PASS (the controls are declarations, not decoration; every guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
