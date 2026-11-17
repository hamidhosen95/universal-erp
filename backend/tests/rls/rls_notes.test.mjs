/**
 * Notes, schedules and the statement package (epic E04d).
 *
 * Runs the canonical DDL against a real PostgreSQL engine (PGlite, PostgreSQL as WASM) and
 * asserts what a note is allowed to be:
 *
 *   1. the two new tables fail closed without tenant context and are RLS-forced;
 *   2. a note code is unique per tenant and a policy note must carry text;
 *   3. a cross-reference cannot cross tenants, cross statements, target a computed line,
 *      duplicate a schedule, or attach to a retired note;
 *   4. a schedule note cannot lose its last caption, and no note may be deleted outright
 *      (withdrawal is `is_active = false`, so the audit trail survives).
 */
import { PGlite } from '@electric-sql/pglite';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const sqlDir = resolve(here, '../../sql');

const A = '0192f0aa-0000-7000-8000-00000000000a';
const B = '0192f0aa-0000-7000-8000-00000000000b';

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

// -------------------------------------------------------------------- fixture data
await db.query(
  `insert into platform.tenant (id,slug,name,isolation_mode,plan,region,status,ai_processing_policy,created_by)
   values ($1,'tenant-a','Tenant A','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid()),
          ($2,'tenant-b','Tenant B','rls','starter','bd-dhaka-1','ACTIVE','local_only',gen_random_uuid())`,
  [A, B],
);
for (const tenant of [A, B]) {
  await db.query(
    `insert into fin.statement_section (id,tenant_id,statement,code,name,side,sort_order,cashflow_category,is_current_result)
     values (gen_random_uuid(),$1,'BS','BS-ASSET-CURRENT','Current assets','DEBIT',20,'OPERATING',false),
            (gen_random_uuid(),$1,'BS','BS-EQUITY-RESULT','Current period result','CREDIT',60,null,true),
            (gen_random_uuid(),$1,'PL','PL-INCOME','Operating income','CREDIT',10,null,false)`,
    [tenant],
  );
}

// -------------------------------------------------------------------- structure
const tables = (
  await db.query(
    `select c.relname, c.relrowsecurity, c.relforcerowsecurity
       from pg_class c join pg_namespace n on n.oid = c.relnamespace
      where n.nspname='fin' and c.relkind='r' and c.relname in ('note','note_section')
      order by 1`,
  )
).rows;
check('the notes layer adds two tables', tables.length === 2, tables.map((t) => t.relname).join(','));
for (const t of tables) {
  check(`RLS enabled on fin.${t.relname}`, t.relrowsecurity === true);
  check(`RLS forced on fin.${t.relname}`, t.relforcerowsecurity === true);
}
const grants = (
  await db.query(
    `select table_name, privilege_type from information_schema.role_table_grants
      where grantee='app_rw' and table_schema='fin' and table_name in ('note','note_section')`,
  )
).rows;
check(
  'a note can never be deleted outright (retire it instead)',
  !grants.some((g) => g.table_name === 'note' && g.privilege_type === 'DELETE'),
  JSON.stringify(grants),
);
check(
  'the cross-reference may be edited (a note’s scope is configuration)',
  grants.some((g) => g.table_name === 'note_section' && g.privilege_type === 'DELETE'),
);

// no tenant context: everything is invisible
for (const table of ['note', 'note_section']) {
  const n = (await db.query(`select count(*)::int n from fin.${table}`)).rows[0].n;
  check(`no tenant context: fin.${table} is empty`, n === 0, `rows=${n}`);
}

const sections = (
  await db.query(`select id, code from fin.statement_section where tenant_id=$1`, [A])
).rows;
const sectionOf = (code) => sections.find((s) => s.code === code).id;
const bSections = (
  await db.query(`select id, code from fin.statement_section where tenant_id=$1`, [B])
).rows;
const bSectionOf = (code) => bSections.find((s) => s.code === code).id;

// -------------------------------------------------------------------- as the runtime role
await db.exec('set role app_rw');
await db.exec('begin');
await db.query(`select set_config('app.tenant_id',$1,true)`, [A]);

const expectRejected = async (name, sql, params = [], marker = null) => {
  const sp = `sp${savepoints++}`;
  await db.exec(`savepoint ${sp}`);
  let error = null;
  try {
    await db.query(sql, params);
  } catch (e) {
    error = e.message.split('\n')[0];
  }
  await db.exec(`rollback to savepoint ${sp}`);
  const ok = error !== null && (marker === null || error.includes(marker));
  check(name, ok, error ?? 'no error raised');
  return error;
};

const insertNote = `insert into fin.note (id,tenant_id,code,title,kind,body,applies_to,sort_order)
                    values (gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7) returning id`;

// 1. a note's shape
const noteId = (
  await db.query(insertNote, [A, 'N-01', 'Basis of preparation', 'POLICY', 'Historical cost.', 'ANY', 10])
).rows[0].id;
check('a policy note with text is accepted', Boolean(noteId), String(noteId).slice(0, 8));

await expectRejected(
  'a policy note without text is refused',
  insertNote,
  [A, 'N-02', 'Empty policy', 'POLICY', '   ', 'ANY', 20],
  'note_body_chk',
);
await expectRejected(
  'an unknown note kind is refused',
  insertNote,
  [A, 'N-03', 'Weird', 'MEMO', 'text', 'ANY', 30],
  'note_kind_chk',
);
await expectRejected(
  'a duplicate note code is refused',
  insertNote,
  [A, 'N-01', 'Again', 'POLICY', 'text', 'ANY', 40],
  'note_code_uniq',
);
await expectRejected(
  'a note code with the wrong shape is refused',
  insertNote,
  [A, 'note one', 'Lower case', 'POLICY', 'text', 'ANY', 50],
  'note_code_chk',
);

// 2. the cross-reference
const link = `insert into fin.note_section (tenant_id,note_id,section_id) values ($1,$2,$3)`;
await db.query(link, [A, noteId, sectionOf('BS-ASSET-CURRENT')]);
check('a note is linked to a caption it explains', true);

const bsNoteId = (
  await db.query(insertNote, [A, 'N-04', 'Balance sheet policy', 'POLICY', 'text', 'BS', 45])
).rows[0].id;
await expectRejected(
  'a caption in the other statement cannot be explained by a BS note',
  link,
  [A, bsNoteId, sectionOf('PL-INCOME')],
  'FIN-NOTE-SECTION-MISMATCH',
);
await expectRejected(
  'a cross-tenant section cannot be linked (RLS hides it first)',
  link,
  [A, noteId, bSectionOf('BS-ASSET-CURRENT')],
  'does not exist',
);

const scheduleId = (
  await db.query(insertNote, [A, 'N-10', 'Current assets', 'SCHEDULE', null, 'BS', 60])
).rows[0].id;
await expectRejected(
  'a schedule cannot sit on the computed result line',
  link,
  [A, scheduleId, sectionOf('BS-EQUITY-RESULT')],
  'FIN-NOTE-INVALID',
);
await db.query(link, [A, scheduleId, sectionOf('BS-ASSET-CURRENT')]);
const secondSchedule = (
  await db.query(insertNote, [A, 'N-11', 'Current assets again', 'SCHEDULE', null, 'BS', 70])
).rows[0].id;
await expectRejected(
  'one caption carries one schedule, not two',
  link,
  [A, secondSchedule, sectionOf('BS-ASSET-CURRENT')],
  'FIN-NOTE-SECTION-MISMATCH',
);

await expectRejected(
  'a schedule note cannot lose its last caption',
  `delete from fin.note_section where note_id=$1`,
  [scheduleId],
  'FIN-NOTE-NO-SECTIONS',
);

// 3. retirement
await db.query(`update fin.note set is_active = false where id=$1`, [noteId]);
await expectRejected(
  'a retired note cannot take new captions',
  link,
  [A, noteId, sectionOf('PL-INCOME')],
  'FIN-NOTE-INVALID',
);

// 4. tenancy over the notes themselves
const bNoteCount = (await db.query(`select count(*)::int n from fin.note`, [])).rows[0].n;
check('tenant A sees only its own notes', bNoteCount === 4, `notes=${bNoteCount}`);
await expectRejected(
  'a tenant cannot write a note into another tenant',
  `insert into fin.note (id,tenant_id,code,title,kind,body) values (gen_random_uuid(),$1,'N-01','Theirs','POLICY','text')`,
  [B],
  'row-level security',
);

await db.exec('commit');
await db.exec('reset role');

console.log(`\n${failures === 0 ? 'RESULT: PASS' : `RESULT: FAIL (${failures} failed)`}`);
await db.close();
process.exit(failures === 0 ? 0 : 1);
