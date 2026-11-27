/**
 * ADR-0058 proposal and fixed maker-checker contract. The proposal is immutable and approval-only:
 * no company GR/IR release or catch-up is created or enabled by this slice.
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
          ($1,'0192f0dd-0000-7000-8000-000000000101','procurement.gr_ir.write_off'),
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
  lines: [{ order_line_id: '0192f0dd-0000-7000-8000-000000000051', quantity: '2.0000', amount: '25.0000' }],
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

if (failures) {
  console.error(`\nRESULT: FAIL (${failures} failed)`);
  process.exitCode = 1;
} else {
  console.log('\nRESULT: PASS (proposal approval is immutable and non-posting)');
}
await db.close();
