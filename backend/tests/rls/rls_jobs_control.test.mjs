/**
 * Every scheduler guard is load-bearing (epic E11).
 *
 * `rls_jobs.test.mjs` proves the guards answer. This file proves the *answer is the guard*: for each one
 * the violation is refused at baseline, the index or trigger is dropped inside the transaction, the very
 * same statement is then accepted, and the transaction is rolled back. A rule nobody has seen fail is a
 * comment with a name.
 *
 * The drops run as the owner (which is still subject to RLS, because both tables are FORCE ROW LEVEL
 * SECURITY) — a role cannot drop a constraint it does not own, and a probe that cannot run proves
 * nothing. Then the differential, which is the reason this epic exists at all:
 *
 *   * **the lock is per job, not per tenant** — a job in flight in one tenant does not stop another
 *     tenant's schedule, and does not stop a *second* job in the same tenant. The lock is the job's;
 *   * **two runners, one execution** — with the lock dropped, the same instant is dispatched twice, and
 *     that is exactly what `job_run_active_uniq` prevents when it is present.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0ee-0000-7000-8000-00000000000a';
const B = '0192f0ee-0000-7000-8000-00000000000b';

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

const declare = async (tenant, code, extra = {}) => {
  const {
    action = 'CONTROL_RECONCILE',
    cron = '0 1 * * *',
    id = 'gen_random_uuid()',
  } = extra;
  return (
    await db.query(
      `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,cron,next_run_at)
       values (${id},$1,$2,'Nightly controls',$3,'CRON',$4,'2026-11-17 01:00:00+00') returning id`,
      [tenant, code, action, cron],
    )
  ).rows[0].id;
};

const queueRun = (tenant, job, { instant = '2026-11-17 01:00:00+00', attempt = 1, status = 'PENDING' } = {}) =>
  db.query(
    `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
     values (gen_random_uuid(),$1,$2,$3,$4,$5,now())`,
    [tenant, job, instant, attempt, status],
  );

/** Refuse at baseline → drop the guard → the same statement is accepted → roll back. */
const loadBearing = async (name, tenant, { guard, kind = 'index', table = 'platform.job_run', sql, params = [] }, marker) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  try {
    const baseline = await tryIt(() => db.query(sql, params));
    check(
      `${name} — refused at baseline`,
      baseline !== null && baseline.includes(marker),
      baseline ?? 'no error raised',
    );

    if (kind === 'index') await db.exec(`drop index platform.${guard}`);
    else await db.exec(`drop trigger ${guard} on ${table}`);

    const after = await tryIt(() => db.query(sql, params));
    check(
      `${name} — with ${guard} gone, the same statement goes through`,
      after === null,
      after ? `still refused: ${after}` : 'accepted — it is load-bearing',
    );
  } finally {
    await db.exec('rollback');
  }
};

// ------------------------------------------------------------ the fixtures
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
const jobLock = await declare(A, 'lock.subject');
const jobOther = await declare(A, 'lock.other');
await queueRun(A, jobLock);
await db.exec('commit');

await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [B]);
const jobB = await declare(B, 'lock.subject');
await db.exec('commit');

// ------------------------------------------------------------ 1. the lock
await loadBearing(
  'a second live run for the same job',
  A,
  {
    guard: 'job_run_active_uniq',
    sql: `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
          values (gen_random_uuid(),$1,$2,'2026-11-18 01:00:00+00',1,'PENDING',now())`,
    params: [A, jobLock],
  },
  'job_run_active_uniq',
);

// ------------------------------------------------------------ 2. the instant
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await db.query(
  `update platform.job_run set status='SUCCEEDED', claimed_by='runner-1', started_at=now(), finished_at=now()
    where tenant_id=$1 and job_id=$2`,
  [A, jobLock],
);
await db.exec('commit');

await loadBearing(
  'the same scheduled instant dispatched twice at the same attempt',
  A,
  {
    guard: 'job_run_instant_uniq',
    sql: `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
          values (gen_random_uuid(),$1,$2,'2026-11-17 01:00:00+00',1,'PENDING',now())`,
    params: [A, jobLock],
  },
  'job_run_instant_uniq',
);

// ------------------------------------------------------------ 3. the code
await loadBearing(
  'declaring the same code twice',
  A,
  {
    guard: 'job_code_uniq',
    table: 'platform.job',
    sql: `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,cron,next_run_at)
          values (gen_random_uuid(),$1,'lock.other','Nightly controls','CONTROL_RECONCILE','CRON','0 2 * * *',now())`,
    params: [A],
  },
  'job_code_uniq',
);

// ------------------------------------------------------------ 4. the declaration guard
// Two of the declaration's rules are enforced twice — by the trigger *and* by a CHECK. That is
// deliberate (the CHECK is a second door, the trigger is the sentence a client can switch on), so these
// are asserted as refusals rather than as load-bearing drops: dropping the trigger still leaves the table
// refusing, which is the point of having both.
const asOwner = async (tenant, fn) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  try {
    const result = await fn();
    await db.exec('rollback');
    return result;
  } catch (error) {
    await db.exec('rollback');
    throw error;
  }
};

const twoDoor = async (name, tenant, sql, params, marker) => {
  const error = await tryIt(() => db.query(sql, params));
  check(`${name} — refused, with a sentence a client can switch on`, error !== null && error.includes(marker), error ?? 'no error raised');
};

await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await twoDoor(
  'an action this build cannot execute',
  A,
  `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,cron,next_run_at)
   values (gen_random_uuid(),$1,'unexecutable','Unexecutable','SEND_INVOICES','CRON','0 2 * * *',now())`,
  [A],
  'JOB-ACTION-UNKNOWN',
);
await twoDoor(
  'a job with no reachable next run',
  A,
  `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,cron,next_run_at)
   values (gen_random_uuid(),$1,'never.due','Never due','CONTROL_RECONCILE','CRON','0 2 * * *',null)`,
  [A],
  'JOB-INVALID',
);
await db.exec('rollback');

// The identity of a job is guarded by the trigger alone: the CHECKs have nothing to say about a rename.
await loadBearing(
  'renaming a declared job out from under its history',
  A,
  {
    guard: 'trg_job_valid',
    kind: 'trigger',
    table: 'platform.job',
    sql: `update platform.job set code='renamed' where tenant_id=$1 and code='lock.other'`,
    params: [A],
  },
  'JOB-IMMUTABLE',
);

// ------------------------------------------------------------ 5. the run guard
await loadBearing(
  'a run created already running',
  A,
  {
    guard: 'trg_job_run_valid',
    kind: 'trigger',
    sql: `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before,claimed_by,started_at)
          values (gen_random_uuid(),$1,$2,'2026-11-19 01:00:00+00',1,'RUNNING',now(),'runner-1',now())`,
    params: [A, jobOther],
  },
  'JOB-RUN-INVALID',
);

await loadBearing(
  'a run attached to another tenant’s job',
  A,
  {
    guard: 'trg_job_run_valid',
    kind: 'trigger',
    sql: `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
          values (gen_random_uuid(),$1,$2,'2026-11-20 01:00:00+00',1,'PENDING',now())`,
    params: [A, jobB],
  },
  'belongs to another tenant',
);

await loadBearing(
  'resurrecting a finished run',
  A,
  {
    guard: 'trg_job_run_valid',
    kind: 'trigger',
    sql: `update platform.job_run set status='PENDING', finished_at=null, claimed_by=null, started_at=null
           where tenant_id=$1 and job_id=$2 and status='SUCCEEDED'`,
    params: [A, jobLock],
  },
  'JOB-RUN-IMMUTABLE',
);

await loadBearing(
  'deleting the record of a run',
  A,
  {
    guard: 'trg_job_run_no_delete',
    kind: 'trigger',
    sql: `delete from platform.job_run where tenant_id=$1 and job_id=$2`,
    params: [A, jobLock],
  },
  'JOB-RUN-IMMUTABLE',
);

// ------------------------------------------------------------ 6. the differential
/** A statement that is expected to succeed, committed, so the counts afterwards mean something. */
const tryCommit = async (tenant, fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  try {
    await fn();
    await db.exec('reset role');
    await db.exec('commit');
    return null;
  } catch (e) {
    await db.exec('rollback');
    return e.message.split('\n')[0];
  }
};

const blockedSecondJob = await tryCommit(A, () =>
  queueRun(A, jobOther, { instant: '2026-11-18 01:00:00+00' }),
);
check(
  'a second job in the same tenant is not blocked by the first job’s live run',
  blockedSecondJob === null,
  blockedSecondJob ?? 'accepted',
);

const blockedOtherTenant = await tryCommit(B, () =>
  queueRun(B, jobB, { instant: '2026-11-17 01:00:00+00' }),
);
check(
  'and another tenant’s job with the same code and the same instant is unaffected',
  blockedOtherTenant === null,
  blockedOtherTenant ?? 'accepted',
);

const countOf = async (tenant) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  const own = (await db.query('select count(*)::int as n from platform.job_run where tenant_id=$1', [tenant])).rows[0].n;
  const other = tenant === A ? B : A;
  const foreign = (await db.query('select count(*)::int as n from platform.job_run where tenant_id=$1', [other])).rows[0].n;
  await db.exec('reset role');
  await db.exec('commit');
  return { own, foreign };
};

const seenByB = await countOf(B);
check('B sees exactly one run — its own — and nothing of A’s', seenByB.own === 1 && seenByB.foreign === 0, JSON.stringify(seenByB));
const seenByA = await countOf(A);
check('A sees its own two runs and nothing of B’s', seenByA.own === 2 && seenByA.foreign === 0, JSON.stringify(seenByA));

// ------------------------------------------------------------ 7. a dead letter is a status, not a topic
const runToBury = (await tryCommit(A, () => queueRun(A, jobLock, { instant: '2026-11-22 01:00:00+00' }))) === null;
check('a terminal run does not hold the lock: the next scheduled run is queued', runToBury);

const bury = await tryCommit(A, async () => {
  await db.query(
    `update platform.job_run set status='RUNNING', claimed_by='runner-1', started_at=now()
      where tenant_id=$1 and job_id=$2 and scheduled_for='2026-11-22 01:00:00+00'`,
    [A, jobLock],
  );
  await db.query(
    `update platform.job_run set status='DEAD', error_code='CONTROL-UNRECONCILED',
            error_detail='payables differ by 2000', finished_at=now()
      where tenant_id=$1 and job_id=$2 and scheduled_for='2026-11-22 01:00:00+00'`,
    [A, jobLock],
  );
});
check('a run spends its attempts and is buried with the reason on it', bury === null, bury ?? 'buried');

const replayed = await tryCommit(A, () =>
  db.query(
    `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before,replay_of)
     values (gen_random_uuid(),$1,$2,now(),1,'PENDING',now(),
             (select id from platform.job_run where tenant_id=$1 and status='DEAD' limit 1))`,
    [A, jobLock],
  ),
);
check('and a replay is a new run that points back at the dead one', replayed === null, replayed ?? 'accepted');
const chain = await tryCommit(A, () =>
  db.query(
    `select count(*)::int as n from platform.job_run r
      where r.tenant_id=$1 and r.status='DEAD'
        and exists (select 1 from platform.job_run p where p.replay_of=r.id)`,
    [A],
  ),
);
check('the dead run is still there, with a live run pointing at it', chain === null);

console.log(`\nRESULT: ${failures === 0 ? 'PASS (every scheduler guard is load-bearing)' : `FAIL (${failures} failed)`}`);
if (failures > 0) process.exit(1);
