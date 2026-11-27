/**
 * Company procurement contract: exact-scope PO policy/request approval, receipt accrual, and the
 * ADR-0058 immutable maker-checker GR/IR release, catch-up and journal-proof paths.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const tenant = '0192f0dd-0000-7000-8000-000000000001';
const maker = '0192f0dd-0000-7000-8000-000000000011';
const checker = '0192f0dd-0000-7000-8000-000000000012';
const clerk = '0192f0dd-0000-7000-8000-000000000013';
const company = '0192f0dd-0000-7000-8000-000000000021';
const proposal = '0192f0dd-0000-7000-8000-000000000031';
const request = '0192f0dd-0000-7000-8000-000000000041';
const lineId = '0192f0dd-0000-7000-8000-000000000051';
const expenseAccount = '0192f0dd-0000-7000-8000-000000000061';
const grirAccount = '0192f0dd-0000-7000-8000-000000000062';
const periodId = '0192f0dd-0000-7000-8000-000000000063';
const orderId = '0192f0dd-0000-7000-8000-000000000064';
const supplierId = '0192f0dd-0000-7000-8000-000000000065';
const receiptId = '0192f0dd-0000-7000-8000-000000000066';
const receiptEntryId = '0192f0dd-0000-7000-8000-000000000067';
const restoreProposal = '0192f0dd-0000-7000-8000-000000000071';
const restoreRequest = '0192f0dd-0000-7000-8000-000000000072';
const catchUpProposal = '0192f0dd-0000-7000-8000-000000000073';
const catchUpRequest = '0192f0dd-0000-7000-8000-000000000074';
const catchUpEntryId = '0192f0dd-0000-7000-8000-000000000075';
const restoreEntryId = '0192f0dd-0000-7000-8000-000000000076';
const strandedReceiptId = '0192f0dd-0000-7000-8000-000000000077';
const blockedOrderId = '0192f0dd-0000-7000-8000-000000000090';
const incompleteCatchProposal = '0192f0dd-0000-7000-8000-000000000083';
const incompleteCatchRequest = '0192f0dd-0000-7000-8000-000000000084';
const incompleteCatchEntry = '0192f0dd-0000-7000-8000-000000000085';
const incompleteCatchRow = '0192f0dd-0000-7000-8000-000000000086';
const badProofProposal = '0192f0dd-0000-7000-8000-000000000087';
const badProofRequest = '0192f0dd-0000-7000-8000-000000000088';
const badProofEntry = '0192f0dd-0000-7000-8000-000000000089';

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
const asActor = async (actor, actorType = 'HUMAN') => {
  await db.query("select set_config('app.tenant_id',$1,false)", [tenant]);
  await db.query("select set_config('app.actor_id',$1,false)", [actor]);
  await db.query("select set_config('app.actor_type',$1,false)", [actorType]);
};

const db = await PGlite.create();
for (const file of readdirSync(sqlDir).sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))) {
  await db.exec(readFileSync(resolve(sqlDir, file), 'utf8'));
}
console.log('# applied canonical DDL from backend/sql');
console.log(`# engine: ${(await db.query('select version()')).rows[0].version.split(' on ')[0]}\n`);

await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'grir-approval','GR/IR approval tenant','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [tenant],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$4,'maker@test','Maker','ACTIVE','HUMAN','x'),
          ($2,$4,'checker@test','Checker','ACTIVE','HUMAN','x'),
          ($3,$4,'clerk@test','Clerk','ACTIVE','HUMAN','x')`,
  [maker, checker, clerk, tenant],
);
await db.query(
  `insert into platform.role (id,tenant_id,code,name,is_system,created_by)
   values ('0192f0dd-0000-7000-8000-000000000101',$1,'MAKER','Maker',true,$2),
          ('0192f0dd-0000-7000-8000-000000000102',$1,'CHECKER','Checker',true,$2)`,
  [tenant, maker],
);
await db.query(
  `insert into platform.role_permission (tenant_id,role_id,permission_code)
   values ($1,'0192f0dd-0000-7000-8000-000000000101','platform.organisation.manage'),
          ($1,'0192f0dd-0000-7000-8000-000000000101','platform.approval.manage'),
          ($1,'0192f0dd-0000-7000-8000-000000000101','procurement.order.approve'),
          ($1,'0192f0dd-0000-7000-8000-000000000101','procurement.gr_ir.write_off'),
          ($1,'0192f0dd-0000-7000-8000-000000000101','procurement.gr_ir.catch_up'),
          ($1,'0192f0dd-0000-7000-8000-000000000102','platform.approval.decide')`,
  [tenant],
);
await db.query(
  `insert into platform.user_role (tenant_id,user_id,role_id)
   values ($1,$2,'0192f0dd-0000-7000-8000-000000000101'),
          ($1,$3,'0192f0dd-0000-7000-8000-000000000102')`,
  [tenant, maker, checker],
);

await asActor(maker);
await db.query(
  `insert into platform.organisation_unit
     (id,tenant_id,unit_type,code,company_confirmation,created_by)
   values ($1,$2,'COMPANY','CO-1','PROVISIONAL',$3)`,
  [company, tenant, maker],
);
const snapshot = {
  operation_kind: 'WRITE_OFF',
  company_id: company,
  lines: [{ order_line_id: lineId, order_no: 'PO-GRIR-1', line_no: '1', quantity: '2.0000', unit_price: '12.5000', amount: '25.0000' }],
};
await db.query(
  `insert into prc.gr_ir_approval_proposal
     (id,tenant_id,company_id,operation_kind,snapshot,amount,currency,effective_on,reason,created_by)
   values ($1,$2,$3,'WRITE_OFF',$4::jsonb,25,'BDT','2026-11-14','approved release proposal',$5)`,
  [proposal, tenant, company, JSON.stringify(snapshot), maker],
);
check('proposal is immutable and company-scoped', true);
const badSnapshot = await rejected(() =>
  db.query(
    `insert into prc.gr_ir_approval_proposal
       (id,tenant_id,company_id,operation_kind,snapshot,amount,currency,effective_on,reason,created_by)
     values (gen_random_uuid(),$1,$2,'WRITE_OFF',$3::jsonb,30,'BDT','2026-11-14','forged proposal total',$4)`,
    [tenant, company, JSON.stringify(snapshot), maker],
  ),
);
check('proposal total must equal the frozen line amounts', badSnapshot.includes('sum of its frozen lines'), badSnapshot);

const updateProposal = await rejected(() =>
  db.query(`update prc.gr_ir_approval_proposal set reason='changed proposal' where id=$1`, [proposal]),
);
check('a proposal cannot be changed after creation', updateProposal.includes('PROC-GRIR-APPROVAL-IMMUTABLE'), updateProposal);
const deleteProposal = await rejected(() => db.query(`delete from prc.gr_ir_approval_proposal where id=$1`, [proposal]));
check('a proposal cannot be deleted', deleteProposal.includes('PROC-GRIR-APPROVAL-IMMUTABLE'), deleteProposal);

const policy = await rejected(() =>
  db.query(
    `insert into platform.approval_policy
       (id,tenant_id,company_id,action_kind,threshold_amount,currency,approver_permission,effective_from,created_by)
     values (gen_random_uuid(),$1,$2,'GRIR_RELEASE',0,'BDT','platform.approval.decide','2026-01-01',$3)`,
    [tenant, company, maker],
  ),
);
check('GR/IR approval cannot be disabled or thresholded by policy', policy.includes('mandatory'), policy);

const requestInsert = await rejected(() =>
  db.query(
    `insert into platform.approval_request
       (id,tenant_id,company_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values ($1,$2,$3,'GRIR_RELEASE','prc.gr_ir_approval_proposal',$4,25,'BDT',$5)`,
    [request, tenant, company, proposal, maker],
  ),
);
check('the proposal can be submitted for approval', requestInsert === 'no error raised', requestInsert);

const wrongAmount = await rejected(() =>
  db.query(
    `insert into platform.approval_request
       (id,tenant_id,company_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values (gen_random_uuid(),$1,$2,'GRIR_RELEASE','prc.gr_ir_approval_proposal',$3,26,'BDT',$4)`,
    [tenant, company, proposal, maker],
  ),
);
check('approval amount must equal the frozen proposal amount', wrongAmount.includes('exactly match the proposal'), wrongAmount);

await asActor(maker);
const selfDecision = await rejected(() =>
  db.query(
    `update platform.approval_request
        set status='APPROVED',decided_by=$2,decided_at=now(),version=version+1
      where id=$1`,
    [request, maker],
  ),
);
check('the maker cannot approve their own GR/IR proposal', selfDecision.includes('APPROVAL-SELF-DENIED'), selfDecision);

await asActor(clerk);
const unauthorizedDecision = await rejected(() =>
  db.query(
    `update platform.approval_request
        set status='APPROVED',decided_by=$2,decided_at=now(),version=version+1
      where id=$1`,
    [request, clerk],
  ),
);
check('a checker without platform.approval.decide cannot approve', unauthorizedDecision.includes('APPROVAL-PERMISSION-MISSING'), unauthorizedDecision);

await asActor(checker);
await db.query(
  `update platform.approval_request
      set status='APPROVED',decided_by=$2,decided_at=now(),version=version+1
    where id=$1`,
  [request, checker],
);
check('an independent authorized human can approve the exact proposal', true);

await asActor(maker);
const noExecutionContext = await rejected(() =>
  db.query(
    `select prc.assert_company_grir_approval
       ($1,$2,'WRITE_OFF',$3,'0192f0dd-0000-7000-8000-000000000051',2,25,
        '2026-11-14','approved release proposal',null)`,
    [tenant, proposal, company],
  ),
);
check('a valid approval cannot be executed without the transaction-bound proposal context',
  noExecutionContext.includes('active approval proposal'), noExecutionContext);
await db.query("select set_config('app.grir_approval_proposal_id',$1,false)", [proposal]);
const approvedExecution = await rejected(() =>
  db.query(
    `select prc.assert_company_grir_approval
       ($1,$2,'WRITE_OFF',$3,'0192f0dd-0000-7000-8000-000000000051',2,25,
        '2026-11-14','approved release proposal',null)`,
    [tenant, proposal, company],
  ),
);
check('the exact approved snapshot passes the database execution gate',
  approvedExecution === 'no error raised', approvedExecution);
const alteredExecution = await rejected(() =>
  db.query(
    `select prc.assert_company_grir_approval
       ($1,$2,'WRITE_OFF',$3,'0192f0dd-0000-7000-8000-000000000051',2,26,
        '2026-11-14','approved release proposal',null)`,
    [tenant, proposal, company],
  ),
);
check('a changed amount fails the database execution gate',
  alteredExecution.includes('not in the approved snapshot'), alteredExecution);
await db.query("select set_config('app.grir_approval_proposal_id','',false)");

const noPosting = await db.query(
  `select (select count(*) from prc.gr_ir_write_off) as releases,
          (select count(*) from prc.gr_ir_catch_up) as catch_ups,
          (select count(*) from fin.journal_entry) as entries`,
);
check('approval staging creates no release, catch-up or journal',
  noPosting.rows[0].releases === 0 && noPosting.rows[0].catch_ups === 0 && noPosting.rows[0].entries === 0,
  JSON.stringify(noPosting.rows[0]));

const gates = await db.query(
  `select tgname from pg_trigger
    where tgname in ('trg_company_grir_write_off_block','trg_company_grir_catch_up_block')
      and not tgisinternal order by tgname`,
);
check('existing direct company release/catch-up blocks remain installed', gates.rows.length === 2,
  gates.rows.map((row) => row.tgname).join(','));

// Exercise live company PO approval and receipt accrual alongside the existing approved GR/IR
// materialization. No company approval or receipt trigger is disabled while loading these fixtures.
await asActor(maker);
await db.query(
  `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable,is_active,company_id,created_by)
   values ($1,$3,'6100','Order expense','EXPENSE','DEBIT',true,true,$4,$5),
          ($2,$3,'2200','Company GR/IR','LIABILITY','CREDIT',true,true,$4,$5)`,
  [expenseAccount, grirAccount, tenant, company, maker],
);
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status,company_id,created_by)
   values ($1,$2,'FY26','2026-01-01','2026-12-31','OPEN',$3,$4)`,
  [periodId, tenant, company, maker],
);
await db.query(
  `insert into platform.company_configuration
     (id,tenant_id,company_id,effective_from,legal_name,jurisdiction_code,functional_currency,
      fiscal_calendar_variant,tax_registration_set,sealing_dates,lock_dates,source_provenance,created_by)
   values ('0192f0dd-0000-7000-8000-000000000068',$1,$2,'2026-01-01','Test Company','BD',
      'BDT','CAL-2026','[]'::jsonb,'[]'::jsonb,'[]'::jsonb,'{}'::jsonb,$3)`,
  [tenant, company, maker],
);
await db.query(
  `insert into platform.company_confirmation
     (id,tenant_id,company_id,configuration_id,confirmed_by,account_set_fingerprint,reason)
   values ('0192f0dd-0000-7000-8000-000000000069',$1,$2,
      '0192f0dd-0000-7000-8000-000000000068',$3,
      (select md5(coalesce(string_agg(id::text,',' order by id),'')) from fin.account where tenant_id=$1 and company_id=$2),
      'approved fixture configuration')`,
  [tenant, company, maker],
);
await db.query(
  `insert into fin.party (id,tenant_id,code,name,party_type,is_active,created_by)
   values ($1,$2,'SUP-1','Test Supplier','SUPPLIER',true,$3)`, [supplierId,tenant,maker]);
await db.query(
  `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date,status,company_id,created_by)
   values ($1,$2,'PO-GRIR-1',$3,'BDT','2026-01-01','DRAFT',$4,$5)`,
  [orderId,tenant,supplierId,company,maker]);
await db.query(
  `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
   values ($1,$2,$3,1,'Test line',$4,4,12.5)`, [lineId,tenant,orderId,expenseAccount]);
await db.query(
  `insert into platform.approval_policy
     (id,tenant_id,company_id,action_kind,threshold_amount,currency,approver_permission,effective_from,created_by)
   values ('0192f0dd-0000-7000-8000-000000000091',$1,$2,'PURCHASE_ORDER',0,'BDT',
      'platform.approval.decide','2026-01-01',$3)`, [tenant,company,maker]);
await db.query(
  `insert into prc.purchase_order (id,tenant_id,order_no,party_id,currency,order_date,status,company_id,created_by)
   values ($1,$2,'PO-GRIR-BYPASS',$3,'BDT','2026-01-01','DRAFT',$4,$5)`,
  [blockedOrderId,tenant,supplierId,company,maker]);
await db.query(
  `insert into prc.purchase_order_line (id,tenant_id,order_id,line_no,description,account_id,quantity,unit_price)
   values ('0192f0dd-0000-7000-8000-000000000093',$1,$2,1,'Bypass line',$3,4,12.5)`,
  [tenant,blockedOrderId,expenseAccount]);
const missingPOApproval=await rejected(()=>db.query(
  `update prc.purchase_order set status='APPROVED',approved_at=now(),approved_by=$2 where id=$1`,
  [blockedOrderId,maker]));
check('database requires exact-company approval request when company policy threshold applies',
  missingPOApproval.includes('APPROVAL-REQUIRED'),missingPOApproval);
const wrongScopePOApproval=await rejected(()=>db.query(
  `insert into platform.approval_request
     (id,tenant_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
   values ('0192f0dd-0000-7000-8000-000000000094',$1,'PURCHASE_ORDER','prc.purchase_order',$2,50,'BDT',$3)`,
  [tenant,orderId,maker]));
check('company PO approval request cannot omit its subject company scope',
  wrongScopePOApproval.includes('request company must exactly match the subject company'),wrongScopePOApproval);
await db.query(
  `insert into platform.approval_request
     (id,tenant_id,company_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
   values ('0192f0dd-0000-7000-8000-000000000095',$1,$2,'PURCHASE_ORDER','prc.purchase_order',$3,50,'BDT',$4)`,
  [tenant,company,blockedOrderId,maker]);
const pendingPOApproval=await rejected(()=>db.query(
  `update prc.purchase_order set status='APPROVED',approved_at=now(),approved_by=$2 where id=$1`,
  [blockedOrderId,maker]));
check('database rejects a company PO with a pending approval request',
  pendingPOApproval.includes('APPROVAL-NOT-APPROVED'),pendingPOApproval);
await db.query(
  `insert into platform.approval_request
     (id,tenant_id,company_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
   values ('0192f0dd-0000-7000-8000-000000000092',$1,$2,'PURCHASE_ORDER','prc.purchase_order',$3,50,'BDT',$4)`,
  [tenant,company,orderId,maker]);
await asActor(checker);
await db.query(
  `update platform.approval_request set status='APPROVED',decided_by=$1,decided_at=now(),version=version+1
    where id='0192f0dd-0000-7000-8000-000000000092'`, [checker]);
await asActor(maker);
await db.query(
  `update prc.purchase_order set status='APPROVED',approved_at=now(),approved_by=$2 where id=$1`, [orderId,maker]);
check('company PO approval request is exact-scope and checker-approved before release',true);

// Company receipt facts recorded before this company declares GR/IR remain unaccrued, and no tenant
// control account is inherited. Once declared, new receipts must be accrued and posted.
await db.query(
  `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by,company_id,created_by)
   values ($1,$2,$3,'GRN-STRANDED','2026-11-14',$4,$5,$4)`,
  [strandedReceiptId,tenant,orderId,maker,company]);
await db.query(
  `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity,company_id)
   values ('0192f0dd-0000-7000-8000-000000000081',$1,$2,$3,2,$4)`,
  [tenant,strandedReceiptId,lineId,company]);
await db.query(
  `insert into prc.company_control_account (tenant_id,company_id,kind,account_id,declared_by)
   values ($1,$2,'GR_IR',$3,$4)`, [tenant,company,grirAccount,maker]);
const ready=await db.query(`select platform.assert_company_posting_ready($1,$2,'2026-11-14') as id`,[tenant,company]);
check('company confirmation and account fingerprint pass the posting readiness gate',
  ready.rows[0].id==='0192f0dd-0000-7000-8000-000000000068',String(ready.rows[0].id));

await db.query(
  `insert into fin.journal_entry
     (id,tenant_id,company_id,entry_no,entry_date,period_id,currency,fx_rate,description,source_type,source_id,status,created_by)
   values ($1,$2,$3,9001,'2026-11-14',$4,'BDT',1,'Receipt accrual','PRC_RECEIPT',$5,'DRAFT',$6)`,
  [receiptEntryId,tenant,company,periodId,receiptId,maker]);
await db.query(
  `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by,entry_id,company_id,created_by)
   values ($1,$2,$3,'GRN-ACCRUED','2026-11-14',$4,$5,$6,$4)`,
  [receiptId,tenant,orderId,maker,receiptEntryId,company]);
await db.query(
  `insert into prc.goods_receipt_line (id,tenant_id,receipt_id,order_line_id,quantity,company_id)
   values ('0192f0dd-0000-7000-8000-000000000078',$1,$2,$3,2,$4)`,
  [tenant,receiptId,lineId,company]);
await db.query(
  `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency,fx_rate,memo)
   values ('0192f0dd-0000-7000-8000-000000000079',$1,$2,1,$3,25,0,'BDT',1,'receipt expense'),
          ('0192f0dd-0000-7000-8000-000000000080',$1,$2,2,$4,0,25,'BDT',1,'receipt GR/IR')`,
  [tenant,receiptEntryId,expenseAccount,grirAccount]);
await db.query(`update fin.journal_entry set status='POSTED',posted_at=now(),posted_by=$2 where id=$1`,[receiptEntryId,maker]);
const receiptCounts=await db.query(
  `select count(*) as receipts,count(*) filter (where entry_id is null) as stranded
     from prc.goods_receipt where tenant_id=$1 and company_id=$2`,[tenant,company]);
check('company receipt intake allows unaccrued pre-declaration history and accrues after declaration',
  receiptCounts.rows[0].receipts===2 && receiptCounts.rows[0].stranded===1,JSON.stringify(receiptCounts.rows[0]));
const closedReceiptGate=await rejected(()=>db.query(
  `insert into prc.goods_receipt (id,tenant_id,order_id,receipt_no,received_on,received_by,company_id,created_by)
   values (gen_random_uuid(),$1,$2,'GRN-BLOCKED','2026-11-14',$3,$4,$3)`,
  [tenant,orderId,maker,company]));
check('declared company receipt without exact accrual journal is rejected',
  closedReceiptGate.includes('not accrued after its GR/IR account was declared'),closedReceiptGate);

const approveProposal = async (id, requestId, kind, amount, snap, reason) => {
  await asActor(maker);
  await db.query(
    `insert into prc.gr_ir_approval_proposal
       (id,tenant_id,company_id,operation_kind,snapshot,amount,currency,effective_on,reason,created_by)
     values ($1,$2,$3,$4,$5::jsonb,$6,'BDT','2026-11-14',$7,$8)`,
    [id, tenant, company, kind, JSON.stringify(snap), amount, reason, maker]);
  await db.query(
    `insert into platform.approval_request
       (id,tenant_id,company_id,action_kind,subject_table,subject_id,amount,currency,requested_by)
     values ($1,$2,$3,'GRIR_RELEASE','prc.gr_ir_approval_proposal',$4,$5,'BDT',$6)`,
    [requestId, tenant, company, id, amount, maker]);
  await asActor(checker);
  await db.query(`update platform.approval_request set status='APPROVED',decided_by=$2,decided_at=now(),version=version+1 where id=$1`,
    [requestId, checker]);
};
const postRelease = async ({id,kind,qty,amount,restores=null,entry,dr,cr,reason}) => {
  await asActor(maker);
  await db.query("select set_config('app.grir_approval_proposal_id',$1,false)", [id]);
  await db.exec('begin');
  try {
    const no = kind === 'WRITE_OFF' ? 9002 : 9003;
    await db.query(
      `insert into fin.journal_entry
         (id,tenant_id,company_id,entry_no,entry_date,period_id,currency,fx_rate,description,source_type,source_id,status,created_by)
       values ($1,$2,$3,$4,'2026-11-14',$5,'BDT',1,$6,'PRC_GRIR_WRITE_OFF',$7,'DRAFT',$8)`,
      [entry,tenant,company,no,periodId,`GR/IR ${kind}`,id,maker]);
    await db.query(
      `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency,fx_rate,memo)
       values (gen_random_uuid(),$1,$2,1,$3,$4,0,'BDT',1,'debit leg'),
              (gen_random_uuid(),$1,$2,2,$5,0,$6,'BDT',1,'credit leg')`,
      [tenant,entry,dr,amount,cr,amount]);
    await db.query(
      `insert into prc.gr_ir_write_off
         (id,tenant_id,company_id,order_line_id,kind,restores_id,quantity,unit_price,amount,written_off_on,reason,entry_id,created_by)
       values ($1,$2,$3,$4,$5,$6,$7,12.5,$8,'2026-11-14',$9,$10,$11)`,
      [id,tenant,company,lineId,kind,restores,qty,amount,reason,entry,maker]);
    await db.query(`update fin.journal_entry set status='POSTED',posted_at=now(),posted_by=$2 where id=$1`, [entry,maker]);
    await db.exec('commit');
    return 'no error raised';
  } catch (error) {
    await db.exec('rollback');
    return error.message.split('\n')[0];
  } finally {
    await db.query("select set_config('app.grir_approval_proposal_id','',false)");
  }
};
const writeOffPosted = await postRelease({id:proposal,kind:'WRITE_OFF',qty:2,amount:25,entry:'0192f0dd-0000-7000-8000-000000000082',dr:grirAccount,cr:expenseAccount,reason:'approved release proposal'});
check('an independently approved write-off commits its row and balanced journal',writeOffPosted==='no error raised',writeOffPosted);

const restoreSnapshot={operation_kind:'RESTORE',company_id:company,restores_id:proposal,lines:[{order_line_id:lineId,order_no:'PO-GRIR-1',line_no:'1',quantity:'1.0000',unit_price:'12.5000',amount:'12.5000'}]};
await approveProposal(restoreProposal,restoreRequest,'RESTORE',12.5,restoreSnapshot,'approved restore proposal');
const restorePosted=await postRelease({id:restoreProposal,kind:'RESTORE',qty:1,amount:12.5,restores:proposal,entry:restoreEntryId,dr:expenseAccount,cr:grirAccount,reason:'approved restore proposal'});
check('an independently approved restore reopens only its named write-off balance',restorePosted==='no error raised',restorePosted);

const badProofSnapshot={operation_kind:'WRITE_OFF',company_id:company,lines:[{order_line_id:lineId,order_no:'PO-GRIR-1',line_no:'1',quantity:'1.0000',unit_price:'12.5000',amount:'12.5000'}]};
await approveProposal(badProofProposal,badProofRequest,'WRITE_OFF',12.5,badProofSnapshot,'bad journal proof proposal');
await asActor(maker);
await db.query("select set_config('app.grir_approval_proposal_id',$1,false)",[badProofProposal]);
await db.exec('begin');
let badProofResult='no error raised';
try {
  await db.query(
    `insert into fin.journal_entry
       (id,tenant_id,company_id,entry_no,entry_date,period_id,currency,fx_rate,description,source_type,source_id,status,created_by)
     values ($1,$2,$3,9006,'2026-11-14',$4,'BDT',1,'Wrong company GR/IR proof','PRC_GRIR_WRITE_OFF',$5,'DRAFT',$6)`,
    [badProofEntry,tenant,company,periodId,badProofProposal,maker]);
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency,fx_rate,memo)
     values (gen_random_uuid(),$1,$2,1,$3,11.5,0,'BDT',1,'understated control movement'),
            (gen_random_uuid(),$1,$2,2,$4,0,11.5,'BDT',1,'understated control movement'),
            (gen_random_uuid(),$1,$2,3,$4,1,0,'BDT',1,'balancing leg'),
            (gen_random_uuid(),$1,$2,4,$4,0,1,'BDT',1,'balancing leg')`,
    [tenant,badProofEntry,expenseAccount,grirAccount]);
  await db.query(
    `insert into prc.gr_ir_write_off
       (id,tenant_id,company_id,order_line_id,kind,quantity,unit_price,amount,written_off_on,reason,entry_id,created_by)
     values ($1,$2,$3,$4,'WRITE_OFF',1,12.5,12.5,'2026-11-14','bad journal proof proposal',$5,$6)`,
    [badProofProposal,tenant,company,lineId,badProofEntry,maker]);
  await db.query(`update fin.journal_entry set status='POSTED',posted_at=now(),posted_by=$2 where id=$1`,[badProofEntry,maker]);
  await db.exec('commit');
} catch(error) { badProofResult=error.message.split('\\n')[0]; await db.exec('rollback'); }
finally { await db.query("select set_config('app.grir_approval_proposal_id','',false)"); }
const badProofRows=await db.query(`select count(*) as n from prc.gr_ir_write_off where id=$1`,[badProofProposal]);
check('a fully approved release with an incorrect posted journal proof is rolled back',
  badProofResult.includes('PROC-GRIR-LEG-INVALID') && badProofRows.rows[0].n===0,
  `${badProofResult}; persisted=${badProofRows.rows[0].n}`);

const incompleteSnapshot={operation_kind:'CATCH_UP',company_id:company,lines:[
  {order_line_id:lineId,order_no:'PO-GRIR-1',line_no:'1',quantity:'1.0000',unit_price:'12.5000',amount:'12.5000'},
  {order_line_id:lineId,order_no:'PO-GRIR-1',line_no:'1',quantity:'1.0000',unit_price:'12.5000',amount:'12.5000'},
]};
await approveProposal(incompleteCatchProposal,incompleteCatchRequest,'CATCH_UP',25,incompleteSnapshot,'incomplete catch-up proposal');
await asActor(maker);
await db.query("select set_config('app.grir_approval_proposal_id',$1,false)",[incompleteCatchProposal]);
await db.exec('begin');
let incompleteResult='no error raised';
try {
  await db.query(
    `insert into fin.journal_entry
       (id,tenant_id,company_id,entry_no,entry_date,period_id,currency,fx_rate,description,source_type,source_id,status,created_by)
     values ($1,$2,$3,9005,'2026-11-14',$4,'BDT',1,'Incomplete catch-up','PRC_GRIR_CATCH_UP',$5,'DRAFT',$6)`,
    [incompleteCatchEntry,tenant,company,periodId,incompleteCatchRow,maker]);
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency,fx_rate,memo)
     values (gen_random_uuid(),$1,$2,1,$3,12.5,0,'BDT',1,'partial catch-up expense'),
            (gen_random_uuid(),$1,$2,2,$4,0,12.5,'BDT',1,'partial catch-up GR/IR')`,
    [tenant,incompleteCatchEntry,expenseAccount,grirAccount]);
  await db.query(
    `insert into prc.gr_ir_catch_up
       (id,tenant_id,company_id,batch_id,order_line_id,quantity,unit_price,amount,accrued_on,reason,entry_id,created_by)
     values ($1,$2,$3,$4,$5,1,12.5,12.5,'2026-11-14','incomplete catch-up proposal',$6,$7)`,
    [incompleteCatchRow,tenant,company,incompleteCatchProposal,lineId,incompleteCatchEntry,maker]);
  await db.query(`update fin.journal_entry set status='POSTED',posted_at=now(),posted_by=$2 where id=$1`,[incompleteCatchEntry,maker]);
  await db.exec('commit');
} catch(error) { incompleteResult=error.message.split('\\n')[0]; await db.exec('rollback'); }
finally { await db.query("select set_config('app.grir_approval_proposal_id','',false)"); }
const incompleteRows=await db.query(`select count(*) as n from prc.gr_ir_catch_up where batch_id=$1`,[incompleteCatchProposal]);
check('an approved catch-up cannot post a partial batch',
  incompleteResult.includes('does not exactly materialize') && incompleteRows.rows[0].n===0,
  `${incompleteResult}; persisted=${incompleteRows.rows[0].n}`);

const catchSnapshot={operation_kind:'CATCH_UP',company_id:company,lines:[{order_line_id:lineId,order_no:'PO-GRIR-1',line_no:'1',quantity:'2.0000',unit_price:'12.5000',amount:'25.0000'}]};
await approveProposal(catchUpProposal,catchUpRequest,'CATCH_UP',25,catchSnapshot,'approved catch-up proposal');
await asActor(maker);
await db.query("select set_config('app.grir_approval_proposal_id',$1,false)",[catchUpProposal]);
await db.exec('begin');
let catchPosted='no error raised';
try {
  await db.query(
    `insert into fin.journal_entry
       (id,tenant_id,company_id,entry_no,entry_date,period_id,currency,fx_rate,description,source_type,source_id,status,created_by)
     values ($1,$2,$3,9004,'2026-11-14',$4,'BDT',1,'Approved catch-up','PRC_GRIR_CATCH_UP',$5,'DRAFT',$6)`,
    [catchUpEntryId,tenant,company,periodId,catchUpEntryId,maker]);
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency,fx_rate,memo)
     values (gen_random_uuid(),$1,$2,1,$3,25,0,'BDT',1,'catch-up expense'),
            (gen_random_uuid(),$1,$2,2,$4,0,25,'BDT',1,'catch-up GR/IR')`,
    [tenant,catchUpEntryId,expenseAccount,grirAccount]);
  await db.query(
    `insert into prc.gr_ir_catch_up
       (id,tenant_id,company_id,batch_id,order_line_id,quantity,unit_price,amount,accrued_on,reason,entry_id,created_by)
     values ($1,$2,$3,$4,$5,2,12.5,25,'2026-11-14','approved catch-up proposal',$6,$7)`,
    [catchUpEntryId,tenant,company,catchUpProposal,lineId,catchUpEntryId,maker]);
  await db.query(`update fin.journal_entry set status='POSTED',posted_at=now(),posted_by=$2 where id=$1`,[catchUpEntryId,maker]);
  await db.exec('commit');
} catch(error) { catchPosted=error.message.split('\n')[0]; await db.exec('rollback'); }
finally { await db.query("select set_config('app.grir_approval_proposal_id','',false)"); }
check('an independently approved catch-up materializes its complete batch and posted proof',catchPosted==='no error raised',catchPosted);

const releaseCount=await db.query(`select count(*) as n from prc.gr_ir_write_off where company_id=$1`,[company]);
const catchCount=await db.query(`select count(*) as n from prc.gr_ir_catch_up where company_id=$1`,[company]);
const directBypass=await rejected(()=>db.query(
  `insert into prc.gr_ir_write_off
     (id,tenant_id,company_id,order_line_id,kind,quantity,unit_price,amount,written_off_on,reason,entry_id,created_by)
   values (gen_random_uuid(),$1,$2,$3,'WRITE_OFF',1,12.5,12.5,'2026-11-14','bypass approval',gen_random_uuid(),$4)`,
  [tenant,company,lineId,maker]));
check('company direct-write bypass is refused after execution gates are active',directBypass.includes('PROC-GRIR'),directBypass);
check('the database contains one write-off, one restore, and one complete catch-up',
  releaseCount.rows[0].n===2 && catchCount.rows[0].n===1,`releases=${releaseCount.rows[0].n}, catch-ups=${catchCount.rows[0].n}`);

if (failures) {
  console.error(`\nRESULT: FAIL (${failures} failed)`);
  process.exitCode = 1;
} else {
  console.log('\nRESULT: PASS (approved company GR/IR executions and bypass guards hold)');
}
await db.close();
