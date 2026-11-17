/**
 * Every supervision guard is load-bearing (epic E13).
 *
 * `rls_supervision.test.mjs` proves the guards answer. This file proves *the answer is the guard*: the
 * violation is refused at baseline, the trigger, constraint or grant is removed inside the transaction,
 * the very same statement is then accepted, and the transaction is rolled back.
 *
 * The one that matters most is the first: **a beat that goes backwards**. That is not a hypothetical —
 * NTP stepping a container back is ordinary, and a runner whose clock moved back would, without the
 * trigger, rewrite `last_seen_at` into the past and make a healthy fleet look dead (or, worse, let a
 * stale process keep a dead one's row warm). The trigger turns a clock into a fact.
 *
 * The last section is the two doors of the action list again, because E12's lesson was that widening one
 * of them and forgetting the other is the failure mode, and E13 is the epic that widened them.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0f2-0000-7000-8000-00000000000a';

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

/** Refuse at baseline → remove the guard → the same statement goes through → roll back. */
const loadBearing = async (name, { remove, sql, params = [], marker, role = null }) => {
  await db.exec('begin');
  try {
    const asRole = async (fn) => {
      if (role) await db.exec(`set role ${role}`);
      try {
        return await fn();
      } finally {
        if (role) await db.exec('reset role');
      }
    };
    const baseline = await asRole(() => tryIt(() => db.query(sql, params)));
    check(
      `${name} — refused at baseline`,
      baseline !== null && baseline.includes(marker),
      baseline ?? 'no error raised',
    );
    await db.exec(remove);
    const after = await asRole(() => tryIt(() => db.query(sql, params)));
    check(
      `${name} — with ${remove.slice(0, 44)}${remove.length > 44 ? '…' : ''} gone, it goes through`,
      after === null,
      after ? `still refused: ${after}` : 'accepted — it is load-bearing',
    );
  } finally {
    await db.exec('rollback');
  }
};

// ------------------------------------------------------------ fixtures
await db.query(
  `insert into platform.runner (runner_id, hostname, started_at, last_seen_at, passes, runs_started)
   values ('runner-a','worker-1','2026-11-17 08:00:00+00','2026-11-17 08:05:00+00',10,4)`,
);

// ------------------------------------------------------------ 1. a beat moves forward only
await loadBearing('a beat that goes backwards', {
  remove: 'drop trigger trg_runner_valid on platform.runner',
  // Back to 08:01 — still after `started_at`, so the CHECK is satisfied and only the trigger can refuse.
  sql: `update platform.runner set last_seen_at = '2026-11-17 08:01:00+00'
         where runner_id = 'runner-a'`,
  marker: 'RUNNER-BACKWARDS',
});

await loadBearing('a counter that falls', {
  remove: 'drop trigger trg_runner_valid on platform.runner',
  sql: `update platform.runner set runs_started = 0 where runner_id = 'runner-a'`,
  marker: 'RUNNER-BACKWARDS',
});

await loadBearing('a rewritten start time', {
  remove: 'drop trigger trg_runner_valid on platform.runner',
  sql: `update platform.runner set started_at = started_at - interval '1 day'
         where runner_id = 'runner-a'`,
  marker: 'RUNNER-IMMUTABLE',
});

// ------------------------------------------------------------ 2. the shapes, at the table
await loadBearing('a beat with no name', {
  remove: 'alter table platform.runner drop constraint runner_id_chk',
  sql: `insert into platform.runner (runner_id, started_at, last_seen_at)
        values ('   ', now(), now())`,
  marker: 'runner_id_chk',
});

await loadBearing('a beat seen before it started', {
  remove: 'alter table platform.runner drop constraint runner_seen_chk',
  sql: `insert into platform.runner (runner_id, started_at, last_seen_at)
        values ('runner-impossible', '2026-11-17 09:00:00+00', '2026-11-17 08:00:00+00')`,
  marker: 'runner_seen_chk',
});

await loadBearing('a negative counter', {
  remove:
    'alter table platform.runner drop constraint runner_counters_chk; drop trigger trg_runner_valid on platform.runner',
  sql: `insert into platform.runner (runner_id, started_at, last_seen_at, passes)
        values ('runner-negative', now(), now(), -1)`,
  marker: 'runner_counters_chk',
});

// ------------------------------------------------------------ 3. the grants are the shape
await loadBearing('a runner row deleted by the runtime role', {
  role: 'app_rw',
  remove: 'grant delete on platform.runner to app_rw',
  sql: `delete from platform.runner where runner_id = 'runner-a'`,
  marker: 'permission denied',
});

// The grant differential, inverted: allowed while the column is granted, refused when it is taken away.
await db.exec('begin');
const beforeRevoke = await tryIt(() =>
  db.query(
    `update platform.runner set last_seen_at = last_seen_at + interval '15 seconds'
      where runner_id = 'runner-a'`,
  ),
);
await db.exec('begin');
await db.exec('revoke update (last_seen_at) on platform.runner from app_rw');
await db.exec('set role app_rw');
const afterRevoke = await tryIt(() =>
  db.query(
    `update platform.runner set last_seen_at = last_seen_at + interval '15 seconds'
      where runner_id = 'runner-a'`,
  ),
);
await db.exec('reset role');
await db.exec('rollback');
check(
  'a beat may move forward while the column is granted',
  beforeRevoke === null,
  beforeRevoke ?? 'allowed',
);
check(
  'and cannot once `last_seen_at` is revoked — the beat is a privilege before it is a trigger',
  afterRevoke !== null && afterRevoke.includes('permission denied'),
  afterRevoke ?? 'no error raised',
);

// ------------------------------------------------------------ 4. the third action, two doors
const notAnAction = `insert into platform.job
    (id,tenant_id,code,name,action,schedule_kind,interval_seconds,next_run_at)
  values (gen_random_uuid(),$1,'send.invoices','Send invoices','SEND_INVOICES','INTERVAL',300,now())`;

await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await db.exec('set role app_rw');
const both = await tryIt(() => db.query(notAnAction, [A]));
await db.exec('reset role');
await db.exec('alter table platform.job drop constraint job_action_chk');
await db.exec('set role app_rw');
const triggerOnly = await tryIt(() => db.query(notAnAction, [A]));
await db.exec('reset role');
await db.exec('alter table platform.job disable trigger trg_job_valid');
await db.exec('set role app_rw');
const neither = await tryIt(() => db.query(notAnAction, [A]));
await db.exec('reset role');
await db.exec('rollback');

check(
  'an unknown action is refused with both doors shut',
  both !== null && both.includes('JOB-ACTION-UNKNOWN'),
  both ?? 'no error raised',
);
check(
  'with the constraint dropped the trigger still refuses it',
  triggerOnly !== null && triggerOnly.includes('JOB-ACTION-UNKNOWN'),
  triggerOnly ?? 'no error raised',
);
check(
  'and with both doors gone the row is written — each door was load-bearing',
  neither === null,
  neither ?? 'accepted — the two doors were the whole guard',
);

// ------------------------------------------------------------ 5. the fleet is not tenant data
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await db.exec('set role app_rw');
const visibleToTenant = (await db.query('select count(*)::int as n from platform.runner')).rows[0].n;
await db.exec('reset role');
await db.exec('rollback');
check(
  'a tenant session sees the fleet — because the fleet is not tenant data, and no tenant route reads it',
  visibleToTenant >= 1,
  `count = ${visibleToTenant}`,
);

console.log(
  `\nRESULT: ${failures === 0 ? 'PASS (every supervision guard is load-bearing)' : `FAIL (${failures} failed)`}`,
);
if (failures > 0) process.exit(1);
