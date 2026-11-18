/**
 * The notification record's invariants on the canonical DDL (epic E12).
 *
 * The same SQL the migration applies, on the same engine, with no service in the way. The order is the
 * order of the claims in ADR-0021:
 *
 *   1. **the record fails closed and is RLS-forced** — without tenant context nothing is visible, and
 *      the runtime role cannot write a message into a tenant it is not;
 *   2. **one fact is one message** — `notification_dedupe_uniq` is what makes the nightly loop safe to
 *      repeat, and `notification_delivery_once_uniq` is what makes the sweep safe to run twice;
 *   3. **a delivery is one person, one message, one channel** — an in-app delivery is born sent, an
 *      email born pending, and neither can be addressed to another tenant's user or to a machine;
 *   4. **reading is the recipient's act** — the read mark is refused unless `app.actor_id` is the
 *      person the delivery is addressed to, so the rule holds for a script that never loaded the API;
 *   5. **a delivery moves forward only** — a sent delivery cannot be un-sent, attempts cannot fall, a
 *      dead delivery is frozen, and who was told cannot be rewritten;
 *   6. **the grants are the shape of the record** — no DELETE, no UPDATE on a message, and exactly six
 *      mutable columns on a delivery. A grant that quietly grew is how "the record is honest" becomes
 *      a comment;
 *   7. **the scheduler's second action is admitted by both doors** — the trigger and the constraint
 *      accept `NOTIFY_DELIVER` and still refuse an action this build does not implement.
 *   8. **the dead letter has one door (epic E27)** — a buried delivery may become `PENDING` again by
 *      counting itself in `replays` and clearing the permanent mark, and by nothing else: not un-sent,
 *      not sent, not recounted while live, and not marked permanent before the transport buried it.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0ef-0000-7000-8000-00000000000a';
const B = '0192f0ef-0000-7000-8000-00000000000b';
const PERSON_A = '0192f0ef-0000-7000-8000-0000000000b1';
const PERSON_A2 = '0192f0ef-0000-7000-8000-0000000000b2';
const MACHINE_A = '0192f0ef-0000-7000-8000-0000000000b3';
const PERSON_B = '0192f0ef-0000-7000-8000-0000000000b4';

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
    // A machine has no password: `app_user_ai_no_password_chk` is the door that keeps an agent from
    // being logged in as, and this fixture walks through it rather than around it.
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

/** A message written with the wording of a template this build ships. */
const message = (tenant, { key = 'job-run:1:dead', severity = 'CRITICAL' } = {}) =>
  db.query(
    `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
     values (gen_random_uuid(),$1,'JOB_DEAD','en',$2,'Job gave up','It used its last attempt',$3)
     returning id`,
    [tenant, severity, key],
  );

const messageId = async (tenant, options = {}) => (await message(tenant, options)).rows[0].id;

const delivery = (
  tenant,
  notification,
  user,
  { channel = 'EMAIL', status = 'PENDING', sentAt = null, readAt = null } = {},
) =>
  db.query(
    `insert into platform.notification_delivery
       (id,tenant_id,notification_id,user_id,channel,status,sent_at,read_at)
     values (gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7)`,
    [tenant, notification, user, channel, status, sentAt, readAt],
  );

// ------------------------------------------------------------ 1. fail closed, RLS forced
for (const table of ['notification', 'notification_delivery']) {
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
  'without tenant context no message is visible',
  'select count(*)::int as n from platform.notification',
  [],
  (v) => v.n === 0,
);
await expectValue(
  'and no delivery either',
  'select count(*)::int as n from platform.notification_delivery',
  [],
  (v) => v.n === 0,
);

await asActor(A, PERSON_A, async () => {
  const id = await messageId(A);
  await delivery(A, id, PERSON_A, { channel: 'IN_APP', status: 'SENT', sentAt: 'now()' });
  await expectValue(
    'a tenant sees its own message',
    'select count(*)::int as n from platform.notification',
    [],
    (v) => v.n === 1,
  );
  await expectRejected(
    'and cannot write a message into another tenant',
    () => message(B, { key: 'smuggled' }),
    'row-level security',
  );
  await expectRejected(
    'nor deliver into another tenant',
    () => delivery(B, id, PERSON_A),
    'NOTIFY-DELIVERY-INVALID',
  );
});

await asActor(B, PERSON_B, async () => {
  await expectValue(
    "the other tenant sees nothing of the first tenant's record",
    'select count(*)::int as n from platform.notification',
    [],
    (v) => v.n === 0,
  );
  await expectValue(
    'nor its deliveries',
    'select count(*)::int as n from platform.notification_delivery',
    [],
    (v) => v.n === 0,
  );
});

// ------------------------------------------------------------ 2. one fact, one message
await asActor(A, PERSON_A, async () => {
  await expectRejected(
    'the same fact announced twice is one message',
    () => message(A, { key: 'job-run:1:dead' }),
    'notification_dedupe_uniq',
  );

  const id = await messageId(A, { key: 'job-run:2:dead' });
  await delivery(A, id, PERSON_A);
  await expectRejected(
    'one person is told once per channel',
    () => delivery(A, id, PERSON_A),
    'notification_delivery_once_uniq',
  );
  await expectValue(
    'but the same person may be told on another channel',
    `select count(*)::int as n from platform.notification_delivery
      where notification_id = $1 and user_id = $2`,
    [id, PERSON_A],
    (v) => v.n === 1,
  );
  await delivery(A, id, PERSON_A, { channel: 'IN_APP', status: 'SENT', sentAt: 'now()' });
  await expectValue(
    'and the second channel is a second delivery',
    `select count(*)::int as n from platform.notification_delivery where notification_id = $1`,
    [id],
    (v) => v.n === 2,
  );
});

// ------------------------------------------------------------ 3. the shapes of a delivery
await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:3:dead' });

  await expectRejected(
    'an in-app delivery is born sent, not pending',
    () => delivery(A, id, PERSON_A, { channel: 'IN_APP', status: 'PENDING' }),
    'NOTIFY-DELIVERY-INVALID: an in-app delivery is the message itself',
  );
  await expectRejected(
    'an email is created pending, not sent',
    () => delivery(A, id, PERSON_A, { status: 'SENT', sentAt: 'now()' }),
    'NOTIFY-DELIVERY-INVALID: an email is created pending',
  );
  await expectRejected(
    "a delivery cannot be addressed to another tenant's user",
    () => delivery(A, id, PERSON_B),
    'is not in this tenant',
  );
  await expectRejected(
    'nor to a machine — the scheduler is already a queue',
    () => delivery(A, id, MACHINE_A),
    'a message to a machine is a queue',
  );

  await expectRejected(
    'an unknown wording is refused at the message',
    () =>
      db.query(
        `insert into platform.notification (id,tenant_id,template_code,locale,severity,subject,body,dedupe_key)
         values (gen_random_uuid(),$1,'SEND_EVERYBODY_A_COPY','en','INFO','Hi','Hello','k1')`,
        [A],
      ),
    'NOTIFY-TEMPLATE-UNKNOWN',
  );
  await expectRejected(
    'and the template decides how loud the message is',
    () => message(A, { key: 'k2', severity: 'INFO' }),
    'NOTIFY-INVALID',
  );
});

// An email cannot be read: only a message that exists in an inbox has a read mark to make.
await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:3:read' });
  await delivery(A, id, PERSON_A);
});
await asActor(A, PERSON_A, async () => {
  await expectRejected(
    'an email cannot be marked read — only an in-app message exists to be read',
    () => db.query(`update platform.notification_delivery set read_at = now() where channel = 'EMAIL'`),
    'notification_delivery_read_chk',
  );
});

// ------------------------------------------------------------ 4. reading is the recipient's act
await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:4:dead' });
  await delivery(A, id, PERSON_A, { channel: 'IN_APP', status: 'SENT', sentAt: 'now()' });
  await delivery(A, id, PERSON_A2, { channel: 'IN_APP', status: 'SENT', sentAt: 'now()' });
});

await asActor(A, PERSON_A, async () => {
  await expectValue(
    'the recipient may mark their own message read',
    `update platform.notification_delivery set read_at = now()
      where user_id = $1 and channel = 'IN_APP' returning read_at`,
    [PERSON_A],
    (v) => v.read_at !== null,
  );
});

await asActor(A, null, async () => {
  await expectRejected(
    'a read mark with nobody asking is refused',
    () => db.query(`update platform.notification_delivery set read_at = now() where user_id = $1`, [
      PERSON_A2,
    ]),
    'NOTIFY-DELIVERY-NOT-YOURS',
  );
});

await asActor(A, PERSON_A2, async () => {
  await expectRejected(
    "and a read mark on somebody else's message is refused",
    () => db.query(`update platform.notification_delivery set read_at = now() where user_id = $1`, [
      PERSON_A,
    ]),
    'NOTIFY-DELIVERY-NOT-YOURS',
  );
  await expectValue(
    'while the second recipient may read their own',
    `update platform.notification_delivery set read_at = now() where user_id = $1 returning read_at`,
    [PERSON_A2],
    (v) => v.read_at !== null,
  );
});

// ------------------------------------------------------------ 5. forward only
await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:5:dead' });
  await delivery(A, id, PERSON_A, { channel: 'IN_APP', status: 'SENT', sentAt: 'now()' });

  await expectRejected(
    'a sent delivery cannot be un-sent',
    () =>
      db.query(
        `update platform.notification_delivery set status = 'PENDING', sent_at = null
          where notification_id = $1 and channel = 'IN_APP'`,
        [id],
      ),
    'NOTIFY-DELIVERY-IMMUTABLE: delivery',
  );
  await expectRejected(
    "who was told is outside the grant, so the trigger never has to answer",
    () =>
      db.query(`update platform.notification_delivery set user_id = $1 where notification_id = $2`, [
        PERSON_A2,
        id,
      ]),
    'permission denied',
  );
});

await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:6:dead' });
  await delivery(A, id, PERSON_A);
  await expectValue(
    'an email delivery is sent by moving it forward',
    `update platform.notification_delivery
        set status = 'SENT', sent_at = now(), attempts = 4
      where notification_id = $1 and channel = 'EMAIL'
      returning attempts`,
    [id],
    (v) => v.attempts === 4,
  );
  await expectRejected(
    'but a sent delivery cannot forget the attempts it made',
    () =>
      db.query(
        `update platform.notification_delivery set attempts = 0
          where notification_id = $1 and channel = 'EMAIL'`,
        [id],
      ),
    'NOTIFY-DELIVERY-IMMUTABLE: delivery',
  );
});

// A delivery is buried by retrying it, not by writing it dead: the trigger refuses to create one.
await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:7:dead' });
  await delivery(A, id, PERSON_A);
  await expectRejected(
    'a delivery cannot be created already dead — it is reached by retrying',
    () =>
      db.query(
        `insert into platform.notification_delivery
           (id,tenant_id,notification_id,user_id,channel,status,attempts,last_error)
         values (gen_random_uuid(),$1,$2,$3,'EMAIL','DEAD',3,'smtp: connection refused')`,
        [A, id, PERSON_A],
      ),
    'NOTIFY-DELIVERY-INVALID: an email is created pending',
  );
  await db.query(
    `update platform.notification_delivery
        set status = 'DEAD', attempts = 3, last_error = 'smtp: connection refused'
      where notification_id = $1 and channel = 'EMAIL'`,
    [id],
  );
  await expectRejected(
    'a dead delivery is frozen — it is the record of the failure',
    () =>
      db.query(
        `update platform.notification_delivery set last_error = 'covered up' where status = 'DEAD'`,
      ),
    'NOTIFY-DELIVERY-IMMUTABLE: delivery',
  );
});

// ------------------------------------------------------------ 6. the grants are the shape
await expectValue(
  'the runtime role may not delete a message',
  `select has_table_privilege('app_rw','platform.notification','DELETE') as ok`,
  [],
  (v) => v.ok === false,
);
await expectValue(
  'nor a delivery',
  `select has_table_privilege('app_rw','platform.notification_delivery','DELETE') as ok`,
  [],
  (v) => v.ok === false,
);
await expectValue(
  'the runtime role may not update a message at all',
  `select has_column_privilege('app_rw','platform.notification','subject','UPDATE') as ok`,
  [],
  (v) => v.ok === false,
);
await expectValue(
  'and on a delivery may update the eight columns the sweep and a replay need',
  `select
     has_column_privilege('app_rw','platform.notification_delivery','status','UPDATE') as status,
     has_column_privilege('app_rw','platform.notification_delivery','attempts','UPDATE') as attempts,
     has_column_privilege('app_rw','platform.notification_delivery','not_before','UPDATE') as not_before,
     has_column_privilege('app_rw','platform.notification_delivery','sent_at','UPDATE') as sent_at,
     has_column_privilege('app_rw','platform.notification_delivery','read_at','UPDATE') as read_at,
     has_column_privilege('app_rw','platform.notification_delivery','last_error','UPDATE') as last_error,
     has_column_privilege('app_rw','platform.notification_delivery','replays','UPDATE') as replays,
     has_column_privilege('app_rw','platform.notification_delivery','permanent','UPDATE') as permanent,
     has_column_privilege('app_rw','platform.notification_delivery','channel','UPDATE') as channel,
     has_column_privilege('app_rw','platform.notification_delivery','user_id','UPDATE') as user_id`,
  [],
  (v) =>
    v.status && v.attempts && v.not_before && v.sent_at && v.read_at && v.last_error && v.replays &&
    v.permanent && !v.channel && !v.user_id,
);

await asActor(A, PERSON_A, async () => {
  await expectRejected(
    'an UPDATE on a message is a permission error, not a trigger',
    () => db.query(`update platform.notification set subject = 'rewritten'`),
    'permission denied',
  );
  await expectRejected(
    'and the channel of a delivery is outside the grant',
    () => db.query(`update platform.notification_delivery set channel = 'EMAIL' where channel = 'IN_APP'`),
    'permission denied',
  );
  await expectRejected(
    'a DELETE is refused before any trigger is reached',
    () => db.query(`delete from platform.notification_delivery`),
    'permission denied',
  );
  await expectValue(
    'but the sweep may move a delivery forward',
    `update platform.notification_delivery
        set status = 'FAILED', attempts = attempts + 1, last_error = 'smtp: timeout',
            not_before = now() + interval '1 minute'
      where channel = 'EMAIL' and status = 'PENDING'
      returning status`,
    [],
    (v) => v.status === 'FAILED',
  );
});

// As the owner — which is still subject to RLS, both tables being forced — DELETE is the trigger's.
await db.exec('begin');
await db.query("select set_config('app.tenant_id',$1,true)", [A]);
await expectRejected(
  'the record cannot be deleted even by the owner',
  () => db.query(`delete from platform.notification where dedupe_key = 'job-run:1:dead'`),
  'NOTIFY-DELIVERY-IMMUTABLE: notification is the record',
);
await expectRejected(
  'nor a delivery',
  () => db.query(`delete from platform.notification_delivery where channel = 'IN_APP'`),
  'NOTIFY-DELIVERY-IMMUTABLE',
);
await db.exec('rollback');

// ------------------------------------------------------------ 7. the second action, two doors
await expectValue(
  'the scheduler admits the sweep as an action',
  `select platform.is_known_job_action('NOTIFY_DELIVER') as ok,
          platform.is_known_job_action('SEND_INVOICES') as no`,
  [],
  (v) => v.ok === true && v.no === false,
);
await asActor(A, PERSON_A, async () => {
  await expectValue(
    'a NOTIFY_DELIVER job can be declared',
    `insert into platform.job (id,tenant_id,code,name,action,schedule_kind,interval_seconds,next_run_at)
     values (gen_random_uuid(),$1,'notify.dispatch','Dispatch notifications','NOTIFY_DELIVER','INTERVAL',300,now())
     returning action`,
    [A],
    (v) => v.action === 'NOTIFY_DELIVER',
  );
  await expectRejected(
    'and an action this build does not implement is still refused',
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
  'the constraint refuses it too, with the trigger out of the way',
  `select pg_get_constraintdef(oid) as def from pg_constraint
     where conname = $1 and conrelid = \'platform.job\'::regclass`,
  ['job_action_chk'],
  (v) => v.def.includes('NOTIFY_DELIVER') && v.def.includes('CONTROL_RECONCILE'),
);

// ------------------------------------------------------------ 8. the sweep's query and indexes
await expectValue(
  'the sweep has an index for what it asks',
  `select indexdef from pg_indexes where schemaname='platform' and indexname=$1`,
  ['notification_delivery_queue_idx'],
  (v) => v.indexdef.includes("status, not_before") && v.indexdef.includes("channel = 'EMAIL'"),
);
await expectValue(
  'the inbox has one for the question it asks',
  `select indexdef from pg_indexes where schemaname='platform' and indexname=$1`,
  ['notification_delivery_inbox_idx'],
  (v) => v.indexdef.includes('tenant_id, user_id, channel, sent_at DESC'),
);
await expectValue(
  'the wording is seeded, global and readable',
  `select count(*)::int as n from platform.notification_template
    where locale = $1 and code in ('JOB_FAILED', 'JOB_DEAD')`,
  ['en'],
  // Two codes, not two rows: E13 added a third template, and a harness that counted rows would have
  // failed on an epic that added wording rather than on a defect.
  (v) => v.n === 2,
);
await asActor(A, PERSON_A, async () => {
  const id = await messageId(A, { key: 'job-run:40:dead' });
  await delivery(A, id, PERSON_A);
  await expectValue(
    'a due email delivery is what the sweep finds',
    `select count(*)::int as n from platform.notification_delivery
      where notification_id = $1 and status in ('PENDING','FAILED')
        and channel = 'EMAIL' and not_before <= now()`,
    [id],
    (v) => v.n === 1,
  );
  await expectRejected(
    'and the runtime role cannot add wording of its own',
    () =>
      db.query(
        `insert into platform.notification_template (code,locale,severity,subject,body,description)
         values ('MADE_UP','en','INFO','Hi','Hello','nope')`,
      ),
    'permission denied',
  );
});

// ------------------------------------------------------------ 8. the dead letter's one door (epic E27)
const bury = async (tenant, key) => {
  const id = await messageId(tenant, { key });
  await delivery(tenant, id, PERSON_A);
  await db.query(
    `update platform.notification_delivery
        set status = 'DEAD', attempts = 3, last_error = 'SMTPAuthenticationError: refused', permanent = true
      where notification_id = $1 and channel = 'EMAIL'`,
    [id],
  );
  return (await db.query(
    `select id from platform.notification_delivery where notification_id = $1 and channel = 'EMAIL'`,
    [id],
  )).rows[0].id;
};

await asActor(A, PERSON_A, async () => {
  const deadId = await bury(A, 'job-run:50:dead');

  await expectRejected(
    'a replay must count itself',
    () =>
      db.query(
        `update platform.notification_delivery set status = 'PENDING', not_before = now() where id = $1`,
        [deadId],
      ),
    'NOTIFY-DELIVERY-NOT-REPLAYABLE',
  );
  await expectRejected(
    'a replay may not become a send',
    () =>
      db.query(
        `update platform.notification_delivery
            set status = 'SENT', sent_at = now(), replays = replays + 1, permanent = false
          where id = $1`,
        [deadId],
      ),
    'NOTIFY-DELIVERY-IMMUTABLE',
  );
  await expectRejected(
    'a replay keeps the permanent mark until it is cleared',
    () =>
      db.query(
        `update platform.notification_delivery
            set status = 'PENDING', replays = replays + 1, not_before = now()
          where id = $1`,
        [deadId],
      ),
    'NOTIFY-DELIVERY-NOT-REPLAYABLE',
  );
  await expectRejected(
    'a replay cannot rewrite what was already tried',
    () =>
      db.query(
        `update platform.notification_delivery
            set status = 'PENDING', replays = replays + 1, attempts = 0, permanent = false,
                not_before = now()
          where id = $1`,
        [deadId],
      ),
    'NOTIFY-DELIVERY-IMMUTABLE',
  );

  await expectValue(
    'the door out of the dead letter is DEAD -> PENDING, counted, the failure kept',
    `update platform.notification_delivery
        set status = 'PENDING', replays = replays + 1, permanent = false, not_before = now()
      where id = $1
      returning status, attempts, replays, permanent, last_error`,
    [deadId],
    (v) =>
      v.status === 'PENDING' && v.attempts === 3 && v.replays === 1 &&
      v.permanent === false && v.last_error.startsWith('SMTPAuthenticationError'),
  );
  await expectValue(
    'and the row is due again, so the sweep finds it',
    `select count(*)::int as n from platform.notification_delivery
      where id = $1 and status = 'PENDING' and not_before <= now()`,
    [deadId],
    (v) => v.n === 1,
  );

  const liveId = await messageId(A, { key: 'job-run:51:live' });
  await delivery(A, liveId, PERSON_A);
  await expectRejected(
    'a delivery that is not buried cannot count a replay',
    () =>
      db.query(
        `update platform.notification_delivery set replays = replays + 1, permanent = false
          where notification_id = $1 and channel = 'EMAIL'`,
        [liveId],
      ),
    'NOTIFY-DELIVERY-NOT-REPLAYABLE',
  );
  await expectRejected(
    'and cannot wear the permanent mark before the transport buried it',
    () =>
      db.query(
        `update platform.notification_delivery set permanent = true
          where notification_id = $1 and channel = 'EMAIL'`,
        [liveId],
      ),
    'NOTIFY-DELIVERY-INVALID',
  );
  await expectRejected(
    'a delivery cannot be born with a replay count',
    () =>
      db.query(
        `insert into platform.notification_delivery
           (id,tenant_id,notification_id,user_id,channel,status,replays)
         values (gen_random_uuid(),$1,$2,$3,'EMAIL','PENDING',1)`,
        [A, liveId, PERSON_A2],
      ),
    'NOTIFY-DELIVERY-INVALID',
  );
  await expectRejected(
    'nor born wearing the permanent mark',
    () =>
      db.query(
        `insert into platform.notification_delivery
           (id,tenant_id,notification_id,user_id,channel,status,permanent)
         values (gen_random_uuid(),$1,$2,$3,'EMAIL','PENDING',true)`,
        [A, liveId, PERSON_A2],
      ),
    'NOTIFY-DELIVERY-INVALID',
  );
  await expectRejected(
    'a dead delivery still cannot be edited around the door',
    () => db.query(`update platform.notification_delivery set last_error = 'covered up' where status = 'DEAD'`),
    'NOTIFY-DELIVERY-IMMUTABLE',
  );
});

console.log(`\nRESULT: ${failures === 0 ? 'PASS (the notification record holds its shape)' : `FAIL (${failures} failed)`}`);
if (failures > 0) process.exit(1);
