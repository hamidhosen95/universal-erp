/**
 * E49.1-E49.3 number-sequence authority, consumer allocation, and reasoned-gap proof.
 *
 * PGlite validates canonical DDL and transaction controls, not native PostgreSQL migration or service concurrency behavior.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const tenant = '0192f0fa-2222-7000-8000-000000000001';
const owner = '0192f0fa-2222-7000-8000-000000000002';
const role = '0192f0fa-2222-7000-8000-000000000003';
const company = '0192f0fa-2222-7000-8000-000000000004';
const shortCompany = '0192f0fa-2222-7000-8000-000000000007';
const sequence = '0192f0fa-2222-7000-8000-000000000005';
const supplierSequence = '0192f0fa-2222-7000-8000-000000000006';
const otherOwner = '0192f0fa-2222-7000-8000-000000000008';
const unprivilegedUser = '0192f0fa-2222-7000-8000-000000000009';
let failures = 0;
const check = (name, ok, detail = '') => {
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  [${detail}]` : ''}`);
};
const rejected = async (fn) => {
  try {
    await fn();
    return 'no error raised';
  } catch (error) {
    return error.message.split('\n')[0];
  }
};
const db = await PGlite.create();
const readGapReport = async (tenantId) => (await db.query(
  `with summary as (
     select count(*)::int as gap_count, count(distinct company_id)::int as company_count,
            (select latest.id from fin.numbering_gap latest where latest.tenant_id=$1
             order by latest.skipped_at desc, latest.id desc limit 1) as latest_id
       from fin.numbering_gap where tenant_id=$1
   ), sample as (
     select id, company_id, document_type, sequence_value, document_no, reason, skipped_by, skipped_at
       from fin.numbering_gap where tenant_id=$1 order by skipped_at desc, id desc limit 100
   )
   select summary.gap_count, summary.company_count, summary.latest_id,
          coalesce(json_agg(to_jsonb(sample) order by sample.skipped_at desc, sample.id desc)
                   filter (where sample.id is not null), '[]'::json) as gaps
     from summary left join sample on true
    group by summary.gap_count, summary.company_count, summary.latest_id`,
  [tenantId],
)).rows[0];
for (const file of readdirSync(sqlDir).sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) {
  await db.exec(readFileSync(resolve(sqlDir, file), 'utf8'));
}
console.log('# applied canonical DDL from backend/sql');
console.log(`# engine: ${(await db.query('select version()')).rows[0].version.split(' on ')[0]}\n`);

// Simulate the initial E49.1 schema created by migration 0043_numbering, then run the 0051 repair.
// This ensures upgraded databases get nullable dimensions without losing the sequence identity.
// 0056's audit FK exists only on a fully upgraded installation, so remove and recreate that later
// migration's table around this historical repair simulation.
await db.exec('drop table fin.numbering_gap cascade');
await db.exec(`
  alter table fin.numbering_sequence drop constraint numbering_sequence_scope_uniq;
  alter table fin.numbering_sequence drop constraint numbering_sequence_pkey;
  alter table fin.numbering_sequence drop column id;
  alter table fin.numbering_sequence alter column fiscal_year_id set not null;
  alter table fin.numbering_sequence alter column branch_id set not null;
  alter table fin.numbering_sequence add constraint numbering_sequence_pkey
    primary key (tenant_id,company_id,document_type,fiscal_year_id,branch_id);
`);
await db.exec(readFileSync(resolve(sqlDir, '1286_numbering_authority.sql'), 'utf8'));
await db.exec(readFileSync(resolve(sqlDir, '1291_numbering_gaps.sql'), 'utf8'));
const repairedKey = await db.query(
  `select a.attname from pg_constraint c join unnest(c.conkey) k(attnum) on true
     join pg_attribute a on a.attrelid=c.conrelid and a.attnum=k.attnum
    where c.conrelid='fin.numbering_sequence'::regclass and c.contype='p'`,
);
check('the 0051 repair converts the nullable composite key to the surrogate id',
  repairedKey.rows.length === 1 && repairedKey.rows[0].attname === 'id', JSON.stringify(repairedKey.rows));
const recentIndexes = await db.query(
  `select indexname,indexdef from pg_indexes where schemaname='fin' and tablename='numbering_gap'`,
);
check('gap history has tenant and company indexes for descending keyset pages',
  recentIndexes.rows.some((index) => index.indexname === 'numbering_gap_tenant_recent_idx'
    && index.indexdef.includes('(tenant_id, skipped_at DESC, id DESC)')
  ) && recentIndexes.rows.some((index) => index.indexname === 'numbering_gap_company_recent_idx'
    && index.indexdef.includes('(tenant_id, company_id, skipped_at DESC, id DESC)')),
  JSON.stringify(recentIndexes.rows.map((index) => index.indexname)));

await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'numbering','Numbering tenant','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [tenant],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'owner@test.invalid','Owner','ACTIVE','HUMAN','x')`,
  [owner, tenant],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'other-owner@test.invalid','Other owner','ACTIVE','HUMAN','x')`,
  [otherOwner, tenant],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'reader@test.invalid','Reader','ACTIVE','HUMAN','x')`,
  [unprivilegedUser, tenant],
);
await db.query(
  `insert into platform.role (id,tenant_id,code,name,is_system,created_by)
   values ($1,$2,'OWNER','Owner',true,$3)`,
  [role, tenant, owner],
);
await db.query(
  `insert into platform.role_permission (tenant_id,role_id,permission_code)
   values ($1,$2,'platform.organisation.manage'),($1,$2,'finance.numbering.manage')`,
  [tenant, role],
);
await db.query(
  `insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3),($1,$4,$3)`,
  [tenant, owner, role, otherOwner],
);
await db.query(
  `select set_config('app.tenant_id',$1,false),set_config('app.actor_id',$2,false),set_config('app.actor_type','HUMAN',false)`,
  [tenant, owner],
);
await db.query(
  `insert into platform.organisation_unit (id,tenant_id,unit_type,code,company_confirmation,created_by)
   values ($1,$2,'COMPANY','CO-1','PROVISIONAL',$3),
          ($4,$2,'COMPANY','CO-2','PROVISIONAL',$3)`,
  [company, tenant, owner, shortCompany],
);
await db.exec('set role app_rw');

const inserted = await db.query(
  `insert into fin.numbering_sequence
     (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
   values ($1,$2,$3,'PURCHASE_ORDER','PO-',6,'NEVER','CONTROLLED',$4)
   returning id, fiscal_year_id, branch_id, next_value`,
  [sequence, tenant, company, owner],
);
check(
  'a company series may omit optional fiscal-year and branch dimensions',
  inserted.rows[0].id === sequence && inserted.rows[0].fiscal_year_id === null && inserted.rows[0].branch_id === null,
  JSON.stringify(inserted.rows[0]),
);

const duplicate = await rejected(() =>
  db.query(
    `insert into fin.numbering_sequence
       (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
     values (gen_random_uuid(),$1,$2,'PURCHASE_ORDER','OTHER-',6,'NEVER','CONTROLLED',$3)`,
    [tenant, company, owner],
  ),
);
check('NULL scope dimensions still have a tenant/company/document-type uniqueness constraint',
  duplicate.includes('numbering_sequence_scope_uniq'), duplicate);

const statutory = await rejected(() =>
  db.query(
    `insert into fin.numbering_sequence
       (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
     values (gen_random_uuid(),$1,$2,'SALES_INVOICE','INV-',6,'NEVER','CONTROLLED',$3)`,
    [tenant, company, owner],
  ),
);
check('statutory sequence declaration fails closed pending qualified review',
  statutory.includes('FIN-NUMBERING-REVIEW-REQUIRED'), statutory);

const directUpdate = await rejected(() =>
  db.query(`update fin.numbering_sequence set next_value=999 where id=$1`, [sequence]),
);
check('app_rw cannot directly alter the number counter', directUpdate.includes('permission denied'), directUpdate);

await db.query(
  `select fin.update_document_number_shape($1,$2,'PURCHASE_ORDER','PO-NEW-',8::smallint,1)`,
  [tenant, company],
);
const changed = (await db.query(`select prefix,padding,version from fin.numbering_sequence where id=$1`, [sequence])).rows[0];
check('pre-use shape updates run through the audited, optimistic helper',
  changed.prefix === 'PO-NEW-' && changed.padding === 8 && Number(changed.version) === 2,
  JSON.stringify(changed),
);

const allocationBeforeConsumer = await rejected(() =>
  db.query(`select fin.allocate_document_number($1,$2,'PURCHASE_ORDER',null)`, [tenant, company]),
);
check('E49.1 kept allocation unavailable to app_rw until a consumer is installed',
  allocationBeforeConsumer.includes('permission denied for function allocate_document_number'), allocationBeforeConsumer);

await db.exec('reset role');
await db.exec(readFileSync(resolve(sqlDir, '1287_numbering_allocation.sql'), 'utf8'));
await db.exec('set role app_rw');
await db.query(
  `insert into fin.numbering_sequence
     (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
   values ($1,$2,$3,'SUPPLIER_BILL','BILL-',6,'NEVER','FREE',$4)`,
  [supplierSequence, tenant, company, owner],
);
const unsupportedAllocation = await rejected(() =>
  db.query(`select fin.allocate_document_number($1,$2,'PURCHASE_ORDER',null)`, [tenant, company]),
);
check('the E49.2 allocator rejects document types without a wired lifecycle',
  unsupportedAllocation.includes('FIN-NUMBERING-INVALID'), unsupportedAllocation);

await db.exec('begin');
const rolledBackNumber = (await db.query(
  `select fin.allocate_document_number($1,$2,'SUPPLIER_BILL',null) as document_no`, [tenant, company],
)).rows[0].document_no;
await db.exec('rollback');
const firstNumber = (await db.query(
  `select fin.allocate_document_number($1,$2,'SUPPLIER_BILL',null) as document_no`, [tenant, company],
)).rows[0].document_no;
const secondNumber = (await db.query(
  `select fin.allocate_document_number($1,$2,'SUPPLIER_BILL',null) as document_no`, [tenant, company],
)).rows[0].document_no;
check('AP allocation is transactional, prefixed, and sequential after rollback',
  rolledBackNumber === 'BILL-000001' && firstNumber === 'BILL-000001' && secondNumber === 'BILL-000002',
  JSON.stringify({ rolledBackNumber, firstNumber, secondNumber }));
await db.exec('reset role');
await db.exec(readFileSync(resolve(sqlDir, '1289_numbering_goods_receipt.sql'), 'utf8'));
await db.exec('set role app_rw');
await db.query(
  `insert into fin.numbering_sequence
     (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
   values (gen_random_uuid(),$1,$2,'GOODS_RECEIPT','GR-',6,'NEVER','CONTROLLED',$3)`,
  [tenant, company, owner],
);
await db.exec('begin');
const rolledBackReceipt = (await db.query(
  `select fin.allocate_document_number($1,$2,'GOODS_RECEIPT',null) as document_no`, [tenant, company],
)).rows[0].document_no;
await db.exec('rollback');
const firstReceipt = (await db.query(
  `select fin.allocate_document_number($1,$2,'GOODS_RECEIPT',null) as document_no`, [tenant, company],
)).rows[0].document_no;
const secondReceipt = (await db.query(
  `select fin.allocate_document_number($1,$2,'GOODS_RECEIPT',null) as document_no`, [tenant, company],
)).rows[0].document_no;
check('company receipt allocation is transactional, prefixed, and sequential after rollback',
  rolledBackReceipt === 'GR-000001' && firstReceipt === 'GR-000001' && secondReceipt === 'GR-000002',
  JSON.stringify({ rolledBackReceipt, firstReceipt, secondReceipt }));

await db.exec('reset role');
await db.exec(readFileSync(resolve(sqlDir, '1290_numbering_purchase_order.sql'), 'utf8'));
await db.exec('set role app_rw');
const firstPo = (await db.query(
  `select fin.allocate_document_number($1,$2,'PURCHASE_ORDER',null) as document_no`, [tenant, company],
)).rows[0].document_no;
check('company PO allocation is enabled only in the release-consumer SQL',
  firstPo === 'PO-NEW-00000001', firstPo);
const emptyGapReport = await readGapReport(tenant);
check('an empty gap report has a null latest key and an empty sample',
  emptyGapReport.gap_count === 0 && emptyGapReport.company_count === 0
    && emptyGapReport.latest_id === null && emptyGapReport.gaps.length === 0,
  JSON.stringify(emptyGapReport));

const intentionalGap = (await db.query(
  `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',2,'Supplier requested a revised order')`,
  [tenant, company],
)).rows[0];
const storedGap = (await db.query(
  `select sequence_value,document_no,reason,skipped_by from fin.numbering_gap where id=$1`,
  [intentionalGap.gap_id],
)).rows[0];
check('a controlled skip advances one number and persists its reason and actor',
  intentionalGap.document_no === 'PO-NEW-00000002' && Number(storedGap.sequence_value) === 2
    && storedGap.document_no === intentionalGap.document_no
    && storedGap.reason === 'Supplier requested a revised order' && storedGap.skipped_by === owner,
  JSON.stringify({ intentionalGap, storedGap }));

const reported = await readGapReport(tenant);
check('the single-snapshot gap report returns matching summary, newest key, and private gap sample',
  reported.gap_count === 1 && reported.company_count === 1
    && reported.latest_id === intentionalGap.gap_id
    && reported.gaps[0].reason === 'Supplier requested a revised order',
  JSON.stringify(reported));

const replayedGap = (await db.query(
  `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',2,'Supplier requested a revised order')`,
  [tenant, company],
)).rows[0];
const gapRowsAfterReplay = await db.query(
  `select count(*)::int as count from fin.numbering_gap where sequence_id=$1 and sequence_value=2`,
  [sequence],
);
check('an exact retry of a gap skip returns the original immutable record without adding history',
  replayedGap.is_replay === true && replayedGap.gap_id === intentionalGap.gap_id
    && gapRowsAfterReplay.rows[0].count === 1,
  JSON.stringify({ replayedGap, gapRows: gapRowsAfterReplay.rows[0].count }));
await db.query(`select set_config('app.actor_id',$1,false)`, [otherOwner]);
const otherActorReplay = await rejected(() =>
  db.query(
    `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',2,'Supplier requested a revised order')`,
    [tenant, company],
  ),
);
check('a different human cannot replay another actor\'s gap-skip request',
  otherActorReplay.includes('FIN-NUMBERING-CONFLICT'), otherActorReplay);
await db.query(`select set_config('app.actor_id',$1,false)`, [owner]);
const staleGapSkip = await rejected(() =>
  db.query(
    `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',2,'Changed gap explanation after retry')`,
    [tenant, company],
  ),
);
check('reusing a skipped counter with a changed reason conflicts',
  staleGapSkip.includes('FIN-NUMBERING-CONFLICT'), staleGapSkip);
const afterGapNumber = (await db.query(
  `select fin.allocate_document_number($1,$2,'PURCHASE_ORDER',null) as document_no`, [tenant, company],
)).rows[0].document_no;
check('the next PO allocation skips the explicitly recorded gap without reusing its number',
  afterGapNumber === 'PO-NEW-00000003', afterGapNumber);
const freePolicyGap = (await db.query(
  `select * from fin.skip_document_number($1,$2,'SUPPLIER_BILL',3,'Supplier requested a free-policy skip')`,
  [tenant, company],
)).rows[0];
const freeReplay = (await db.query(
  `select * from fin.skip_document_number($1,$2,'SUPPLIER_BILL',3,'Supplier requested a free-policy skip')`,
  [tenant, company],
)).rows[0];
const changedFreeReplay = await rejected(() =>
  db.query(
    `select * from fin.skip_document_number($1,$2,'SUPPLIER_BILL',3,'Changed free-policy reason')`,
    [tenant, company],
  ),
);
const freeGapRows = (await db.query(
  `select count(*)::int as count from fin.numbering_gap
   where company_id=$1 and document_type='SUPPLIER_BILL' and sequence_value=3`,
  [company],
)).rows[0].count;
const nextBillAfterFreeSkip = (await db.query(
  `select fin.allocate_document_number($1,$2,'SUPPLIER_BILL',null) as document_no`, [tenant, company],
)).rows[0].document_no;
const storedFreeGap = (await db.query(
  `select reason,skipped_by,sequence_value from fin.numbering_gap where id=$1`, [freePolicyGap.gap_id],
)).rows[0];
check('FREE supplier-bill skip replay is idempotent and preserves actor, reason, and counter',
  freePolicyGap.is_replay === false && freeReplay.is_replay === true
    && freeReplay.gap_id === freePolicyGap.gap_id
    && changedFreeReplay.includes('FIN-NUMBERING-CONFLICT') && freeGapRows === 1
    && storedFreeGap.reason === 'Supplier requested a free-policy skip'
    && storedFreeGap.skipped_by === owner && Number(storedFreeGap.sequence_value) === 3
    && nextBillAfterFreeSkip === 'BILL-000004',
  JSON.stringify({ freePolicyGap, freeReplay, changedFreeReplay, freeGapRows, storedFreeGap, nextBillAfterFreeSkip }));

for (let expected = 4; expected < 104; expected += 1) {
  await db.query(
    `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',$3,'Bulk report sample coverage')`,
    [tenant, company, expected],
  );
}
const largeGapReport = await readGapReport(tenant);
check('gap reports cap samples at 100 while retaining the full summary count',
  largeGapReport.gap_count === 102 && largeGapReport.gaps.length === 100
    && largeGapReport.gap_count > largeGapReport.gaps.length,
  JSON.stringify({ gapCount: largeGapReport.gap_count, sampleCount: largeGapReport.gaps.length }));
const firstGapPage = await db.query(
  `select id, skipped_at from fin.numbering_gap where tenant_id=$1 and company_id=$2
   order by skipped_at desc, id desc limit 25`,
  [tenant, company],
);
const cursor = firstGapPage.rows.at(-1);
const nextGapPage = await db.query(
  `select id, skipped_at from fin.numbering_gap where tenant_id=$1 and company_id=$2
   and (skipped_at,id) < ($3,$4) order by skipped_at desc,id desc limit 25`,
  [tenant, company, cursor.skipped_at, cursor.id],
);
const firstPageIds = new Set(firstGapPage.rows.map((row) => row.id));
check('keyset-paginated gap-history pages are ordered and non-overlapping',
  firstGapPage.rows.length === 25 && nextGapPage.rows.length === 25
    && nextGapPage.rows.every((row) => !firstPageIds.has(row.id)),
  JSON.stringify({ firstPage: firstGapPage.rows.length, nextPage: nextGapPage.rows.length }));
await db.query(
  `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',104,'New gap after cursor page')`,
  [tenant, company],
);
const nextGapPageAfterInsert = await db.query(
  `select id, skipped_at from fin.numbering_gap where tenant_id=$1 and company_id=$2
   and (skipped_at,id) < ($3,$4) order by skipped_at desc,id desc limit 25`,
  [tenant, company, cursor.skipped_at, cursor.id],
);
check('a new newest gap does not shift an already-started cursor page',
  JSON.stringify(nextGapPageAfterInsert.rows.map((row) => row.id))
    === JSON.stringify(nextGapPage.rows.map((row) => row.id)),
  JSON.stringify({ pageCount: nextGapPageAfterInsert.rows.length }));
const outOfCompanyCursor = await db.query(
  `select skipped_at,id from fin.numbering_gap
   where tenant_id=$1 and id=$2 and company_id=$3`,
  [tenant, intentionalGap.gap_id, shortCompany],
);
check('a gap cursor from one company is not usable in another company scope',
  outOfCompanyCursor.rows.length === 0, JSON.stringify(outOfCompanyCursor.rows));
await db.query(`select set_config('app.actor_id',$1,false)`, [unprivilegedUser]);
const unauthorizedSkip = await rejected(() =>
  db.query(
    `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',105,'Unauthorized numbering skip attempt')`,
    [tenant, company],
  ),
);
const counterAfterUnauthorizedSkip = (await db.query(
  `select next_value from fin.numbering_sequence where id=$1`, [sequence],
)).rows[0].next_value;
const gapCountAfterUnauthorizedSkip = (await db.query(
  `select count(*)::int as count from fin.numbering_gap where tenant_id=$1`, [tenant],
)).rows[0].count;
check('a human without numbering-manage cannot skip or move the counter',
  unauthorizedSkip.includes('ORG-ACTOR-INVALID')
    && Number(counterAfterUnauthorizedSkip) === 105 && gapCountAfterUnauthorizedSkip === 103,
  JSON.stringify({ unauthorizedSkip, nextValue: counterAfterUnauthorizedSkip, gaps: gapCountAfterUnauthorizedSkip }));
await db.query(`select set_config('app.actor_id',$1,false)`, [owner]);

const reportAction = (await db.query(
  `select platform.is_known_job_action('GAP_REPORT') as known,
          platform.is_known_job_action('UNIMPLEMENTED_ACTION') as unknown`,
)).rows[0];
check('GAP_REPORT is registered as a closed job action',
  reportAction.known === true && reportAction.unknown === false, JSON.stringify(reportAction));
const rawGapInsert = await rejected(() =>
  db.query(
    `insert into fin.numbering_gap (id,tenant_id,sequence_id,company_id,document_type,sequence_value,document_no,reason,skipped_by)
     values (gen_random_uuid(),$1,$2,$3,'PURCHASE_ORDER',4,'PO-NEW-00000004','direct insert is forbidden',$4)`,
    [tenant, sequence, company, owner],
  ),
);
check('app_rw cannot forge a numbering-gap audit record', rawGapInsert.includes('permission denied'), rawGapInsert);
const rawGapUpdate = await rejected(() =>
  db.query(
    `update fin.numbering_gap set reason='rewritten by app_rw' where id=$1`,
    [intentionalGap.gap_id],
  ),
);
check('app_rw cannot rewrite numbering-gap audit history', rawGapUpdate.includes('permission denied'), rawGapUpdate);
const rawGapDelete = await rejected(() =>
  db.query(`delete from fin.numbering_gap where id=$1`, [intentionalGap.gap_id]),
);
check('app_rw cannot delete immutable numbering-gap history', rawGapDelete.includes('permission denied'), rawGapDelete);
await db.query(`select set_config('app.tenant_id',$1,false)`, ['0192f0fa-2222-7000-8000-000000000009']);
const hiddenGap = (await db.query(`select count(*) as count from fin.numbering_gap where id=$1`, [intentionalGap.gap_id])).rows[0];
check('a different tenant cannot read the gap history', Number(hiddenGap.count) === 0, JSON.stringify(hiddenGap));
await db.query(`select set_config('app.tenant_id',$1,false)`, [tenant]);

const shortGapSequence = (await db.query(
  `insert into fin.numbering_sequence
     (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
   values (gen_random_uuid(),$1,$2,'PURCHASE_ORDER','G-',1,'NEVER','CONTROLLED',$3)
   returning id`,
  [tenant, shortCompany, owner],
)).rows[0].id;
const successfulGapValues = [];
for (let expected = 1; expected <= 9; expected += 1) {
  const skipped = (await db.query(
    `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',$3,'Document copy was rejected')`,
    [tenant, shortCompany, expected],
  )).rows[0];
  successfulGapValues.push(Number(skipped.sequence_value));
}
const exhaustedGapSkip = await rejected(() =>
  db.query(
    `select * from fin.skip_document_number($1,$2,'PURCHASE_ORDER',10,'Document copy was rejected')`,
    [tenant, shortCompany],
  ),
);
const shortGapState = await db.query(
  `select s.next_value, count(g.id)::int as gaps from fin.numbering_sequence s
   left join fin.numbering_gap g on g.sequence_id=s.id where s.id=$1 group by s.next_value`,
  [shortGapSequence],
);
check('gap skip refuses padding exhaustion without consuming an unrenderable value',
  successfulGapValues.join(',') === '1,2,3,4,5,6,7,8,9'
    && exhaustedGapSkip.includes('FIN-NUMBERING-EXHAUSTED')
    && Number(shortGapState.rows[0].next_value) === 10 && shortGapState.rows[0].gaps === 9,
  JSON.stringify({ values: successfulGapValues, error: exhaustedGapSkip, ...shortGapState.rows[0] }));

await db.query(
  `insert into fin.numbering_sequence
     (id,tenant_id,company_id,document_type,padding,reset_rule,gap_policy,created_by)
   values (gen_random_uuid(),$1,$2,'SUPPLIER_BILL',1,'NEVER','FREE',$3)`,
  [tenant, shortCompany, owner],
);
const shortOutputs = [];
for (let index = 0; index < 9; index += 1) {
  shortOutputs.push((await db.query(
    `select fin.allocate_document_number($1,$2,'SUPPLIER_BILL',null) as document_no`,
    [tenant, shortCompany],
  )).rows[0].document_no);
}
const exhausted = await rejected(() =>
  db.query(`select fin.allocate_document_number($1,$2,'SUPPLIER_BILL',null)`, [tenant, shortCompany]),
);
check('a sequence refuses exhaustion instead of truncating and reissuing an existing number',
  shortOutputs.join(',') === '1,2,3,4,5,6,7,8,9' && exhausted.includes('FIN-NUMBERING-EXHAUSTED'),
  `${shortOutputs.join(',')} / ${exhausted}`);

const overlongShape = await rejected(() =>
  db.query(
    `insert into fin.numbering_sequence
       (id,tenant_id,company_id,document_type,prefix,padding,reset_rule,gap_policy,created_by)
     values (gen_random_uuid(),$1,$2,'GOODS_RECEIPT','AAAAAAAAAAAAAAAAAAAAAAAA',18,'NEVER','CONTROLLED',$3)`,
    [tenant, shortCompany, owner],
  ),
);
check('a declared number shape cannot exceed document_no capacity',
  overlongShape.includes('prefix and padding exceed the maximum 40-character document number'), overlongShape);

await db.exec('reset role');
await db.exec(readFileSync(resolve(sqlDir, '1291_numbering_gaps.sql'), 'utf8'));
const retainedGaps = await db.query(
  `select count(*)::int as count from fin.numbering_gap where tenant_id=$1`,
  [tenant],
);
check('reapplying the gap-history DDL preserves existing immutable records', retainedGaps.rows[0].count === 112,
  JSON.stringify(retainedGaps.rows[0]));
const table = await db.query(
  `select a.attnotnull from pg_attribute a
    where a.attrelid='fin.numbering_sequence'::regclass and a.attname='fiscal_year_id'`,
);
check('fiscal-year scope is nullable in the canonical schema', table.rows[0].attnotnull === false);

if (failures) {
  console.error(`\nRESULT: FAIL (${failures} failed)`);
  process.exitCode = 1;
} else {
  console.log('\nRESULT: PASS (sequence scope, authority, and pre-use shape controls hold)');
}
await db.close();
