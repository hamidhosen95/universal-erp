/**
 * The GR/IR controls are guards, not decoration (epic E09).
 *
 * Two things are asserted, and the second is the one that matters:
 *
 *   1. **the differential** — two tenants receive the same delivery. The one that declared an account
 *      posts exactly one accrual; the one that did not posts none. Nothing about the request differs,
 *      so the difference is the declaration;
 *   2. **every guard is load-bearing** — for each of the five, the violation is refused at baseline,
 *      the trigger is dropped inside the transaction, the *same statement* is then accepted, and the
 *      transaction is rolled back. A guard that is never shown failing is a guard nobody has tested.
 *
 * The drops run as the owner, not under `set role app_rw`: a role cannot drop a trigger it does not
 * own, and a harness that cannot perform the probe proves nothing. The tenant and the actor are still
 * set, so the guard that answers is the one this case names.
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
const BUYER_B = '0192f0ee-0000-7000-8000-0000000000b4';
const KEEPER_B = '0192f0ee-0000-7000-8000-0000000000b5';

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
  [B, 'b', { buyer: BUYER_B, keeper: KEEPER_B }],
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

const accountOf = async (tenant, code) =>
  (await db.query(`select id from fin.account where tenant_id=$1 and code=$2`, [tenant, code])).rows[0].id;
const supplierOf = async (tenant) =>
  (await db.query(`select id from fin.party where tenant_id=$1 and code='SUPP-1'`, [tenant])).rows[0].id;

const makeOrder = async (tenant, actor, no) => {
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

const draftAccrual = async (tenant, order, { value = '12000', receiptId } = {}) => {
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
     values (gen_random_uuid(),$1,$2,1,(select id from fin.account where tenant_id=$1 and code='5000'),$3,0,'BDT'),
            (gen_random_uuid(),$1,$2,2,(select id from fin.account where tenant_id=$1 and code='2100'),0,$3,'BDT')`,
    [tenant, entry, value],
  );
  return entry;
};

const receive = async (tenant, order, { actor, no, entry = null, id = null }) => {
  await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  const receipt = (
    await db.query(
      `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by,entry_id)
       values (coalesce($6::uuid, gen_random_uuid()),$1,$2,$3,'2026-11-05',$4,$5) returning id`,
      [tenant, order, no, actor, entry, id],
    )
  ).rows[0].id;
  await db.query(
    `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity)
     values (gen_random_uuid(),$1,$2,(select id from prc.purchase_order_line where order_id=$3 and line_no=1),'100')`,
    [tenant, receipt, order],
  );
  return receipt;
};

const tryIt = async (fn) => {
  const sp = `sp${savepoints++}`;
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

// ------------------------------------------------------------ the differential
// The same delivery in two tenants. A declared account is the only difference between them.
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
const orderA = await makeOrder(A, BUYER, 'PO-CTRL-A');
await db.exec('commit');
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [B]);
const orderB = await makeOrder(B, BUYER_B, 'PO-CTRL-B');
await db.exec('commit');

await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await db.query("select set_config('app.actor_id',$1,true)", [BUYER]);
await db.query(
  `insert into prc.control_account (tenant_id,kind,account_id,declared_by)
   values ($1,'GR_IR',(select id from fin.account where tenant_id=$1 and code='2100'),$2)`,
  [A, BUYER],
);
await db.exec('commit');

const receiptAId = '0192f0ee-0000-7000-8000-0000000000c1';
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
const accrualA = await draftAccrual(A, orderA, { receiptId: receiptAId });
await receive(A, orderA, { actor: KEEPER, no: 'GRN-CTRL-A', entry: accrualA, id: receiptAId });
await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [accrualA]);
await db.exec('commit');

await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [B]);
const receiptB = await receive(B, orderB, { actor: KEEPER_B, no: 'GRN-CTRL-B' });
await db.exec('commit');

const entriesOf = async (tenant) =>
  (
    await db.query(
      `select count(*)::int as n from fin.journal_entry
        where tenant_id=$1 and source_type='PRC_RECEIPT' and status='POSTED'`,
      [tenant],
    )
  ).rows[0].n;
const legOf = async (tenant) =>
  (
    await db.query(
      `select round(sum(l.credit - l.debit),4)::text as moved
         from fin.journal_line l join fin.journal_entry e on e.id=l.entry_id
        where l.tenant_id=$1 and e.status='POSTED'
          and l.account_id=(select id from fin.account where tenant_id=$1 and code='2100')`,
      [tenant],
    )
  ).rows[0].moved;

check('the undeclared tenant posts no accrual for the same delivery', (await entriesOf(B)) === 0, `entries=${await entriesOf(B)}`);
check('the declared tenant posts exactly one accrual for the same delivery', (await entriesOf(A)) === 1, `entries=${await entriesOf(A)}`);
check('and the account carries the order value as a credit', (await legOf(A)) === '12000.0000', `moved=${await legOf(A)}`);
check(
  'the undeclared delivery still exists, with nothing accrued behind it',
  receiptB !== null && (await db.query(`select entry_id from prc.goods_receipt where id=$1`, [receiptB])).rows[0].entry_id === null,
);

// ------------------------------------------------------------ every guard is load-bearing
const loadBearing = async (name, tenant, actor, { trigger, sql, params = [] }, marker) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  try {
    const baseline = await tryIt(async () => db.query(sql, params));
    check(`${name} — refused at baseline`, baseline !== null && baseline.includes(marker), baseline ?? 'no error raised');

    const table = trigger.startsWith('trg_control_account')
      ? 'prc.control_account'
      : trigger === 'trg_goods_receipt_accrued'
        ? 'prc.goods_receipt'
        : 'fin.journal_entry';
    await db.exec(`drop trigger ${trigger} on ${table}`);

    const after = await tryIt(async () => db.query(sql, params));
    check(
      `${name} — with ${trigger} gone, the same statement goes through`,
      after === null,
      after ? `still refused: ${after}` : 'accepted — it is load-bearing',
    );
  } finally {
    await db.exec('rollback');
  }
};

const freshOrder = async (tenant, actor, no) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  const order = await makeOrder(tenant, actor, no);
  await db.exec('commit');
  return order;
};

// 1. the pairing invariant
const orderP1 = await freshOrder(A, BUYER, 'PO-LB-1');
await loadBearing(
  'a receipt with no accrual behind it',
  A,
  KEEPER,
  {
    trigger: 'trg_goods_receipt_accrued',
    sql: `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by)
          values (gen_random_uuid(),$1,$2,'GRN-LB-1','2026-11-05',$3)`,
    params: [A, orderP1, KEEPER],
  },
  'PROC-GRIR-NOT-DECLARED',
);

// 2. the leg, for a receipt
const orderL1 = await freshOrder(A, BUYER, 'PO-LB-2');
const wrongId = '0192f0ee-0000-7000-8000-0000000000c2';
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
const wrongEntry = await draftAccrual(A, orderL1, { receiptId: wrongId, value: '500' });
await receive(A, orderL1, { actor: KEEPER, no: 'GRN-LB-2', entry: wrongEntry, id: wrongId });
await db.exec('commit');
await loadBearing(
  'an accrual that posts the wrong value',
  A,
  BUYER,
  {
    trigger: 'trg_journal_entry_grir_leg',
    sql: `update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`,
    params: [wrongEntry],
  },
  'PROC-GRIR-LEG-INVALID',
);

// 3. the declaration's type and counter-party rules
await loadBearing(
  'declaring an expense account as the accrual account',
  A,
  BUYER,
  {
    trigger: 'trg_control_account_valid',
    sql: `update prc.control_account set account_id=$2 where tenant_id=$1 and kind='GR_IR'`,
    params: [A, await accountOf(A, '5000')],
  },
  'PROC-GRIR-ACCOUNT-INVALID',
);

// 4. a withdrawal that would strand a balance
await loadBearing(
  'withdrawing a declaration that still holds value',
  A,
  BUYER,
  {
    trigger: 'trg_control_account_removable',
    sql: `delete from prc.control_account where tenant_id=$1 and kind='GR_IR'`,
    params: [A],
  },
  'PROC-GRIR-ACCOUNT-INVALID',
);

// 5. the first declaration made after deliveries that were never accrued (epic E26, D-61).
//    Since E26 this refusal is a *deferred* check, so it answers at commit; the probe asks for it where
//    commit would (`set constraints all immediate`). Tenant B has a delivery and no accrual — that is what
//    the differential above established.
const staleCase = async (drop) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [B]);
  await db.query("select set_config('app.actor_id',$1,true)", [BUYER_B]);
  try {
    await db.query(
      `insert into prc.control_account (tenant_id,kind,account_id,declared_by)
       values ($1,'GR_IR',(select id from fin.account where tenant_id=$1 and code='2100'),$2)`,
      [B, BUYER_B],
    );
    if (drop) await db.exec('drop trigger trg_control_account_stale on prc.control_account');
    return await tryIt(async () => db.query('set constraints all immediate'));
  } finally {
    await db.exec('rollback');
  }
};

const staleBaseline = await staleCase(false);
check(
  'declaring after a delivery that was never accrued — refused at commit',
  (staleBaseline ?? '').includes('PROC-GRIR-ACCOUNT-INVALID'),
  staleBaseline ?? 'no error raised',
);
const staleDropped = await staleCase(true);
check(
  'declaring after a delivery that was never accrued — with trg_control_account_stale gone, it goes through',
  staleDropped === null,
  staleDropped ? `still refused: ${staleDropped}` : 'accepted — it is load-bearing',
);

// ------------------------------------------------------------ what must not have moved
const ledgerGrants = await db.query(
  `select string_agg(privilege_type, ',' order by privilege_type) as privileges
     from information_schema.role_table_grants
    where grantee='app_rw' and table_schema='fin' and table_name='journal_entry'`,
);
check(
  'E09 grants nothing new on the ledger',
  ledgerGrants.rows[0]?.privileges === 'INSERT,SELECT,UPDATE',
  ledgerGrants.rows[0]?.privileges ?? '',
);

console.log(`\nRESULT: ${failures === 0 ? 'PASS (every accrual guard is load-bearing)' : `FAIL (${failures} failed)`}`);
if (failures > 0) process.exit(1);
