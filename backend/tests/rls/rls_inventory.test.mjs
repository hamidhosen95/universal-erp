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
const WAREHOUSE_A = '0192f0ee-1111-7000-8000-0000000000e1';
const WAREHOUSE_B = '0192f0ee-1111-7000-8000-0000000000e2';
const RECEIPT = '0192f0ee-1111-7000-8000-0000000000f1';
const ISSUE = '0192f0ee-1111-7000-8000-0000000000f2';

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
  'inventory.stock.read',
  'inventory.item.manage',
  'inventory.warehouse.manage',
  'inventory.movement.receive',
  'inventory.movement.issue',
  'inventory.movement.transfer',
  'inventory.movement.adjust',
  'inventory.balance.verify',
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
check('every inventory table has RLS enabled and forced', permissionCatalog.length === 6 && permissionCatalog.every(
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

const insertMovement = async (id, tenant, actor, company, kind, key, fingerprint) =>
  db.query(
    `insert into inv.stock_movement
       (id,tenant_id,company_id,movement_type,movement_on,idempotency_key,request_fingerprint,created_by,posted_by)
     values ($1,$2,$3,$4,'2026-11-14',$5,$6,$7,$7)`,
    [id, tenant, company, kind, key, fingerprint, actor],
  );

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

// Tenant B sees no A inventory and cannot write an A-owned item while using B's context.
await asActor(B, HUMAN_B, async () => {
  const count = (await db.query(`select count(*)::int n from inv.stock_balance where item_id=$1`, [ITEM])).rows[0].n;
  check('tenant B cannot read tenant A stock balances', count === 0, `rows=${count}`);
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
check('inventory RLS fails closed without tenant context', noTenant === 0, `rows=${noTenant}`);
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
check('operator rebuild reconstructs the balance position', Number(rebuilt) === 1, `rows=${rebuilt}`);
await asActor(A, HUMAN_A, async () => {
  const count = (await db.query(`select count(*)::int n from inv.verify_stock_balance($1)`, [A])).rows[0].n;
  check('rebuilt stock projection matches the immutable ledger', count === 0, `drift=${count}`);
});

console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
