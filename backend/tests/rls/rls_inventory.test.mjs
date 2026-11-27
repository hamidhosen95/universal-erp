/**
 * Inventory-ledger isolation and projection evidence (E46.4).
 *
 * Runs the canonical SQL bundle against PGlite, PostgreSQL compiled to WASM, and exercises the
 * actual runtime role. It proves tenant RLS, company-scope guards, derived-balance privileges,
 * verifier parity, and that rebuild is unavailable to app_rw but can reconstruct the projection.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const A = '0192f0ee-1111-7000-8000-00000000000a';
const B = '0192f0ee-1111-7000-8000-00000000000b';
const HUMAN_A = '0192f0ee-1111-7000-8000-0000000000a1';
const HUMAN_B = '0192f0ee-1111-7000-8000-0000000000b1';
const ROLE_A = '0192f0ee-1111-7000-8000-0000000000a2';
const ROLE_B = '0192f0ee-1111-7000-8000-0000000000b2';
const COMPANY_A = '0192f0ee-1111-7000-8000-0000000000c1';
const COMPANY_B = '0192f0ee-1111-7000-8000-0000000000c2';
const ITEM = '0192f0ee-1111-7000-8000-0000000000d1';
const VALUE_ITEM = '0192f0ee-1111-7000-8000-0000000000d2';
const VALUE_ITEM_MA = '0192f0ee-1111-7000-8000-0000000000d3';
const VALUE_ITEM_SPEC = '0192f0ee-1111-7000-8000-0000000000d4';
const VALUE_ITEM_ROUND = '0192f0ee-1111-7000-8000-0000000000d5';
const VALUE_ITEM_BAD = '0192f0ee-1111-7000-8000-0000000000d6';
const VALUE_ITEM_ADJUST = '0192f0ee-1111-7000-8000-0000000000d7';
const WAREHOUSE_A = '0192f0ee-1111-7000-8000-0000000000e1';
const WAREHOUSE_B = '0192f0ee-1111-7000-8000-0000000000e2';
const RECEIPT = '0192f0ee-1111-7000-8000-0000000000f1';
const ISSUE = '0192f0ee-1111-7000-8000-0000000000f2';
const VALUE_RECEIPT_1 = '0192f0ee-1111-7000-8000-0000000000f4';
const VALUE_RECEIPT_2 = '0192f0ee-1111-7000-8000-0000000000f5';
const VALUE_ISSUE = '0192f0ee-1111-7000-8000-0000000000f6';

let failures = 0;
let savepoint = 0;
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
   values ($1,'inventory-a','Inventory A','rls','starter','bd-chattogram-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'inventory-b','Inventory B','rls','starter','bd-chattogram-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);
await db.query(
  `insert into platform.role (id,tenant_id,code,name,is_system)
   values ($1,$3,'OWNER','Owner A',true),($2,$4,'OWNER','Owner B',true)`,
  [ROLE_A, ROLE_B, A, B],
);
const codes = [
  'platform.organisation.manage',
  'finance.account.manage',
  'inventory.stock.read',
  'inventory.item.manage',
  'inventory.warehouse.manage',
  'inventory.movement.receive',
  'inventory.movement.issue',
  'inventory.movement.transfer',
  'inventory.movement.adjust',
  'inventory.balance.verify',
  'inventory.valuation.manage',
];
for (const tenant of [A, B]) {
  for (const code of codes) {
    await db.query(
      `insert into platform.role_permission (tenant_id,role_id,permission_code)
       values ($1,$2,$3)`,
      [tenant, tenant === A ? ROLE_A : ROLE_B, code],
    );
  }
}
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$3,'human@a.test','Human A','ACTIVE','HUMAN','x'),
          ($2,$4,'human@b.test','Human B','ACTIVE','HUMAN','x')`,
  [HUMAN_A, HUMAN_B, A, B],
);
await db.query(
  `insert into platform.user_role (tenant_id,user_id,role_id)
   values ($1,$2,$3),($4,$5,$6)`,
  [A, HUMAN_A, ROLE_A, B, HUMAN_B, ROLE_B],
);
const asActor = async (tenant, actor, fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  await db.query("select set_config('app.actor_type','HUMAN',true)");
  try {
    const out = await fn();
    await db.exec('reset role');
    await db.exec('commit');
    return out;
  } catch (error) {
    await db.exec('rollback');
    throw error;
  }
};

await asActor(A, HUMAN_A, () =>
  db.query(
    `insert into platform.organisation_unit (id,tenant_id,unit_type,code,company_confirmation,created_by)
     values ($1,$3,'COMPANY','CO-A','PROVISIONAL',$4),($2,$3,'COMPANY','CO-B','PROVISIONAL',$4)`,
    [COMPANY_A, COMPANY_B, A, HUMAN_A],
  ),
);

const refused = async (fn) => {
  const sp = `inventory_sp_${savepoint++}`;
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

const permissionCatalog = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid=c.relnamespace
      where n.nspname='inv' and c.relkind='r' order by c.relname`,
  )
).rows;
check('every inventory table has RLS enabled and forced', permissionCatalog.length === 10 && permissionCatalog.every(
  (row) => row.relrowsecurity && row.relforcerowsecurity,
));

// Prepare company-scoped masters using the same human actor and the normal guards.
await asActor(A, HUMAN_A, async () => {
  await db.query(
    `insert into inv.stock_item (id,tenant_id,sku,description,base_uom,created_by)
     values ($1,$2,'SKU-1','Widget','EA',$3)`,
    [ITEM, A, HUMAN_A],
  );
  await db.query(
    `insert into inv.warehouse (id,tenant_id,company_id,code,name,created_by)
     values ($1,$2,$3,'WH-A','Warehouse A',$5),($4,$2,$6,'WH-B','Warehouse B',$5)`,
    [WAREHOUSE_A, A, COMPANY_A, WAREHOUSE_B, HUMAN_A, COMPANY_B],
  );
});

const insertMovement = async (
  id, tenant, actor, company, kind, key, fingerprint, movementOn = '2026-11-14', reason = null,
) =>
  db.query(
    `insert into inv.stock_movement
       (id,tenant_id,company_id,movement_type,movement_on,reason,idempotency_key,request_fingerprint,created_by,posted_by)
     values ($1,$2,$3,$4,$8,$9,$5,$6,$7,$7)`,
    [id, tenant, company, kind, key, fingerprint, actor, movementOn, reason],
  );

// Configure one company/item valuation pool using active company-owned accounts.
const VALUE_ACCOUNTS = [
  '0192f0ee-1111-7000-8000-000000000101',
  '0192f0ee-1111-7000-8000-000000000102',
  '0192f0ee-1111-7000-8000-000000000103',
  '0192f0ee-1111-7000-8000-000000000104',
  '0192f0ee-1111-7000-8000-000000000105',
];
await asActor(A, HUMAN_A, () =>
  db.query(
    `insert into fin.account (id,tenant_id,company_id,code,name,account_type,normal_side,created_by)
     values ($1,$6,'0192f0ee-1111-7000-8000-0000000000c1','1000','Inventory','ASSET','DEBIT',$7),
            ($2,$6,'0192f0ee-1111-7000-8000-0000000000c1','2000','Receipt clearing','LIABILITY','CREDIT',$7),
            ($3,$6,'0192f0ee-1111-7000-8000-0000000000c1','5000','COGS','EXPENSE','DEBIT',$7),
            ($4,$6,'0192f0ee-1111-7000-8000-0000000000c1','4000','Adjustment gain','INCOME','CREDIT',$7),
            ($5,$6,'0192f0ee-1111-7000-8000-0000000000c1','5100','Adjustment loss','EXPENSE','DEBIT',$7)`,
    [...VALUE_ACCOUNTS, A, HUMAN_A],
  ),
);
await asActor(A, HUMAN_A, async () => {
  await db.query(
    `insert into inv.stock_item (id,tenant_id,sku,description,base_uom,created_by)
     values ($1,$2,'SKU-VAL','FIFO widget','EA',$3),
            ($4,$2,'SKU-MA','Weighted-average widget','EA',$3),
            ($5,$2,'SKU-SPEC','Specific widget','EA',$3),
            ($6,$2,'SKU-ROUND','Rounding widget','EA',$3),
            ($7,$2,'SKU-BAD','Unconfigured widget','EA',$3),
            ($8,$2,'SKU-ADJ','Adjustment widget','EA',$3)`,
    [VALUE_ITEM, A, HUMAN_A, VALUE_ITEM_MA, VALUE_ITEM_SPEC, VALUE_ITEM_ROUND, VALUE_ITEM_BAD, VALUE_ITEM_ADJUST],
  );
  await db.query(
    `insert into platform.company_configuration
       (id,tenant_id,company_id,effective_from,legal_name,jurisdiction_code,functional_currency,
        fiscal_calendar_variant,tax_registration_set,sealing_dates,lock_dates,created_by)
     values ('0192f0ee-1111-7000-8000-0000000000c3',$1,$2,'2026-01-01','Company A Ltd','BD',
             'BDT','BD_STANDARD','[]'::jsonb,'[]'::jsonb,'[]'::jsonb,$3)`,
    [A, COMPANY_A, HUMAN_A],
  );
  await db.query(
    `insert into platform.company_confirmation
       (id,tenant_id,company_id,configuration_id,confirmed_by,account_set_fingerprint,reason)
     select gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-0000000000c3',$3,
            md5(coalesce(string_agg(a.id::text,',' order by a.id),'')),'Confirmed for valuation testing'
       from fin.account a where a.tenant_id=$1 and a.company_id=$2`,
    [A, COMPANY_A, HUMAN_A],
  );
  await db.query(
    `insert into fin.fiscal_period (id,tenant_id,code,company_id,starts_on,ends_on,created_by)
     values (gen_random_uuid(),$1,'FY26',$2,'2026-01-01','2026-12-31',$3)`,
    [A, COMPANY_A, HUMAN_A],
  );
  await db.query(
    `insert into inv.valuation_policy
       (id,tenant_id,company_id,item_id,method,inventory_account_id,receipt_offset_account_id,
        issue_account_id,adjustment_gain_account_id,adjustment_loss_account_id,created_by)
     values (gen_random_uuid(),$1,$2,$3,'FIFO',$6,$7,$8,$9,$10,$11),
            (gen_random_uuid(),$1,$2,$4,'MOVING_AVERAGE',$6,$7,$8,$9,$10,$11),
            (gen_random_uuid(),$1,$2,$5,'SPECIFIC',$6,$7,$8,$9,$10,$11),
            (gen_random_uuid(),$1,$2,$12,'FIFO',$6,$7,$8,$9,$10,$11),
            (gen_random_uuid(),$1,$2,$13,'FIFO',$6,$7,$8,$9,$10,$11)`,
    [A, COMPANY_A, VALUE_ITEM, VALUE_ITEM_MA, VALUE_ITEM_SPEC, ...VALUE_ACCOUNTS, HUMAN_A,
      VALUE_ITEM_ROUND, VALUE_ITEM_ADJUST],
  );
});
await asActor(A, HUMAN_A, async () => {
  const wrongType = await refused(() =>
    db.query(
      `insert into inv.valuation_policy
         (id,tenant_id,company_id,item_id,method,inventory_account_id,receipt_offset_account_id,
          issue_account_id,adjustment_gain_account_id,adjustment_loss_account_id,created_by)
       values (gen_random_uuid(),$1,$2,$3,'FIFO',$4,$5,$6,$7,$8,$9)`,
      [A, COMPANY_A, VALUE_ITEM_BAD, VALUE_ACCOUNTS[1], VALUE_ACCOUNTS[1], ...VALUE_ACCOUNTS.slice(2), HUMAN_A],
    ),
  );
  check('valuation policy refuses an account with the wrong type', wrongType?.includes('INV-VALUATION-ACCOUNT'), wrongType ?? '');
  const crossCompany = await refused(() =>
    db.query(
      `insert into inv.valuation_policy
         (id,tenant_id,company_id,item_id,method,inventory_account_id,receipt_offset_account_id,
          issue_account_id,adjustment_gain_account_id,adjustment_loss_account_id,created_by)
       values (gen_random_uuid(),$1,$2,$3,'FIFO',$4,$5,$6,$7,$8,$9)`,
      [A, COMPANY_B, VALUE_ITEM_BAD, ...VALUE_ACCOUNTS, HUMAN_A],
    ),
  );
  check('valuation policy refuses to borrow another company account mapping',
    crossCompany?.includes('INV-VALUATION-ACCOUNT'), crossCompany ?? '');
});

// A real receipt and issue exercise the AFTER-line balance helper as app_rw.
await asActor(A, HUMAN_A, async () => {
  await insertMovement(RECEIPT, A, HUMAN_A, COMPANY_A, 'RECEIPT', 'pglite-receipt', 'a'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
     values (gen_random_uuid(),$1,$2,$3,1,$4,$5,10)`,
    [A, COMPANY_A, RECEIPT, ITEM, WAREHOUSE_A],
  );
  await insertMovement(ISSUE, A, HUMAN_A, COMPANY_A, 'ISSUE', 'pglite-issue', 'b'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
     values (gen_random_uuid(),$1,$2,$3,1,$4,$5,-3)`,
    [A, COMPANY_A, ISSUE, ITEM, WAREHOUSE_A],
  );
  const quantity = (
    await db.query(
      `select quantity_on_hand from inv.stock_balance where tenant_id=$1 and item_id=$2 and warehouse_id=$3`,
      [A, ITEM, WAREHOUSE_A],
    )
  ).rows[0].quantity_on_hand;
  check('receipt and issue maintain the expected balance under app_rw', Number(quantity) === 7, `${quantity}`);
  const drift = (await db.query(`select count(*)::int n from inv.verify_stock_balance($1)`, [A])).rows[0].n;
  check('ledger verifier reports no drift after posting', drift === 0, `drift=${drift}`);

  const updateError = await refused(() =>
    db.query(`update inv.stock_balance set quantity_on_hand=999 where tenant_id=$1`, [A]),
  );
  check('runtime role cannot write the derived balance directly', updateError?.includes('permission denied'), updateError ?? '');

  const rebuildError = await refused(() => db.query(`select inv.rebuild_stock_balance($1)`, [A]));
  check('runtime role cannot execute the operator rebuild', rebuildError?.includes('permission denied'), rebuildError ?? '');

  const foreignCompanyError = await refused(async () => {
    await insertMovement('0192f0ee-1111-7000-8000-0000000000f3', A, HUMAN_A, COMPANY_A, 'RECEIPT', 'wrong-company', 'c'.repeat(64));
    await db.query(
      `insert into inv.stock_movement_line
         (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
       values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-0000000000f3',1,$3,$4,1)`,
      [A, COMPANY_A, ITEM, WAREHOUSE_B],
    );
  });
  check('movement cannot post stock through a warehouse owned by another company',
    foreignCompanyError?.includes('INV-SCOPE-CONFLICT'), foreignCompanyError ?? '');
});

// Receipt cost layers and a FIFO issue are created atomically from company-scoped quantity movements.
await asActor(A, HUMAN_A, async () => {
  await insertMovement(VALUE_RECEIPT_1, A, HUMAN_A, COMPANY_A, 'RECEIPT', 'fifo-receipt-1', 'd'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values (gen_random_uuid(),$1,$2,$3,1,$4,$5,4,5)`,
    [A, COMPANY_A, VALUE_RECEIPT_1, VALUE_ITEM, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement(VALUE_RECEIPT_2, A, HUMAN_A, COMPANY_A, 'RECEIPT', 'fifo-receipt-2', 'e'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values (gen_random_uuid(),$1,$2,$3,1,$4,$5,3,7)`,
    [A, COMPANY_A, VALUE_RECEIPT_2, VALUE_ITEM, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement(VALUE_ISSUE, A, HUMAN_A, COMPANY_A, 'ISSUE', 'fifo-issue', 'f'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
     values (gen_random_uuid(),$1,$2,$3,1,$4,$5,-5)`,
    [A, COMPANY_A, VALUE_ISSUE, VALUE_ITEM, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  const valueRows = (
    await db.query(
      `select count(*)::int n, sum(value_delta) as value
         from inv.valuation_event where tenant_id=$1 and company_id=$2 and item_id=$3`,
      [A, COMPANY_A, VALUE_ITEM],
    )
  ).rows[0];
  check('FIFO receipt and issue create immutable value events', valueRows.n === 3 && Number(valueRows.value) === 14);
  const allocations = (
    await db.query(
      `select sum(quantity_consumed) quantity, sum(value_consumed) value, count(*)::int n
         from inv.valuation_allocation a join inv.valuation_event e
           on e.tenant_id=a.tenant_id and e.id=a.valuation_event_id
        where e.tenant_id=$1 and e.company_id=$2 and e.item_id=$3 and e.movement_type='ISSUE'`,
      [A, COMPANY_A, VALUE_ITEM],
    )
  ).rows[0];
  check('FIFO consumes oldest open layer quantities and costs', Number(allocations.quantity) === 5
    && Number(allocations.value) === 27 && allocations.n === 2);
  const journalProof = (await db.query(
    `select count(*)::int entries,
            count(*) filter (where je.status='POSTED' and je.source_type='INVENTORY_VALUATION')::int posted,
            count(*) filter (where sums.debit=sums.credit)::int balanced
       from inv.valuation_event e
       join fin.journal_entry je on je.id=e.journal_entry_id and je.tenant_id=e.tenant_id
       join lateral (select sum(l.base_debit) debit,sum(l.base_credit) credit
                       from fin.journal_line l where l.entry_id=je.id) sums on true
      where e.tenant_id=$1 and e.item_id=$2`,
    [A, VALUE_ITEM],
  )).rows[0];
  check('each non-zero FIFO event creates one linked, posted, balanced GL journal',
    journalProof.entries === 3 && journalProof.posted === 3 && journalProof.balanced === 3,
    JSON.stringify(journalProof));
  const journalSides = (await db.query(
    `select sum(l.debit) filter (where l.account_id=$3) inventory_debit,
            sum(l.credit) filter (where l.account_id=$3) inventory_credit,
            sum(l.debit) filter (where l.account_id=$4) issue_debit,
            sum(l.credit) filter (where l.account_id=$5) receipt_credit
       from inv.valuation_event e join fin.journal_line l
         on l.tenant_id=e.tenant_id and l.entry_id=e.journal_entry_id
      where e.tenant_id=$1 and e.item_id=$2`,
    [A, VALUE_ITEM, VALUE_ACCOUNTS[0], VALUE_ACCOUNTS[2], VALUE_ACCOUNTS[1]],
  )).rows[0];
  check('FIFO journals debit inventory on receipt and COGS on issue',
    Number(journalSides.inventory_debit) === 41 && Number(journalSides.inventory_credit) === 27
      && Number(journalSides.issue_debit) === 27 && Number(journalSides.receipt_credit) === 41,
    JSON.stringify(journalSides));
  const baselineDrift = (await db.query(
    `select * from inv.verify_valuation_gl($1,'2026-11-14')`, [A],
  )).rows;
  check('valuation-to-GL verifier reports no baseline drift', baselineDrift.length === 0,
    JSON.stringify(baselineDrift));
  const valuationBalance = (await db.query(
    `select p.method, coalesce(max(e.currency), cfg.functional_currency) currency,
            sum(e.quantity_delta) quantity, sum(e.value_delta) value
       from inv.valuation_policy p
       left join inv.valuation_event e on e.tenant_id=p.tenant_id
        and e.company_id=p.company_id and e.item_id=p.item_id
       left join lateral (select c.functional_currency from platform.company_configuration c
         where c.tenant_id=p.tenant_id and c.company_id=p.company_id
           and c.recorded_to is null and c.effective_from <= current_date
           and (c.effective_to is null or current_date < c.effective_to)
         order by c.effective_from desc limit 1) cfg on true
      where p.tenant_id=$1 and p.item_id=$2
      group by p.method,cfg.functional_currency`, [A, VALUE_ITEM],
  )).rows[0];
  check('valuation balance projection includes its functional currency',
    valuationBalance.currency === 'BDT' && Number(valuationBalance.quantity) === 2
      && Number(valuationBalance.value) === 14, JSON.stringify(valuationBalance));
  await refused(async () => {
    await db.query(
      `insert into fin.journal_entry
         (id,tenant_id,company_id,entry_no,entry_date,period_id,currency,description,source_type,
          status,idempotency_key,created_by)
       select '0192f0ee-1111-7000-8000-000000000090',$1,$2,9000,'2026-11-14',id,'BDT',
              'temporary manual inventory drift','MANUAL','DRAFT','valuation-drift-control',$3
         from fin.fiscal_period where tenant_id=$1 and company_id=$2 and code='FY26'`,
      [A, COMPANY_A, HUMAN_A],
    );
    await db.query(
      `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
       values ('0192f0ee-1111-7000-8000-000000000091',$1,'0192f0ee-1111-7000-8000-000000000090',1,$2,1,0,'BDT'),
              ('0192f0ee-1111-7000-8000-000000000092',$1,'0192f0ee-1111-7000-8000-000000000090',2,$3,0,1,'BDT')`,
      [A, VALUE_ACCOUNTS[0], VALUE_ACCOUNTS[2]],
    );
    await db.query(
      `update fin.journal_entry set status='POSTED',posted_at=now(),posted_by=$1
        where id='0192f0ee-1111-7000-8000-000000000090'`, [HUMAN_A],
    );
    const drift = (await db.query(
      `select drift from inv.verify_valuation_gl($1,'2026-11-14')
        where company_id=$2 and inventory_account_id=$3`, [A, COMPANY_A, VALUE_ACCOUNTS[0]],
    )).rows[0]?.drift;
    check('valuation-to-GL verifier detects an unlinked manual inventory posting', Number(drift) === -1,
      String(drift));
    const closeError = await refused(() => db.query(
      `update fin.fiscal_period set status='CLOSED',closed_at=now(),closed_by=$1
        where tenant_id=$2 and code='FY26'`, [HUMAN_A, A],
    ));
    check('fiscal period close is blocked while inventory-to-GL drift exists',
      closeError?.includes('FIN-VALUATION-DRIFT'), closeError ?? '');
  });
  const denied = await refused(() => db.query(
    `update inv.valuation_layer set quantity_remaining=999 where tenant_id=$1`, [A],
  ));
  check('runtime role cannot rewrite cost-layer balances', denied?.includes('permission denied'), denied ?? '');
  const eventDenied = await refused(() => db.query(
    `delete from inv.valuation_event where tenant_id=$1`, [A],
  ));
  check('runtime role cannot delete valuation events', eventDenied?.includes('permission denied'), eventDenied ?? '');
  const unvaluedOpening = await refused(() =>
    db.query(
      `insert into inv.valuation_policy
         (id,tenant_id,company_id,item_id,method,inventory_account_id,receipt_offset_account_id,
          issue_account_id,adjustment_gain_account_id,adjustment_loss_account_id,created_by)
       values (gen_random_uuid(),$1,$2,$3,'FIFO',$4,$5,$6,$7,$8,$9)`,
      [A, COMPANY_A, ITEM, ...VALUE_ACCOUNTS, HUMAN_A],
    ),
  );
  check('policy creation refuses existing unvalued stock without an authorized baseline',
    unvaluedOpening?.includes('INV-VALUATION-OPENING-REQUIRED'), unvaluedOpening ?? '');
  const backdate = await refused(async () => {
    await insertMovement(
      '0192f0ee-1111-7000-8000-0000000000f7', A, HUMAN_A, COMPANY_A,
      'RECEIPT', 'fifo-backdated', '1'.repeat(64), '2026-11-13',
    );
    await db.query(
      `insert into inv.stock_movement_line
         (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
       values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-0000000000f7',1,$3,$4,1,8)`,
      [A, COMPANY_A, VALUE_ITEM, WAREHOUSE_A],
    );
    await db.exec('set constraints all immediate');
  });
  check('company/item valuation refuses effective-date backdating', backdate?.includes('INV-VALUATION-BACKDATE'), backdate ?? '');
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-000000000110', A, HUMAN_A, COMPANY_A,
    'ADJUSTMENT', 'adjust-increase', '3'.repeat(64), '2026-11-14', 'inventory count increase');
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-000000000110',1,$3,$4,2,3)`,
    [A, COMPANY_A, VALUE_ITEM_ADJUST, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-000000000111', A, HUMAN_A, COMPANY_A,
    'ADJUSTMENT', 'adjust-decrease', '4'.repeat(64), '2026-11-14', 'inventory count decrease');
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
     values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-000000000111',1,$3,$4,-1)`,
    [A, COMPANY_A, VALUE_ITEM_ADJUST, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  const adjustments = (await db.query(
    `select e.movement_type,e.value_delta,
            sum(l.debit) filter (where l.account_id=$3) inventory_debit,
            sum(l.credit) filter (where l.account_id=$3) inventory_credit,
            sum(l.credit) filter (where l.account_id=$4) gain_credit,
            sum(l.debit) filter (where l.account_id=$5) loss_debit
       from inv.valuation_event e join fin.journal_line l
         on l.tenant_id=e.tenant_id and l.entry_id=e.journal_entry_id
      where e.tenant_id=$1 and e.item_id=$2
      group by e.id,e.movement_type,e.value_delta order by e.value_delta desc`,
    [A, VALUE_ITEM_ADJUST, VALUE_ACCOUNTS[0], VALUE_ACCOUNTS[3], VALUE_ACCOUNTS[4]],
  )).rows;
  check('adjustment increase uses the gain mapping and decrease uses the loss mapping',
    adjustments.length === 2
      && adjustments[0].movement_type === 'ADJUSTMENT'
      && Number(adjustments[0].value_delta) === 6 && Number(adjustments[0].inventory_debit) === 6
      && Number(adjustments[0].gain_credit) === 6
      && Number(adjustments[1].value_delta) === -3 && Number(adjustments[1].inventory_credit) === 3
      && Number(adjustments[1].loss_debit) === 3,
    JSON.stringify(adjustments));
});

// Moving weighted average and specific identification use independent company/item pools.
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-0000000000f8', A, HUMAN_A, COMPANY_A, 'RECEIPT', 'ma-receipt-1', '8'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-0000000000f8',1,$3,$4,2,10)`,
    [A, COMPANY_A, VALUE_ITEM_MA, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-0000000000f9', A, HUMAN_A, COMPANY_A, 'RECEIPT', 'ma-receipt-2', '9'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-0000000000f9',1,$3,$4,3,20)`,
    [A, COMPANY_A, VALUE_ITEM_MA, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-0000000000fa', A, HUMAN_A, COMPANY_A, 'ISSUE', 'ma-issue', 'a'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
     values (gen_random_uuid(),$1,$2,'0192f0ee-1111-7000-8000-0000000000fa',1,$3,$4,-2)`,
    [A, COMPANY_A, VALUE_ITEM_MA, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  const averageIssue = (
    await db.query(
      `select value_delta from inv.valuation_event
        where tenant_id=$1 and item_id=$2 and movement_type='ISSUE'`,
      [A, VALUE_ITEM_MA],
    )
  ).rows[0].value_delta;
  const averageRemainder = (
    await db.query(
      `select sum(quantity_delta) quantity, sum(value_delta) value from inv.valuation_event
        where tenant_id=$1 and item_id=$2`,
      [A, VALUE_ITEM_MA],
    )
  ).rows[0];
  check('moving average values issues at the weighted carrying cost', Number(averageIssue) === -32);
  check('moving-average remaining quantity and value conserve receipt cost',
    Number(averageRemainder.quantity) === 3 && Number(averageRemainder.value) === 48);
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-0000000000fb', A, HUMAN_A, COMPANY_A, 'RECEIPT', 'specific-receipt-1', 'b'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values ('0192f0ee-1111-7000-8000-000000000201',$1,$2,'0192f0ee-1111-7000-8000-0000000000fb',1,$3,$4,4,4)`,
    [A, COMPANY_A, VALUE_ITEM_SPEC, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-0000000000fc', A, HUMAN_A, COMPANY_A, 'RECEIPT', 'specific-receipt-2', 'c'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values ('0192f0ee-1111-7000-8000-000000000202',$1,$2,'0192f0ee-1111-7000-8000-0000000000fc',1,$3,$4,3,9)`,
    [A, COMPANY_A, VALUE_ITEM_SPEC, WAREHOUSE_A],
  );
});
await asActor(A, HUMAN_A, async () => {
  const layer = (
    await db.query(
      `select id from inv.valuation_layer where tenant_id=$1 and source_line_id='0192f0ee-1111-7000-8000-000000000202'`,
      [A],
    )
  ).rows[0].id;
  await insertMovement('0192f0ee-1111-7000-8000-0000000000fd', A, HUMAN_A, COMPANY_A, 'ISSUE', 'specific-issue', 'd'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,specific_allocations)
     values ('0192f0ee-1111-7000-8000-000000000203',$1,$2,'0192f0ee-1111-7000-8000-0000000000fd',1,$3,$4,-2,$5::jsonb)`,
    [A, COMPANY_A, VALUE_ITEM_SPEC, WAREHOUSE_A, JSON.stringify([{ layer_id: layer, quantity: '2' }])],
  );
});
await asActor(A, HUMAN_A, async () => {
  const specific = (
    await db.query(
      `select e.value_delta, a.value_consumed, a.quantity_consumed
         from inv.valuation_event e join inv.valuation_allocation a
           on a.tenant_id=e.tenant_id and a.valuation_event_id=e.id
        where e.tenant_id=$1 and e.item_id=$2 and e.movement_type='ISSUE'`,
      [A, VALUE_ITEM_SPEC],
    )
  ).rows[0];
  check('specific identification consumes the explicitly selected receipt layer',
    Number(specific.value_delta) === -18 && Number(specific.value_consumed) === 18
      && Number(specific.quantity_consumed) === 2);
  const currency = (await db.query(
    `select distinct currency from inv.valuation_event where tenant_id=$1 and item_id=$2`,
    [A, VALUE_ITEM_SPEC],
  )).rows[0].currency;
  check('valuation events retain the company functional currency', currency === 'BDT', currency);
});
await asActor(A, HUMAN_A, async () => {
  const badAllocation = await refused(async () => {
    await insertMovement('0192f0ee-1111-7000-8000-0000000000fe', A, HUMAN_A, COMPANY_A,
      'ISSUE', 'specific-rollback', 'e'.repeat(64));
    await db.query(
      `insert into inv.stock_movement_line
         (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,specific_allocations)
       values ('0192f0ee-1111-7000-8000-000000000204',$1,$2,'0192f0ee-1111-7000-8000-0000000000fe',1,$3,$4,-3,$5::jsonb)`,
      [A, COMPANY_A, VALUE_ITEM_SPEC, WAREHOUSE_A, JSON.stringify([
        { layer_id: '0192f0ee-1111-7000-8000-000000000201', quantity: '1' },
        { layer_id: '0192f0ee-1111-7000-8000-000000000202', quantity: '2' },
      ])],
    );
    await db.exec('set constraints all immediate');
  });
  const untouched = (await db.query(
    `select quantity_remaining, value_remaining from inv.valuation_layer
      where tenant_id=$1 and item_id=$2 order by received_on, id`, [A, VALUE_ITEM_SPEC],
  )).rows;
  const untouchedState = untouched
    .map((row) => `${row.quantity_remaining}:${row.value_remaining}`)
    .sort()
    .join(',');
  check('failed multi-layer valuation issue rolls back earlier layer consumption',
    badAllocation?.includes('INV-VALUATION-SPECIFIC')
      && untouchedState === '1.0000:9.0000,4.0000:16.0000',
    `${badAllocation ?? 'no error'}; ${untouchedState}`);
});
await asActor(A, HUMAN_A, async () => {
  await insertMovement('0192f0ee-1111-7000-8000-000000000100', A, HUMAN_A, COMPANY_A, 'RECEIPT', 'rounding-receipt', '1'.repeat(64));
  await db.query(
    `insert into inv.stock_movement_line
       (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta,unit_cost)
     values ('0192f0ee-1111-7000-8000-000000000301',$1,$2,'0192f0ee-1111-7000-8000-000000000100',1,$3,$4,0.0003,0.5000)`,
    [A, COMPANY_A, VALUE_ITEM_ROUND, WAREHOUSE_A],
  );
});
for (const [id, key] of [
  ['0192f0ee-1111-7000-8000-000000000101', 'rounding-issue-1'],
  ['0192f0ee-1111-7000-8000-000000000102', 'rounding-issue-2'],
  ['0192f0ee-1111-7000-8000-000000000103', 'rounding-issue-3'],
]) {
  await asActor(A, HUMAN_A, async () => {
    await insertMovement(id, A, HUMAN_A, COMPANY_A, 'ISSUE', key, '2'.repeat(64));
    await db.query(
      `insert into inv.stock_movement_line
         (id,tenant_id,company_id,movement_id,line_no,item_id,warehouse_id,quantity_delta)
       values (gen_random_uuid(),$1,$2,$3,1,$4,$5,-0.0001)`,
      [A, COMPANY_A, id, VALUE_ITEM_ROUND, WAREHOUSE_A],
    );
  });
}
await asActor(A, HUMAN_A, async () => {
  const rounding = (
    await db.query(
      `select sum(quantity_delta) quantity, sum(value_delta) value
         from inv.valuation_event where tenant_id=$1 and item_id=$2`,
      [A, VALUE_ITEM_ROUND],
    )
  ).rows[0];
  check('FIFO rounding assigns the residual to the final depleted layer unit',
    Number(rounding.quantity) === 0 && Number(rounding.value) === 0);
  const layer = (
    await db.query(
      `select quantity_remaining, value_remaining from inv.valuation_layer
        where tenant_id=$1 and item_id=$2`,
      [A, VALUE_ITEM_ROUND],
    )
  ).rows[0];
  check('depleted rounded layer retains neither quantity nor value',
    Number(layer.quantity_remaining) === 0 && Number(layer.value_remaining) === 0);
});

// Tenant B sees no A inventory and cannot write an A-owned item while using B's context.
await asActor(B, HUMAN_B, async () => {
  const count = (await db.query(`select count(*)::int n from inv.stock_balance where item_id=$1`, [ITEM])).rows[0].n;
  check('tenant B cannot read tenant A stock balances', count === 0, `rows=${count}`);
  const valueCount = (
    await db.query(`select count(*)::int n from inv.valuation_event where item_id=$1`, [VALUE_ITEM])
  ).rows[0].n;
  check('tenant B cannot read tenant A valuation events', valueCount === 0, `rows=${valueCount}`);
  const error = await refused(() =>
    db.query(
      `insert into inv.stock_item (id,tenant_id,sku,description,base_uom,created_by)
       values (gen_random_uuid(),$1,'FORGED','Cross-tenant','EA',$2)`,
      [A, HUMAN_B],
    ),
  );
  check('tenant B cannot write a stock item into tenant A', error !== null, error ?? '');
});

// Without app.tenant_id the forced policies fail closed, even though rows exist.
await db.exec('begin');
await db.exec('set role app_rw');
const noTenant = (await db.query(`select count(*)::int n from inv.stock_item`)).rows[0].n;
const noTenantValue = (await db.query(`select count(*)::int n from inv.valuation_event`)).rows[0].n;
const noTenantReconcile = await refused(() =>
  db.query(`select * from inv.verify_valuation_gl($1,'2026-11-14')`, [A]),
);
check('inventory RLS fails closed without tenant context', noTenant === 0, `rows=${noTenant}`);
check('valuation RLS fails closed without tenant context', noTenantValue === 0, `rows=${noTenantValue}`);
check('valuation verifier refuses a tenant id without matching session context',
  noTenantReconcile?.includes('INV-TENANT-CONTEXT-REQUIRED'), noTenantReconcile ?? '');
await db.exec('reset role');
await db.exec('rollback');

// Corrupt using the owner, detect drift as the runtime role, then prove the protected rebuild repairs it.
await db.query(
  `update inv.stock_balance set quantity_on_hand=99 where tenant_id=$1 and item_id=$2 and warehouse_id=$3`,
  [A, ITEM, WAREHOUSE_A],
);
await asActor(A, HUMAN_A, async () => {
  const rows = (await db.query(`select * from inv.verify_stock_balance($1)`, [A])).rows;
  check('verifier exposes projected-versus-ledger corruption', rows.length === 1
    && Number(rows[0].ledger_quantity) === 7 && Number(rows[0].projected_quantity) === 99);
});
const rebuilt = (await db.query(`select inv.rebuild_stock_balance($1) as rows`, [A])).rows[0].rows;
check('operator rebuild reconstructs the balance position', Number(rebuilt) === 6, `rows=${rebuilt}`);
await asActor(A, HUMAN_A, async () => {
  const count = (await db.query(`select count(*)::int n from inv.verify_stock_balance($1)`, [A])).rows[0].n;
  check('rebuilt stock projection matches the immutable ledger', count === 0, `drift=${count}`);
});

console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
