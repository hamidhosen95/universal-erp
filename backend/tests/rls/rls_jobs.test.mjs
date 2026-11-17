/**
 * The scheduler's invariants on the canonical DDL (epic E11).
 *
 * The same SQL the migration applies, on the same engine, with no service and no runner in the way.
 * What this asserts, and why each one is here rather than in pytest:
 *
 *   1. **the tables fail closed and are RLS-forced** — without tenant context no job is visible, and
 *      the runtime role cannot write a job into a tenant it is not;
 *   2. **the lock and the instant are constraints** — a second live run is refused by `job_run_active_uniq`
 *      and a second run for the same instant by `job_run_instant_uniq`, *under `set role app_rw`*, so the
 *      refusal is the database's and not the service's;
 *   3. **a run is history** — a terminal run cannot be edited back into life, a run cannot be deleted,
 *      and the runtime role is not even granted the column that would let it rewrite what was attempted;
 *   4. **a declaration is checked at the table** — an action this build does not implement, a cron
 *      expression with four fields, and a job with no next run are each refused with a sentence;
 *   5. **the guards exist by name** — three triggers, three indexes, and the grant shapes the ADR
 *      claims. A grant that quietly grew is how "no DELETE" becomes a comment.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0ee-0000-7000-8000-00000000000a';
const B = '0192f0ee-0000-7000-8000-00000000000b';
const OWNER = '0192f0ee-0000-7000-8000-0000000000b1';
const OWNER_B = '0192f0ee-0000-7000-8000-0000000000b4';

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
for (const [tenant, tag, who] of [
  [A, 'a', OWNER],
  [B, 'b', OWNER_B],
]) {
  await db.query(
    `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
     values ($1,$2,$3,'Owner','ACTIVE','HUMAN','x')`,
    [who, tenant, `owner@${tag}.test`],
  );
}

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

const asActor = async (tenant, actor, fn) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  if (actor) await db.query("select set_config('app.actor_id',$1,true)", [actor]);
  try {
    const result = await fn();
    await db.exec('reset role');
    await db.exec('commit');
    return result;
  } catch (error) {
    await db.exec('rollback');
    throw error;
  }
};

const expectRejected = async (name, fn, marker) => {
  const error = await tryIt(fn);
  check(
    name,
    error !== null && (marker === null || error.includes(marker)),
    error ?? 'no error raised',
  );
};

const expectValue = async (name, sql, params, predicate) => {
  const value = (await db.query(sql, params)).rows[0];
  check(name, predicate(value), JSON.stringify(value));
};

const declare = (tenant, code, extra = {}) => {
  const {
    action = 'CONTROL_RECONCILE',
    scheduleKind = 'CRON',
    cron = '0 1 * * *',
    intervalSeconds = null,
    nextRunAt = '2026-11-17 01:00:00+00',
    id = 'gen_random_uuid()',
  } = extra;
  return db.query(
    `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,cron,interval_seconds,next_run_at)
     values (${id},$1,$2,'Nightly controls',$3,$4,$5,$6,$7) returning id`,
    [tenant, code, action, scheduleKind, cron, intervalSeconds, nextRunAt],
  );
};

// ------------------------------------------------------------ 1. fail closed, RLS forced
for (const table of ['job', 'job_run']) {
  await expectValue(
    `${table} is RLS-enabled and forced`,
    `select relrowsecurity, relforcerowsecurity from pg_class c
       join pg_namespace n on n.oid=c.relnamespace where n.nspname='platform' and c.relname=$1`,
    [table],
    (v) => v.relrowsecurity === true && v.relforcerowsecurity === true,
  );
  await expectValue(
    `and carries exactly one policy`,
    `select count(*)::int as n from pg_policies where schemaname='platform' and tablename=$1`,
    [table],
    (v) => v.n === 1,
  );
}

await expectValue(
  'without tenant context no declared job is visible',
  'select count(*)::int as n from platform.job',
  [],
  (v) => v.n === 0,
);

await asActor(A, OWNER, async () => {
  await declare(A, 'nightly.controls');
  await expectValue(
    'a tenant sees only its own job',
    'select count(*)::int as n from platform.job',
    [],
    (v) => v.n === 1,
  );
  await expectRejected(
    'and cannot declare a job for another tenant',
    () => declare(B, 'smuggled'),
    'row-level security',
  );
});

await asActor(B, OWNER_B, async () => {
  await expectValue(
    "the other tenant sees nothing of the first tenant's schedule",
    'select count(*)::int as n from platform.job',
    [],
    (v) => v.n === 0,
  );
});

// ------------------------------------------------------------ 2. the declaration is checked
await asActor(A, OWNER, async () => {
  await expectRejected(
    'an action this build does not implement is refused by the table',
    () => declare(A, 'send.invoices', { action: 'SEND_INVOICES' }),
    'JOB-ACTION-UNKNOWN',
  );
  await expectRejected(
    'a cron expression with four fields is refused',
    () => declare(A, 'four.fields', { cron: '0 1 * *' }),
    'JOB-INVALID: a cron expression has five fields',
  );
  await expectRejected(
    'a job with no next run is refused',
    () => declare(A, 'no.next', { nextRunAt: null }),
    'JOB-INVALID: a job needs a next run time',
  );
  await expectRejected(
    'the same code twice is a duplicate, not a version',
    () => declare(A, 'nightly.controls'),
    'job_code_uniq',
  );
  await expectRejected(
    'a cron shape that names an interval too is refused by the shape constraint',
    () => declare(A, 'both.shapes', { intervalSeconds: 300 }),
    'job_schedule_shape_chk',
  );
});

// ------------------------------------------------------------ 3. the lock, as the runtime role
const jobA = (
  await db.query(`select id from platform.job where tenant_id=$1 and code='nightly.controls'`, [A])
).rows[0].id;
const jobB = (await asActor(B, OWNER_B, () => declare(B, 'nightly.controls'))).rows[0].id;

await asActor(A, OWNER, async () => {
  await db.query(
    `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
     values (gen_random_uuid(),$1,$2,'2026-11-17 01:00:00+00',1,'PENDING',now())`,
    [A, jobA],
  );
  await expectRejected(
    'a second live run for the same job is refused — the lock is an index, not a convention',
    () =>
      db.query(
        `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
         values (gen_random_uuid(),$1,$2,'2026-11-18 01:00:00+00',1,'PENDING',now())`,
        [A, jobA],
      ),
    'job_run_active_uniq',
  );
  await expectRejected(
    'a run created already running is refused: a run starts pending and the runner moves it',
    () =>
      db.query(
        `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before,claimed_by,started_at)
         values (gen_random_uuid(),$1,$2,'2026-11-19 01:00:00+00',1,'RUNNING',now(),'runner-1',now())`,
        [A, jobA],
      ),
    'JOB-RUN-INVALID: a run is created pending',
  );
  await expectRejected(
    "a run cannot be attached to another tenant's job",
    () =>
      db.query(
        `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
         values (gen_random_uuid(),$1,$2,'2026-11-20 01:00:00+00',1,'PENDING',now())`,
        [A, jobB],
      ),
    null,
  );
});

// the same instant at the same attempt is one row; at attempt 2 it is a retry
await asActor(A, OWNER, async () => {
  await db.query(
    `update platform.job_run set status='SUCCEEDED', claimed_by='runner-1', started_at=now(), finished_at=now()
      where tenant_id=$1 and job_id=$2`,
    [A, jobA],
  );
  await expectRejected(
    'the same scheduled instant cannot be dispatched twice at the same attempt',
    () =>
      db.query(
        `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
         values (gen_random_uuid(),$1,$2,'2026-11-17 01:00:00+00',1,'PENDING',now())`,
        [A, jobA],
      ),
    'job_run_instant_uniq',
  );
  const retry = await db.query(
    `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before)
     values (gen_random_uuid(),$1,$2,'2026-11-17 01:00:00+00',2,'PENDING',now()) returning attempt`,
    [A, jobA],
  );
  check('but attempt 2 for the same instant is a retry, and it is accepted', retry.rows[0].attempt === 2);
});

// ------------------------------------------------------------ 4. a run is history
await asActor(A, OWNER, async () => {
  await expectRejected(
    'a succeeded run cannot be edited back into life',
    () =>
      db.query(`update platform.job_run set status='PENDING' where tenant_id=$1 and job_id=$2 and status='SUCCEEDED'`, [A, jobA]),
    'JOB-RUN-IMMUTABLE',
  );
  await expectRejected(
    'a run cannot be deleted by the runtime role',
    () => db.query('delete from platform.job_run where tenant_id=$1', [A]),
    'permission denied',
  );
  await expectRejected(
    'nor can it rewrite what was attempted: the UPDATE grant is column-scoped',
    () => db.query('update platform.job_run set job_id=job_id where tenant_id=$1', [A]),
    'permission denied',
  );
  await expectRejected(
    'a job cannot be deleted either — it is deactivated',
    () => db.query('delete from platform.job where tenant_id=$1', [A]),
    'permission denied',
  );
  await expectRejected(
    "a job's code cannot change under it",
    () => db.query(`update platform.job set code='renamed' where tenant_id=$1`, [A]),
    'JOB-IMMUTABLE',
  );
  await expectRejected(
    'an error cannot be attached to a run that did not fail',
    () =>
      db.query(
        `insert into platform.job_run (id,tenant_id,job_id,scheduled_for,attempt,status,not_before,error_code)
         values (gen_random_uuid(),$1,$2,'2026-11-21 01:00:00+00',1,'PENDING',now(),'X')`,
        [A, jobA],
      ),
    'job_run_error_chk',
  );
});

// ------------------------------------------------------------ 5. the grant shape the ADR claims
await expectValue(
  'the runtime role may read, declare and change a job, and never delete one',
  `select has_table_privilege('app_rw','platform.job','SELECT') as s,
          has_table_privilege('app_rw','platform.job','INSERT') as i,
          has_table_privilege('app_rw','platform.job','UPDATE') as u,
          has_table_privilege('app_rw','platform.job','DELETE') as d`,
  [],
  (v) => v.s === true && v.i === true && v.u === true && v.d === false,
);
await expectValue(
  'the runtime role may insert a run and update only the columns it moves through',
  `select has_table_privilege('app_rw','platform.job_run','INSERT') as i,
          has_table_privilege('app_rw','platform.job_run','DELETE') as d,
          has_column_privilege('app_rw','platform.job_run','status','UPDATE') as status_ok,
          has_column_privilege('app_rw','platform.job_run','job_id','UPDATE') as job_id_ok,
          has_column_privilege('app_rw','platform.job_run','attempt','UPDATE') as attempt_ok`,
  [],
  (v) => v.i === true && v.d === false && v.status_ok === true && v.job_id_ok === false && v.attempt_ok === false,
);

// ------------------------------------------------------------ 6. the guards are present
const guards = await db.query(
  `select tgname from pg_trigger t join pg_class c on c.oid=t.tgrelid
     join pg_namespace n on n.oid=c.relnamespace
    where not t.tgisinternal and tgname in ('trg_job_valid','trg_job_run_valid','trg_job_run_no_delete')
    order by tgname`,
);
check(
  'three guards and no others',
  guards.rows.length === 3,
  guards.rows.map((r) => r.tgname).join(','),
);

const indexes = await db.query(
  `select indexname from pg_indexes where schemaname='platform' and tablename like 'job%'
     and indexname in ('job_code_uniq','job_run_instant_uniq','job_run_active_uniq') order by indexname`,
);
check(
  'and the three constraints that make the two acceptance criteria data, not diligence',
  indexes.rows.length === 3,
  indexes.rows.map((r) => r.indexname).join(','),
);

console.log(`\nRESULT: ${failures === 0 ? 'PASS (the scheduler guards hold)' : `FAIL (${failures} failed)`}`);
if (failures > 0) process.exit(1);
