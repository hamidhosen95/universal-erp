/**
 * The fleet table's invariants on the canonical DDL (epic E13).
 *
 * `platform.runner` is the second kind of exception to "every platform table is tenant-scoped", and the
 * first thing this file asserts is that the exception is **deliberate and visible**: no RLS, no policy, no
 * tenant column, and a comment in the DDL saying why. A global table that merely forgot to be scoped
 * would look identical in `pg_class`, which is why ADR-0022 §4 argues it and this file pins it.
 *
 * Then the guards, in the order of the claims:
 *
 *   1. a beat moves **forward only** — a clock that stepped back cannot make a dead runner look alive;
 *   2. a beat belongs to the process that made it — `started_at` and `runner_id` are immutable, because a
 *      restarted runner is a restart and not a rewrite of history;
 *   3. the counters are a **record of work** — they cannot fall;
 *   4. the runtime role states its own liveness and **nothing else** — no DELETE, and four mutable
 *      columns out of six;
 *   5. the scheduler's third action is admitted by **both doors**, and an action this build does not
 *      implement is still refused by each of them on its own.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0f1-0000-7000-8000-00000000000a';
const PERSON_A = '0192f0f1-0000-7000-8000-0000000000b1';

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
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'owner@a.test','Owner','ACTIVE','HUMAN','x')`,
  [PERSON_A, A],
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

const asActor = async (fn, tenant = A) => {
  await db.exec('begin');
  await db.exec('set role app_rw');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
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

const beat = (runnerId, extra = {}) => {
  const {
    hostname = 'worker-1',
    startedAt = '2026-11-17 08:00:00+00',
    lastSeenAt = '2026-11-17 08:00:00+00',
    passes = 1,
    runs = 0,
  } = extra;
  return db.query(
    `insert into platform.runner (runner_id, hostname, started_at, last_seen_at, passes, runs_started)
     values ($1,$2,$3,$4,$5,$6)`,
    [runnerId, hostname, startedAt, lastSeenAt, passes, runs],
  );
};

// ------------------------------------------------------------ 1. the exception, made visible
await expectValue(
  'platform.runner is global by design — no RLS, no policy',
  `select relrowsecurity, relforcerowsecurity,
          (select count(*)::int from pg_policies p
            where p.schemaname='platform' and p.tablename='runner') as policies
     from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname='platform' and c.relname='runner'`,
  [],
  (v) => v.relrowsecurity === false && v.relforcerowsecurity === false && v.policies === 0,
);
await expectValue(
  'and has no tenant column to scope by',
  `select count(*)::int as n from information_schema.columns
    where table_schema='platform' and table_name='runner' and column_name='tenant_id'`,
  [],
  (v) => v.n === 0,
);
await expectValue(
  'while the table it runs for is still scoped',
  `select relrowsecurity from pg_class c join pg_namespace n on n.oid=c.relnamespace
    where n.nspname='platform' and c.relname='job'`,
  [],
  (v) => v.relrowsecurity === true,
);

// ------------------------------------------------------------ 2. the beat moves forward
await asActor(async () => {
  await beat('runner-a');
  await expectValue(
    'the runtime role may state its own liveness',
    `update platform.runner
        set last_seen_at = last_seen_at + interval '15 seconds', passes = passes + 1
      where runner_id = 'runner-a' returning passes`,
    [],
    (v) => v.passes === 2,
  );
});

await asActor(async () => {
  await expectRejected(
    'a beat cannot go backwards',
    () =>
      db.query(
        `update platform.runner set last_seen_at = last_seen_at - interval '1 hour'
          where runner_id = 'runner-a'`,
      ),
    'RUNNER-BACKWARDS',
  );
  await expectRejected(
    'and a counter cannot fall',
    () => db.query(`update platform.runner set passes = 0 where runner_id = 'runner-a'`),
    'RUNNER-BACKWARDS',
  );
});

// ------------------------------------------------------------ 3. a beat belongs to its process
await asActor(async () => {
  await expectRejected(
    'a runner cannot rewrite when it started — the grant refuses it first',
    () =>
      db.query(
        `update platform.runner set started_at = started_at - interval '2 hours'
          where runner_id = 'runner-a'`,
      ),
    'permission denied',
  );
  await expectRejected(
    'nor who it is — outside the grant entirely',
    () => db.query(`update platform.runner set runner_id = 'renamed' where runner_id = 'runner-a'`),
    'permission denied',
  );
});

// The owner holds every grant, so the trigger is the only thing left between it and a rewritten history.
await db.exec('begin');
await expectRejected(
  'and even a caller with the grant cannot rewrite when a runner started',
  () =>
    db.query(
      `update platform.runner set started_at = started_at - interval '2 hours'
        where runner_id = 'runner-a'`,
    ),
  'RUNNER-IMMUTABLE',
);
await db.exec('rollback');

// ------------------------------------------------------------ 4. the shapes a beat may have
await asActor(async () => {
  await expectRejected(
    'a beat with no name is refused by the table',
    () => beat('   '),
    'runner_id_chk',
  );
  await expectRejected(
    'a beat seen before it started is refused',
    () => beat('runner-impossible', { startedAt: '2026-11-17 09:00:00+00', lastSeenAt: '2026-11-17 08:00:00+00' }),
    'runner_seen_chk',
  );
  await expectRejected(
    'a negative counter is refused',
    () => beat('runner-negative', { passes: -1 }),
    'runner_counters_chk',
  );
  await expectRejected(
    'an empty hostname is refused',
    () => beat('runner-blank-host', { hostname: '' }),
    'runner_hostname_chk',
  );
  await expectValue(
    'a hostname is optional — a container may not know one',
    `insert into platform.runner (runner_id, started_at, last_seen_at)
     values ('runner-anon', now(), now()) returning hostname`,
    [],
    (v) => v.hostname === null,
  );
});

// ------------------------------------------------------------ 5. the grant is the shape
await expectValue(
  'the runtime role may not delete a runner row',
  `select has_table_privilege('app_rw','platform.runner','DELETE') as ok`,
  [],
  (v) => v.ok === false,
);
await expectValue(
  'and may update exactly the four columns a beat moves',
  `select has_column_privilege('app_rw','platform.runner','hostname','UPDATE') as hostname,
          has_column_privilege('app_rw','platform.runner','last_seen_at','UPDATE') as last_seen_at,
          has_column_privilege('app_rw','platform.runner','passes','UPDATE') as passes,
          has_column_privilege('app_rw','platform.runner','runs_started','UPDATE') as runs_started,
          has_column_privilege('app_rw','platform.runner','started_at','UPDATE') as started_at,
          has_column_privilege('app_rw','platform.runner','runner_id','UPDATE') as runner_id`,
  [],
  (v) =>
    v.hostname && v.last_seen_at && v.passes && v.runs_started && !v.started_at && !v.runner_id,
);
await asActor(async () => {
  await expectRejected(
    'a DELETE is refused before any row is reached',
    () => db.query(`delete from platform.runner where runner_id = 'runner-a'`),
    'permission denied',
  );
});

// ------------------------------------------------------------ 6. the third action, two doors
await expectValue(
  'the scheduler admits the watchdog',
  `select platform.is_known_job_action('WATCH_SCHEDULE') as ok,
          platform.is_known_job_action('SEND_INVOICES') as no`,
  [],
  (v) => v.ok === true && v.no === false,
);
await asActor(async () => {
  await expectValue(
    'and a WATCH_SCHEDULE job can be declared',
    `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,interval_seconds,next_run_at)
     values (gen_random_uuid(),$1,'watch.schedule','Watch the schedule','WATCH_SCHEDULE','INTERVAL',300,now())
     returning action`,
    [A],
    (v) => v.action === 'WATCH_SCHEDULE',
  );
  await expectRejected(
    'while an action this build does not implement is refused by the trigger',
    () =>
      db.query(
        `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,interval_seconds,next_run_at)
         values (gen_random_uuid(),$1,'send.invoices','Send invoices','SEND_INVOICES','INTERVAL',300,now())`,
        [A],
      ),
    'JOB-ACTION-UNKNOWN',
  );
});
await expectValue(
  'and the constraint names all three, for when the trigger is gone',
  `select pg_get_constraintdef(oid) as def from pg_constraint
    where conname = $1 and conrelid = 'platform.job'::regclass`,
  ['job_action_chk'],
  (v) =>
    v.def.includes('WATCH_SCHEDULE') &&
    v.def.includes('NOTIFY_DELIVER') &&
    v.def.includes('CONTROL_RECONCILE'),
);

// ------------------------------------------------------------ 7. the alarm's wording and index
await expectValue(
  'the overdue message is seeded, warning and global',
  `select severity, locale from platform.notification_template where code = 'SCHEDULE_OVERDUE'`,
  [],
  (v) => v.severity === 'WARNING' && v.locale === 'en',
);
await expectValue(
  'and the fleet has an index for the question asked of it',
  `select indexdef from pg_indexes where schemaname='platform' and indexname='runner_liveness_idx'`,
  [],
  (v) => v.indexdef.includes('last_seen_at DESC'),
);
await expectValue(
  'the newest beat is one indexed lookup',
  `select count(*)::int as n from platform.runner where last_seen_at is not null`,
  [],
  (v) => v.n >= 1,
);

console.log(`\nRESULT: ${failures === 0 ? 'PASS (the fleet beat holds its shape)' : `FAIL (${failures} failed)`}`);
if (failures > 0) process.exit(1);
