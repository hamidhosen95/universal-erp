/**
 * Negative controls for notes, schedules and the package (epic E04d).
 *
 * Each control disables one guard inside a transaction that is rolled back, shows the
 * forbidden state becomes reachable while it is off, and shows it is refused again afterwards.
 * Without this, "a schedule always has a caption" would be a claim about a test rather than a
 * statement about the software.
 *
 *   A. drop trg_note_section_valid        -> a note explains the other statement's caption and
 *                                            two schedules fight over one caption
 *   B. drop trg_note_sections_guard       -> a schedule note is left explaining nothing
 *   C. drop note_body_chk                 -> a policy note carries no text (an empty disclosure)
 *   D. drop note_code_uniq                -> two notes share a code, so a cross-reference
 *                                            cannot say which one it means
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');
const A = '0192f0aa-0000-7000-8000-00000000000a';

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
  `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order)
   values (gen_random_uuid(),$1,'BS','BS-ASSET-CURRENT','Current assets','DEBIT',20),
          (gen_random_uuid(),$1,'PL','PL-INCOME','Operating income','CREDIT',10)`,
  [A],
);
const sections = (await db.query(`select id, code from fin.statement_section where tenant_id=$1`, [A])).rows;
const sectionOf = (code) => sections.find((s) => s.code === code).id;

const attempt = async (sql, params = []) => {
  try {
    await db.query(sql, params);
    return null;
  } catch (e) {
    return e.message.split('\n')[0];
  }
};

const insertNote = `insert into fin.note (id,tenant_id,code,title,kind,body,applies_to,sort_order)
                    values (gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7) returning id`;
const link = `insert into fin.note_section (tenant_id,note_id,section_id) values ($1,$2,$3)`;

const bsNote = (
  await db.query(insertNote, [A, 'N-01', 'Current assets policy', 'POLICY', 'text', 'BS', 10])
).rows[0].id;

// ------------------------------------------------------------------- control A
console.log('# control A: disable the cross-reference trigger\n');
const crossStatement = await attempt(link, [A, bsNote, sectionOf('PL-INCOME')]);
check(
  'baseline — a BS note cannot explain a P&L caption',
  (crossStatement ?? '').includes('FIN-NOTE-SECTION-MISMATCH'),
  (crossStatement ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('drop trigger trg_note_section_valid on fin.note_section');
const linkedAcross = await attempt(link, [A, bsNote, sectionOf('PL-INCOME')]);
check('with the trigger dropped, the note spans both statements', linkedAcross === null, linkedAcross ?? 'linked');
const spanning = (
  await db.query(
    `select count(*)::int n from fin.note_section ns
       join fin.statement_section s on s.id = ns.section_id
      where ns.note_id = $1 and s.statement = 'PL'`,
    [bsNote],
  )
).rows[0].n;
check('and a balance-sheet note now carries a profit-and-loss caption', spanning === 1, `links=${spanning}`);

// a schedule for the same caption, twice over, is reachable too with the trigger gone
const scheduleA = (await db.query(insertNote, [A, 'N-10', 'Assets', 'SCHEDULE', null, 'BS', 20])).rows[0].id;
await db.query(link, [A, scheduleA, sectionOf('BS-ASSET-CURRENT')]);
const scheduleB = (await db.query(insertNote, [A, 'N-11', 'Assets again', 'SCHEDULE', null, 'BS', 30])).rows[0].id;
const duplicate = await attempt(link, [A, scheduleB, sectionOf('BS-ASSET-CURRENT')]);
check('with the trigger dropped, two schedules share one caption', duplicate === null, duplicate ?? 'duplicated');
await db.exec('rollback');
const afterTrigger = await attempt(link, [A, bsNote, sectionOf('PL-INCOME')]);
check(
  'after rollback the guard refuses again',
  (afterTrigger ?? '').includes('FIN-NOTE-SECTION-MISMATCH'),
  (afterTrigger ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control B
console.log('\n# control B: disable "a schedule keeps a caption"\n');
const scheduleNote = (
  await db.query(insertNote, [A, 'N-20', 'Assets schedule', 'SCHEDULE', null, 'BS', 40])
).rows[0].id;
await db.query(link, [A, scheduleNote, sectionOf('BS-ASSET-CURRENT')]);
const dropLast = `delete from fin.note_section where note_id=$1`;
const baselineDrop = await attempt(dropLast, [scheduleNote]);
check(
  'baseline — a schedule cannot lose its last caption',
  (baselineDrop ?? '').includes('FIN-NOTE-NO-SECTIONS'),
  (baselineDrop ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('drop trigger trg_note_sections_guard on fin.note_section');
const dropped = await attempt(dropLast, [scheduleNote]);
check('with the guard dropped, the schedule is emptied', dropped === null, dropped ?? 'emptied');
const links = (
  await db.query(`select count(*)::int n from fin.note_section where note_id=$1`, [scheduleNote])
).rows[0].n;
check('and a schedule note now explains nothing', links === 0, `links=${links}`);
await db.exec('rollback');
const afterDrop = await attempt(dropLast, [scheduleNote]);
check(
  'after rollback the guard refuses again',
  (afterDrop ?? '').includes('FIN-NOTE-NO-SECTIONS'),
  (afterDrop ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control C
console.log('\n# control C: disable "a policy note says something"\n');
const emptyPolicy = `insert into fin.note (id,tenant_id,code,title,kind,body,applies_to,sort_order)
                     values (gen_random_uuid(),$1,$2,$3,'POLICY',$4,'ANY',60)`;
const baselineBody = await attempt(emptyPolicy, [A, 'N-30', 'Empty', '   ']);
check(
  'baseline — a policy note without text is refused',
  (baselineBody ?? '').includes('note_body_chk'),
  (baselineBody ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('alter table fin.note drop constraint note_body_chk');
const blank = await attempt(emptyPolicy, [A, 'N-31', 'Empty', '   ']);
check('with the check dropped, an empty disclosure is stored', blank === null, blank ?? 'stored');
await db.exec('rollback');
const afterBody = await attempt(emptyPolicy, [A, 'N-32', 'Empty', '   ']);
check(
  'after rollback the rule refuses again',
  (afterBody ?? '').includes('note_body_chk'),
  (afterBody ?? 'no error').slice(0, 90),
);

// ------------------------------------------------------------------- control D
console.log('\n# control D: disable "a note code is unique"\n');
const baselineCode = await attempt(insertNote, [A, 'N-01', 'Duplicate', 'POLICY', 'text', 'ANY', 70]);
check(
  'baseline — two notes cannot share a code',
  (baselineCode ?? '').includes('note_code_uniq'),
  (baselineCode ?? 'no error').slice(0, 90),
);

await db.exec('begin');
await db.exec('alter table fin.note drop constraint note_code_uniq');
const duplicated = await attempt(insertNote, [A, 'N-01', 'Duplicate', 'POLICY', 'text', 'ANY', 70]);
check('with the constraint dropped, two notes share a code', duplicated === null, duplicated ?? 'duplicated');
const sameCode = (
  await db.query(`select count(*)::int n from fin.note where code='N-01'`, [])
).rows[0].n;
check('a cross-reference would now be ambiguous', sameCode === 2, `notes=${sameCode}`);
await db.exec('rollback');
const afterCode = await attempt(insertNote, [A, 'N-01', 'Duplicate', 'POLICY', 'text', 'ANY', 70]);
check(
  'after rollback the code is unique again',
  (afterCode ?? '').includes('note_code_uniq'),
  (afterCode ?? 'no error').slice(0, 90),
);

console.log(`\n${failures === 0 ? 'RESULT: PASS (every note guard is load-bearing)' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
