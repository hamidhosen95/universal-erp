/**
 * Negative controls for the ledger (the evidence that the guards are what stop the abuse).
 *
 * For each control the guard is disabled *inside a transaction that is rolled back*, the
 * forbidden operation is shown to succeed while it is disabled, and the guard is then shown
 * to refuse the same operation again. Without this, "the ledger is immutable" is a claim
 * about a test rather than a statement about the software.
 *
 * Controls:
 *   A. disable the immutability trigger  -> a posted entry can be rewritten
 *   B. disable the balance trigger       -> an unbalanced entry can be posted
 *   C. disable the AI authority trigger  -> an AI actor can be granted the right to post
 *   D. replace the period-lock function  -> a trading entry can be written into a locked period
 *   E. replace the immutability guard    -> the lock's *second* door is shown to be the lock's, and to be
 *                                          exactly one transition wide (epic E21, defect D-89)
 *
 * Control D also proves the door epic E17 opened is *exactly* one entry wide: the function it replaces
 * admits a closing entry that names the locked period and is dated at its end, and refuses everything
 * else, including the three near-misses a wider exception would also have admitted.
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0aa-0000-7000-8000-00000000000a';
const ROLE_AI = '0192f0aa-0000-7000-8000-0000000000a2';
const USER_AI = '0192f0aa-0000-7000-8000-0000000000b2';
const ROLE_POSTER = '0192f0aa-0000-7000-8000-0000000000a3';

let failures = 0;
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
  `insert into platform.role (id,tenant_id,code,name,is_system) values ($1,$2,'AI_AGENT','AI agent',true),($3,$2,'POSTER','Poster',false)`,
  [ROLE_AI, A, ROLE_POSTER],
);
await db.query(
  `insert into platform.app_user (id,tenant_id,email,display_name,status,actor_type,password_hash)
   values ($1,$2,'agent@a.test','Agent A','ACTIVE','AI',null)`,
  [USER_AI, A],
);
await db.query(
  `insert into fin.account (id,tenant_id,code,name,account_type,normal_side,is_postable)
   values (gen_random_uuid(),$1,'1010','Cash','ASSET','DEBIT',true),
          (gen_random_uuid(),$1,'4000','Revenue','INCOME','CREDIT',true)`,
  [A],
);
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-11','2026-11-01','2026-11-30','OPEN')`,
  [A],
);
const accounts = (await db.query(`select id, code from fin.account where tenant_id=$1`, [A])).rows;
const cash = accounts.find((a) => a.code === '1010').id;
const revenue = accounts.find((a) => a.code === '4000').id;
const period = (await db.query(`select id from fin.fiscal_period where tenant_id=$1`, [A])).rows[0].id;

/** A posted entry that the controls will try to tamper with. */
const makePostedEntry = async (entryNo) => {
  await db.query(
    `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status)
     values (gen_random_uuid(),$1,$2,'2026-11-15',$3,'BDT','control entry','DRAFT')`,
    [A, entryNo, period],
  );
  const id = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=$2`, [A, entryNo])).rows[0]
    .id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,$3,100,0,'BDT'),(gen_random_uuid(),$1,$2,2,$4,0,100,'BDT')`,
    [A, id, cash, revenue],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [id]);
  return id;
};

const attempt = async (sql, params = []) => {
  try {
    await db.query(sql, params);
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
};

const entryId = await makePostedEntry(1);
console.log('# baseline: the guards are live\n');
const baselineEdit = await attempt(`update fin.journal_entry set description='tampered' where id=$1`, [entryId]);
check('baseline — editing a posted entry is refused', baselineEdit !== null, baselineEdit ?? 'no error');

// ---------------------------------------------------------------- control A
console.log('\n# control A: disable the immutability trigger\n');
await db.exec('begin');
await db.exec('drop trigger trg_entry_immutable on fin.journal_entry');
const withTriggerOff = await attempt(`update fin.journal_entry set description='tampered' where id=$1`, [entryId]);
const changed = (await db.query(`select description from fin.journal_entry where id=$1`, [entryId])).rows[0]
  .description;
check('with the trigger dropped, the same edit succeeds', withTriggerOff === null, withTriggerOff ?? 'edited');
check('and the posted entry really was rewritten', changed === 'tampered', `description=${changed}`);
await db.exec('rollback');
const afterRollback = await attempt(`update fin.journal_entry set description='tampered again' where id=$1`, [entryId]);
check('after rollback the guard is back and refuses again', afterRollback !== null, afterRollback ?? 'no error');
const restored = (await db.query(`select description from fin.journal_entry where id=$1`, [entryId])).rows[0]
  .description;
check('the entry is untouched in the committed state', restored === 'control entry', `description=${restored}`);

// ---------------------------------------------------------------- control B
console.log('\n# control B: disable the balance enforcement\n');
const unbalancedInsert = async () => {
  await db.query(
    `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status)
     values (gen_random_uuid(),$1,90,'2026-11-15',$2,'BDT','unbalanced control','DRAFT')`,
    [A, period],
  );
  const id = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=90`, [A])).rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,$3,100,0,'BDT'),(gen_random_uuid(),$1,$2,2,$4,0,90,'BDT')`,
    [A, id, cash, revenue],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [id]);
  return id;
};
const baselineUnbalanced = await attempt(`select 1`).then(async () => {
  await db.exec('begin');
  const err = await attempt(`select fin.assert_entry_balanced('00000000-0000-0000-0000-000000000000')`);
  await db.exec('rollback');
  return err;
});
check('baseline — the balance function exists', baselineUnbalanced === null);

await db.exec('begin');
await db.exec('drop trigger trg_line_balanced on fin.journal_line');
await db.exec('drop trigger trg_entry_balanced_on_post on fin.journal_entry');
const unbalancedOk = await attempt(`select 1`).then(async () => {
  try {
    await unbalancedInsert();
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
});
check('with the balance triggers dropped, an unbalanced entry posts', unbalancedOk === null, unbalancedOk ?? 'posted');
await db.exec('rollback');

const stillUnbalanced = await (async () => {
  await db.exec('begin');
  let message = null;
  try {
    await unbalancedInsert();
  } catch (e) {
    message = e.message.split('\n')[0];
  }
  await db.exec('rollback');
  return message;
})();
check(
  'after rollback the unbalanced entry is refused again',
  (stillUnbalanced ?? '').includes('FIN-ENTRY-UNBALANCED'),
  (stillUnbalanced ?? 'no error').slice(0, 80),
);

// ---------------------------------------------------------------- control C
console.log('\n# control C: disable the AI authority trigger\n');
const grantToAi = async () => {
  await db.query(
    `insert into platform.role_permission (tenant_id,role_id,permission_code) values ($1,$2,'finance.entry.post')`,
    [A, ROLE_POSTER],
  );
  await db.query(`insert into platform.user_role (tenant_id,user_id,role_id) values ($1,$2,$3)`, [A, USER_AI, ROLE_POSTER]);
};
const baselineAi = await (async () => {
  await db.exec('begin');
  let message = null;
  try {
    await grantToAi();
  } catch (e) {
    message = e.message.split('\n')[0];
  }
  await db.exec('rollback');
  return message;
})();
check('baseline — an AI actor cannot be given the right to post', (baselineAi ?? '').includes('AI-AUTHORITY-DENIED'),
  (baselineAi ?? 'no error').slice(0, 80));

await db.exec('begin');
await db.exec('drop trigger trg_user_role_ai_authority on platform.user_role');
const granted = await attempt(`select 1`).then(async () => {
  try {
    await grantToAi();
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
});
check('with the trigger dropped, the grant succeeds', granted === null, granted ?? 'granted');
await db.exec('rollback');

// ---------------------------------------------------------------- control D
console.log('\n# control D: the period lock, and the one door E17 opened\n');
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status,closed_at)
   values (gen_random_uuid(),$1,'2026-10','2026-10-01','2026-10-31','CLOSED',now())`,
  [A],
);
const lockedPeriod = (await db.query(`select id from fin.fiscal_period where tenant_id=$1 and code='2026-10'`, [A]))
  .rows[0].id;
const openPeriod = period;

const insertRawEntry = async (entryNo, date, periodId, sourceType = 'MANUAL', closes = null) =>
  attempt(
    `insert into fin.journal_entry
       (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,closes_period_id)
     values (gen_random_uuid(),$1,$2,$3,$4,'BDT','edge control','DRAFT',$5,$6)`,
    [A, entryNo, date, periodId, sourceType, closes],
  );

const tradingIntoLocked = await insertRawEntry(200, '2026-10-15', lockedPeriod);
check(
  'baseline — a trading entry cannot enter a locked period',
  (tradingIntoLocked ?? '').includes('FIN-PERIOD-CLOSED'),
  (tradingIntoLocked ?? 'no error').slice(0, 70),
);
const transferIntoLocked = await insertRawEntry(201, '2026-10-31', lockedPeriod, 'CLOSING', lockedPeriod);
check(
  'the transfer of a result may enter a locked period (E17)',
  transferIntoLocked === null,
  transferIntoLocked ?? 'accepted',
);
const midPeriodClosing = await insertRawEntry(202, '2026-10-15', lockedPeriod, 'CLOSING', lockedPeriod);
check(
  'a closing entry dated anywhere but the period end is still refused',
  (midPeriodClosing ?? '').includes('FIN-PERIOD-CLOSED'),
  (midPeriodClosing ?? 'no error').slice(0, 70),
);
const otherPeriodClosing = await insertRawEntry(203, '2026-10-31', lockedPeriod, 'CLOSING', openPeriod);
check(
  'a closing entry naming a different period is still refused',
  (otherPeriodClosing ?? '').includes('FIN-PERIOD-CLOSED'),
  (otherPeriodClosing ?? 'no error').slice(0, 70),
);
const tradingInOpen = await insertRawEntry(204, '2026-11-15', openPeriod);
check('the open period still admits trading, so the guard is not refusing everything', tradingInOpen === null,
  tradingInOpen ?? 'accepted');

await db.exec('begin');
await db.exec(`create or replace function fin.assert_period_open() returns trigger as $$
               begin return NEW; end; $$ language plpgsql`);
const withGuardOff = await insertRawEntry(205, '2026-10-15', lockedPeriod);
check('with the lock replaced by a permissive function, the trading entry posts', withGuardOff === null,
  withGuardOff ?? 'posted');
await db.exec('rollback');
const afterRestore = await insertRawEntry(206, '2026-10-15', lockedPeriod);
check(
  'after rollback the lock is back and refuses again',
  (afterRestore ?? '').includes('FIN-PERIOD-CLOSED'),
  (afterRestore ?? 'no error').slice(0, 70),
);

// ---------------------------------------------------------------- control E
console.log('\n# control E: the second door — recording a reversal (E21)\n');

// A month that is posted into while open, then closed; the reversal that names it lives in November.
await db.query(
  `insert into fin.fiscal_period (id,tenant_id,code,starts_on,ends_on,status)
   values (gen_random_uuid(),$1,'2026-09','2026-09-01','2026-09-30','OPEN')`,
  [A],
);
const september = (await db.query(`select id from fin.fiscal_period where tenant_id=$1 and code='2026-09'`, [A]))
  .rows[0].id;
const insertTrading = async (entryNo) => {
  await db.query(
    `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status)
     values (gen_random_uuid(),$1,$2,'2026-09-15',$3,'BDT','second door control','DRAFT')`,
    [A, entryNo, september],
  );
  const id = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=$2`, [A, entryNo]))
    .rows[0].id;
  await db.query(
    `insert into fin.journal_line (id,tenant_id,entry_id,line_no,account_id,debit,credit,currency)
     values (gen_random_uuid(),$1,$2,1,$3,90,0,'BDT'),(gen_random_uuid(),$1,$2,2,$4,0,90,'BDT')`,
    [A, id, cash, revenue],
  );
  await db.query(`update fin.journal_entry set status='POSTED', posted_at=now() where id=$1`, [id]);
  return id;
};
const doorEntry = await insertTrading(300);
const evidenceEntry = await insertTrading(301);
await db.query(`update fin.fiscal_period set status='CLOSED', closed_at=now() where id=$1`, [september]);
await db.query(
  `insert into fin.journal_entry (id,tenant_id,entry_no,entry_date,period_id,currency,description,status,source_type,reversal_of_id,posted_at)
   values (gen_random_uuid(),$1,302,'2026-11-02',$2,'BDT','Reversal of 301','POSTED','REVERSAL',$3,now())`,
  [A, openPeriod, evidenceEntry],
);
const evidenceReversal = (await db.query(`select id from fin.journal_entry where tenant_id=$1 and entry_no=302`, [A]))
  .rows[0].id;

const baselineUnevidenced = await attempt(
  `update fin.journal_entry set status='REVERSED', reversed_by_id=gen_random_uuid() where id=$1`,
  [evidenceEntry],
);
check(
  'baseline — a mark that names nothing is refused',
  (baselineUnevidenced ?? '').includes('FIN-ENTRY-IMMUTABLE'),
  (baselineUnevidenced ?? 'no error').slice(0, 80),
);
const baselineRecorded = await attempt(
  `update fin.journal_entry set status='REVERSED', reversed_by_id=$1 where id=$2`,
  [evidenceReversal, evidenceEntry],
);
check('baseline — the evidenced mark is admitted into the locked month (E21)', baselineRecorded === null,
  baselineRecorded ?? 'recorded');

// With the immutability guard replaced by a permissive function, the *lock* alone decides — which is the
// point: the two triggers state different rules and neither may lean on the other.
await db.exec('begin');
await db.exec(`create or replace function fin.guard_entry_immutable() returns trigger as $$
               begin return NEW; end; $$ language plpgsql`);
const doorAlone = await attempt(
  `update fin.journal_entry set status='REVERSED', reversed_by_id=$1 where id=$2`,
  [evidenceReversal, doorEntry],
);
check('with the guard off, the lock still admits the reversal mark, because the door is the lock', doorAlone === null,
  doorAlone ?? 'admitted');
const tamperedWithGuardOff = await attempt(
  `update fin.journal_entry set status='REVERSED', reversed_by_id=$1, description='rewritten' where id=$2`,
  [evidenceReversal, doorEntry],
);
check(
  'with the guard off, the lock still refuses a mark that rewrites the description',
  (tamperedWithGuardOff ?? '').includes('FIN-PERIOD-CLOSED'),
  (tamperedWithGuardOff ?? 'no error').slice(0, 80),
);
await db.exec('rollback');
const afterGuardRestored = await attempt(
  `update fin.journal_entry set status='REVERSED', reversed_by_id=gen_random_uuid() where id=$1`,
  [doorEntry],
);
check(
  'after rollback the guard is back and an unevidenced mark is refused again',
  (afterGuardRestored ?? '').includes('FIN-ENTRY-IMMUTABLE'),
  (afterGuardRestored ?? 'no error').slice(0, 80),
);

console.log(`\n${failures === 0 ? 'RESULT: PASS (every guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
