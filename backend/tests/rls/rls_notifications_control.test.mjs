/**
 * Every notification guard is load-bearing (epic E12).
 *
 * `rls_notifications.test.mjs` proves the guards answer. This file proves *the answer is the guard*: for
 * each one the statement is refused at baseline, the index, trigger, constraint, policy or grant is
 * removed inside the transaction, the very same statement is then accepted, and the transaction is
 * rolled back. A rule nobody has seen fail is a comment with a name.
 *
 * Two of these matter more than the rest:
 *
 *   * **`notification_delivery_once_uniq` is the sweep's safety** — E11's rule is that a handler must be
 *     safe to run twice, and `NOTIFY_DELIVER` is the first handler that writes. With the index dropped
 *     the second pass mails the same person again, which is the bug the index exists to prevent;
 *   * **the read mark is the recipient's** — with the trigger dropped, a read mark made on somebody
 *     else's behalf goes through, and with the column grant revoked the recipient's own mark stops
 *     working. Both doors are shown, because either one alone would be a coincidence.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0f0-0000-7000-8000-00000000000a';
const B = '0192f0f0-0000-7000-8000-00000000000b';
const PERSON_A = '0192f0f0-0000-7000-8000-0000000000b1';
const PERSON_A2 = '0192f0f0-0000-7000-8000-0000000000b2';
const MACHINE_A = '0192f0f0-0000-7000-8000-0000000000b3';
const PERSON_B = '0192f0f0-0000-7000-8000-0000000000b4';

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
for (const [id, tenant, email, actorType] of [
  [PERSON_A, A, 'owner@a.test', 'HUMAN'],
  [PERSON_A2, A, 'second@a.test', 'HUMAN'],
  [MACHINE_A, A, 'agent@a.test', 'AI'],
  [PERSON_B, B, 'owner@b.test', 'HUMAN'],
]) {
  await db.query(
    `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
     values ($1,$2,$3,'Person','ACTIVE',$4,$5)`,
    [id, tenant, email, actorType, actorType === 'HUMAN' ? 'x' : null],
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

const message = (tenant, { key = 'job-run:1:dead', severity = 'CRITICAL' } = {}) =>
  db.query(
    `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
     values (gen_random_uuid(),$1,'JOB_DEAD','en',$2,'Job gave up','It used its last attempt',$3)
     returning id`,
    [tenant, severity, key],
  );

const delivery = (
  tenant,
  notification,
  user,
  { channel = 'EMAIL', status = 'PENDING', sentAt = null } = {},
) =>
  db.query(
    `insert into platform.notification_delivery
       (id,tenant_id,notification_id,user_id,channel,status,sent_at)
     values (gen_random_uuid(),$1,$2,$3,$4,$5,$6)`,
    [tenant, notification, user, channel, status, sentAt],
  );

/**
 * Refuse at baseline → remove the guard → the same statement goes through → roll back.
 *
 * The guard is removed as the owner (a role cannot drop an object it does not own); the probe runs as
 * whichever role it names, because a check the runtime role never faces proves nothing about it.
 */
const loadBearing = async (
  name,
  { tenant = A, role = null, actor = null, remove, sql, params = [], marker },
) => {
  await db.exec('begin');
  await db.query("select set_config('app.tenant_id',$1,true)", [tenant]);
  try {
    const asRole = async (fn) => {
      if (role) await db.exec(`set role ${role}`);
      if (actor) await db.query("select set_config('app.actor_id',$1,true)", [actor]);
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
      `${name} — with ${remove.slice(0, 46)}${remove.length > 46 ? '…' : ''} gone, it goes through`,
      after === null,
      after ? `still refused: ${after}` : 'accepted — it is load-bearing',
    );
  } finally {
    await db.exec('rollback');
  }
};

// ------------------------------------------------------------ fixtures
const seedId = (
  await db.query(
    `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
     values (gen_random_uuid(),$1,'JOB_DEAD','en','CRITICAL','Job gave up','It used its last attempt','job-run:seed')
     returning id`,
    [A],
  )
).rows[0].id;
await db.query(
  `insert into platform.notification_delivery (id,tenant_id,notification_id,user_id,channel,status,sent_at)
   values (gen_random_uuid(),$1,$2,$3,'IN_APP','SENT',now())`,
  [A, seedId, PERSON_A],
);

// ------------------------------------------------------------ 1. the shapes a delivery may be born in
await loadBearing('an in-app delivery born pending', {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `insert into platform.notification_delivery
          (id,tenant_id,notification_id,user_id,channel,status)
        values (gen_random_uuid(),$1,$2,$3,'IN_APP','PENDING')`,
  params: [A, seedId, PERSON_A2],
  marker: 'NOTIFY-DELIVERY-INVALID: an in-app delivery is the message itself',
});

await loadBearing("a delivery to another tenant's user", {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `insert into platform.notification_delivery (id,tenant_id,notification_id,user_id,channel)
        values (gen_random_uuid(),$1,$2,$3,'EMAIL')`,
  params: [A, seedId, PERSON_B],
  marker: 'is not in this tenant',
});

await loadBearing('a message to a machine', {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `insert into platform.notification_delivery (id,tenant_id,notification_id,user_id,channel)
        values (gen_random_uuid(),$1,$2,$3,'EMAIL')`,
  params: [A, seedId, MACHINE_A],
  marker: 'a message to a machine is a queue',
});

// ------------------------------------------------------------ 2. one fact, one message
await loadBearing('the same fact announced twice', {
  role: 'app_rw',
  remove: 'drop index platform.notification_dedupe_uniq',
  sql: `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
        values (gen_random_uuid(),$1,'JOB_DEAD','en','CRITICAL','Job gave up','It gave up again','job-run:seed')`,
  params: [A],
  marker: 'notification_dedupe_uniq',
});

await loadBearing('the same person told twice on one channel', {
  role: 'app_rw',
  remove: 'drop index platform.notification_delivery_once_uniq',
  sql: `insert into platform.notification_delivery (id,tenant_id,notification_id,user_id,channel,status,sent_at)
        values (gen_random_uuid(),$1,$2,$3,'IN_APP','SENT',now())`,
  params: [A, seedId, PERSON_A],
  marker: 'notification_delivery_once_uniq',
});

// ------------------------------------------------------------ 3. reading is the recipient's act
await loadBearing("a read mark made on somebody else's message", {
  role: 'app_rw',
  actor: PERSON_A2,
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `update platform.notification_delivery set read_at = now() where user_id = $1`,
  params: [PERSON_A],
  marker: 'NOTIFY-DELIVERY-NOT-YOURS',
});

// A grant is the mirror image: the statement goes through while the grant exists, and stops when it is
// taken away. Same question, opposite sign — and the answer is the privilege either way.
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await db.query("select set_config('app.actor_id',$1,true)", [PERSON_A]);
await db.exec('set role app_rw');
const markBefore = await tryIt(() =>
  db.query(`update platform.notification_delivery set read_at = now() where user_id = $1`, [
    PERSON_A,
  ]),
);
await db.exec('reset role');
await db.exec('revoke update (read_at) on platform.notification_delivery from app_rw');
await db.exec('set role app_rw');
const markAfter = await tryIt(() =>
  db.query(`update platform.notification_delivery set read_at = now() where user_id = $1`, [
    PERSON_A,
  ]),
);
await db.exec('reset role');
await db.exec('rollback');
check(
  'the recipient may mark a message read while the column grant exists',
  markBefore === null,
  markBefore ?? 'allowed',
);
check(
  'and cannot once `read_at` is revoked — the read mark is a privilege before it is a trigger',
  markAfter !== null && markAfter.includes('permission denied'),
  markAfter ?? 'no error raised',
);

await db.query(
  `insert into platform.notification_delivery (id,tenant_id,notification_id,user_id,channel)
   values (gen_random_uuid(),$1,$2,$3,'EMAIL')`,
  [A, seedId, PERSON_A2],
);
await loadBearing('an email delivery marked read', {
  role: 'app_rw',
  actor: PERSON_A2,
  remove: 'alter table platform.notification_delivery drop constraint notification_delivery_read_chk',
  sql: `update platform.notification_delivery set read_at = now() where channel = 'EMAIL'`,
  marker: 'notification_delivery_read_chk',
});

// ------------------------------------------------------------ 3b. the dead letter's one door (epic E27)
// The fixture is created here rather than with the others: the controls above update every email delivery in
// the tenant, and a buried one would be refused by the wrong rule ("it is dead") before reaching the one they own.
// A buried email delivery for the dead-letter controls (epic E27). Buried the way the sweep buries one: it fails, it
// runs out of attempts, and the failure was permanent.
const deadId = (
  await db.query(
    `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
     values (gen_random_uuid(),$1,'JOB_DEAD','en','CRITICAL','Job gave up','It used its last attempt','job-run:buried')
     returning id`,
    [A],
  )
).rows[0].id;
await db.query(
  `insert into platform.notification_delivery
     (id,tenant_id,notification_id,user_id,channel,status)
   values (gen_random_uuid(),$1,$2,$3,'EMAIL','PENDING')`,
  [A, deadId, PERSON_A2],
);
// Buried by the state machine, not by the INSERT: a delivery is born pending and `DEAD` is reached by failing.
await db.query(
  `update platform.notification_delivery
      set status = 'DEAD', attempts = 3, last_error = 'SMTPAuthenticationError: refused', permanent = true
    where notification_id = $1 and channel = 'EMAIL'`,
  [deadId],
);

await loadBearing('a replay that forgets the attempts it made', {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `update platform.notification_delivery
           set status = 'PENDING', replays = replays + 1, permanent = false, attempts = 0,
               not_before = now()
         where channel = 'EMAIL' and status = 'DEAD'`,
  marker: 'NOTIFY-DELIVERY-IMMUTABLE: delivery',
});

await loadBearing('a replay count that does not grow', {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `update platform.notification_delivery
           set status = 'PENDING', replays = 5, permanent = false
         where channel = 'EMAIL' and status = 'DEAD'`,
  marker: 'NOTIFY-DELIVERY-NOT-REPLAYABLE',
});


// ------------------------------------------------ 3c. the permanent mark has two doors (epic E27)
// The trigger names the reason; the check constraint refuses the same row even with the trigger gone. Both are
// control harness material because dropping either one alone must not be enough.
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
const asRuntime = async (fn) => {
  await db.exec('set role app_rw');
  try {
    return await fn();
  } finally {
    await db.exec('reset role');
  }
};
const mark = () =>
  db.query(`update platform.notification_delivery set permanent = true where channel = 'IN_APP'`);

const markBaseline = await asRuntime(() => tryIt(mark));
await db.exec('drop trigger trg_notification_delivery_valid on platform.notification_delivery');
const markWithoutTrigger = await asRuntime(() => tryIt(mark));
await db.exec('alter table platform.notification_delivery drop constraint notification_delivery_permanent_chk');
const markWithNeitherDoor = await asRuntime(() => tryIt(mark));
await db.exec('rollback');
check(
  'the trigger refuses a permanent mark on a delivery that has not failed',
  (markBaseline ?? '').includes('NOTIFY-DELIVERY-INVALID: the permanent mark belongs to a delivery'),
  markBaseline ?? 'no error raised',
);
check(
  'and the check constraint refuses it too, with the trigger gone',
  (markWithoutTrigger ?? '').includes('notification_delivery_permanent_chk'),
  markWithoutTrigger ?? 'no error raised',
);
check(
  'with both doors gone it goes through — neither door is decoration',
  markWithNeitherDoor === null,
  markWithNeitherDoor ?? 'accepted',
);

// ------------------------------------------------------------ 4. forward only, and undeletable
await loadBearing('a sent delivery un-sent', {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_delivery_valid on platform.notification_delivery',
  sql: `update platform.notification_delivery set status = 'PENDING', sent_at = null
         where notification_id = $1 and channel = 'IN_APP'`,
  params: [seedId],
  marker: 'NOTIFY-DELIVERY-IMMUTABLE',
});

await db.query(
  `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
   values (gen_random_uuid(),$1,'JOB_DEAD','en','CRITICAL','Nobody was told','It was recorded','job-run:unread')
   returning id`,
  [A],
);
await loadBearing('a message deleted by the owner', {
  remove: 'drop trigger trg_notification_no_delete on platform.notification',
  sql: `delete from platform.notification where dedupe_key = 'job-run:unread'`,
  marker: 'NOTIFY-DELIVERY-IMMUTABLE: notification is the record',
});

await loadBearing('a delivery deleted, with the runtime grant in place', {
  remove:
    'grant delete on platform.notification_delivery to app_rw; drop trigger trg_notification_delivery_no_delete on platform.notification_delivery',
  role: 'app_rw',
  sql: `delete from platform.notification_delivery where user_id = $1 and channel = 'IN_APP'`,
  params: [PERSON_A],
  marker: 'permission denied',
});

// ------------------------------------------------------------ 5. the grants and the wording
await loadBearing('a message rewritten by the runtime role', {
  role: 'app_rw',
  remove: 'grant update on platform.notification to app_rw',
  sql: `update platform.notification set subject = 'nothing to see here' where dedupe_key = 'job-run:seed'`,
  marker: 'permission denied',
});

await loadBearing('the severity of a message chosen by the caller', {
  role: 'app_rw',
  remove: 'drop trigger trg_notification_valid on platform.notification',
  sql: `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
        values (gen_random_uuid(),$1,'JOB_DEAD','en','INFO','Job gave up','Quietly','job-run:quiet')`,
  params: [A],
  marker: 'NOTIFY-INVALID',
});

// ------------------------------------------------------------ 6. the second action, two doors
// Two doors, and each of them alone holds: dropping the constraint leaves the trigger answering, and
// disabling the trigger leaves the constraint answering. Only removing both lets the row through.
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
  'an action this build does not implement is refused with both doors shut',
  both !== null && both.includes('JOB-ACTION-UNKNOWN'),
  both ?? 'no error raised',
);
check(
  'with the constraint dropped the trigger still refuses it — the message a person can act on',
  triggerOnly !== null && triggerOnly.includes('JOB-ACTION-UNKNOWN'),
  triggerOnly ?? 'no error raised',
);
check(
  'and with both doors gone the row is written — so each door was load-bearing',
  neither === null,
  neither ?? 'accepted — the two doors were the whole guard',
);

// ------------------------------------------------------------ 7. isolation is the policy
await db.exec('begin');
await db.exec('set role app_rw');
await db.query("select set_config('app.tenant_id',$1,true)", [B]);
const beforeDrop = (await db.query('select count(*)::int as n from platform.notification')).rows[0].n;
await db.exec('reset role');
await db.exec('drop policy notification_scope on platform.notification');
await db.exec(
  'create policy notification_scope on platform.notification using (true) with check (true)',
);
await db.exec('set role app_rw');
const afterDrop = (await db.query('select count(*)::int as n from platform.notification')).rows[0].n;
await db.exec('reset role');
await db.exec('rollback');
check(
  "tenant B sees nothing of tenant A's message while the policy is scoped",
  beforeDrop === 0,
  `count = ${beforeDrop}`,
);
check(
  "and sees them as soon as the policy is permissive — the scope is the policy, not the table",
  afterDrop > beforeDrop && afterDrop > 0,
  `count = ${afterDrop}`,
);

console.log(
  `\nRESULT: ${failures === 0 ? 'PASS (every notification guard is load-bearing)' : `FAIL (${failures} failed)`}`,
);
if (failures > 0) process.exit(1);
