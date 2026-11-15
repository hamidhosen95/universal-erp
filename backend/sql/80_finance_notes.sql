-- Notes and schedules (epic E04d).
--
-- A complete set of financial statements is not four tables of numbers: every caption carries
-- a note that says what is in it, what policy was applied, and how the figure was built. Epic
-- E04c delivered the four statements. This file adds the layer that makes them *explainable*,
-- under the same rule the rest of the finance schema follows:
--
--   the software ships no disclosure text .... note titles and bodies are tenant data. There is
--                                              no default note, no placeholder paragraph and no
--                                              statutory sentence in code (ADR-0004, ADR-0013)
--   a schedule is computed, not typed ....... a SCHEDULE note is the mapped accounts of one or
--                                              more sections, summed from the posted lines. It is
--                                              compared against the statement it explains
--   coverage is reported, never assumed ..... which sections still have no note is an answer the
--                                              package gives, not a silence
--
-- Two tables. `fin.note` is the note itself (code, title, kind, tenant-authored body, order,
-- which statement it belongs to). `fin.note_section` is the cross-reference that makes a
-- statement line point at a note, and that gives a SCHEDULE note its scope.

CREATE TABLE IF NOT EXISTS fin.note (
    id         uuid        PRIMARY KEY,
    tenant_id  uuid        NOT NULL REFERENCES platform.tenant (id) ON DELETE RESTRICT,
    code       text        NOT NULL,
    title      text        NOT NULL,
    kind       text        NOT NULL,
    body       text,
    applies_to text        NOT NULL DEFAULT 'ANY',
    sort_order integer     NOT NULL DEFAULT 100,
    is_active  boolean     NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid,
    updated_at timestamptz,
    updated_by uuid,
    version    integer     NOT NULL DEFAULT 1,
    CONSTRAINT note_code_uniq UNIQUE (tenant_id, code),
    CONSTRAINT note_code_chk CHECK (code ~ '^[A-Z0-9][A-Z0-9-]{1,15}$'),
    CONSTRAINT note_title_chk CHECK (length(btrim(title)) BETWEEN 1 AND 200),
    CONSTRAINT note_kind_chk CHECK (kind IN ('POLICY', 'SCHEDULE')),
    CONSTRAINT note_applies_chk CHECK (applies_to IN ('BS', 'PL', 'EQUITY', 'CASHFLOW', 'ANY')),
    CONSTRAINT note_order_chk CHECK (sort_order BETWEEN 0 AND 9999),
    -- A policy note without text is a promise, not a disclosure.
    CONSTRAINT note_body_chk CHECK (
        kind <> 'POLICY' OR (body IS NOT NULL AND length(btrim(body)) > 0)
    )
);

-- Which sections a note explains. A section may carry several policy notes but only one
-- schedule: two schedules over one caption would leave "what is in this line" ambiguous.
CREATE TABLE IF NOT EXISTS fin.note_section (
    tenant_id  uuid        NOT NULL,
    note_id    uuid        NOT NULL REFERENCES fin.note (id) ON DELETE CASCADE,
    section_id uuid        NOT NULL REFERENCES fin.statement_section (id) ON DELETE RESTRICT,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid,
    PRIMARY KEY (tenant_id, note_id, section_id)
);

CREATE INDEX IF NOT EXISTS note_section_section_idx ON fin.note_section (tenant_id, section_id);

-- The cross-reference is judged by the database, for the same reason the account mapping is:
-- a link that crosses tenants, crosses statements or duplicates a schedule is a wrong statement
-- waiting to be printed, and the service is not the only door.
CREATE OR REPLACE FUNCTION fin.assert_note_section_valid() RETURNS trigger AS $$
DECLARE
    v_note record;
    v_section record;
    v_schedules integer;
BEGIN
    SELECT tenant_id, code, kind, applies_to, is_active INTO v_note
      FROM fin.note WHERE id = NEW.note_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-NOTE-UNKNOWN: note % does not exist', NEW.note_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    SELECT tenant_id, statement, code, is_current_result INTO v_section
      FROM fin.statement_section WHERE id = NEW.section_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'FIN-SECTION-UNKNOWN: section % does not exist', NEW.section_id
            USING ERRCODE = 'foreign_key_violation';
    END IF;

    IF v_note.tenant_id <> NEW.tenant_id OR v_section.tenant_id <> NEW.tenant_id THEN
        RAISE EXCEPTION 'FIN-NOTE-SECTION-MISMATCH: note %, section % and link % belong to different tenants',
            v_note.code, v_section.code, NEW.tenant_id
            USING ERRCODE = 'check_violation';
    END IF;

    IF NOT v_note.is_active THEN
        RAISE EXCEPTION 'FIN-NOTE-INVALID: note % is retired and cannot take new sections', v_note.code
            USING ERRCODE = 'check_violation';
    END IF;

    -- The current-period result line is computed, not mapped: it has no accounts to schedule.
    IF v_note.kind = 'SCHEDULE' AND v_section.is_current_result THEN
        RAISE EXCEPTION 'FIN-NOTE-INVALID: % is a computed line and cannot carry a schedule note', v_section.code
            USING ERRCODE = 'check_violation';
    END IF;

    -- applies_to is a promise about which statement the note belongs to. EQUITY and CASHFLOW
    -- notes are built from balance-sheet sections, so only BS and PL are distinguishable here.
    IF v_note.applies_to IN ('BS', 'PL') AND v_note.applies_to <> v_section.statement THEN
        RAISE EXCEPTION 'FIN-NOTE-SECTION-MISMATCH: note % is a % note but section % belongs to %',
            v_note.code, v_note.applies_to, v_section.code, v_section.statement
            USING ERRCODE = 'check_violation';
    END IF;

    IF v_note.kind = 'SCHEDULE' THEN
        SELECT count(*) INTO v_schedules
          FROM fin.note_section ns
          JOIN fin.note n ON n.id = ns.note_id
         WHERE ns.tenant_id = NEW.tenant_id
           AND ns.section_id = NEW.section_id
           AND n.kind = 'SCHEDULE'
           AND n.id <> NEW.note_id;
        IF v_schedules > 0 THEN
            RAISE EXCEPTION 'FIN-NOTE-SECTION-MISMATCH: section % already has a schedule note', v_section.code
                USING ERRCODE = 'unique_violation';
        END IF;
    END IF;

    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_note_section_valid ON fin.note_section;
CREATE TRIGGER trg_note_section_valid
    BEFORE INSERT OR UPDATE ON fin.note_section
    FOR EACH ROW EXECUTE FUNCTION fin.assert_note_section_valid();

DROP TRIGGER IF EXISTS trg_note_touch ON fin.note;
CREATE TRIGGER trg_note_touch
    BEFORE UPDATE ON fin.note
    FOR EACH ROW EXECUTE FUNCTION platform.touch_versioned();

-- A schedule note needs at least one section, and it can only lose its last section while it is
-- being retired in the same transaction. Without this the note would exist and explain nothing.
CREATE OR REPLACE FUNCTION fin.guard_note_sections() RETURNS trigger AS $$
DECLARE
    v_remaining integer;
    v_kind text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        SELECT kind INTO v_kind FROM fin.note WHERE id = OLD.note_id;
        SELECT count(*) INTO v_remaining
          FROM fin.note_section WHERE note_id = OLD.note_id;
        IF v_kind = 'SCHEDULE' AND v_remaining = 0 THEN
            RAISE EXCEPTION 'FIN-NOTE-NO-SECTIONS: a schedule note must keep at least one section'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_note_sections_guard ON fin.note_section;
CREATE TRIGGER trg_note_sections_guard
    AFTER DELETE ON fin.note_section
    FOR EACH ROW EXECUTE FUNCTION fin.guard_note_sections();

-- Row Level Security ---------------------------------------------------------
ALTER TABLE fin.note         ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.note         FORCE  ROW LEVEL SECURITY;
ALTER TABLE fin.note_section ENABLE ROW LEVEL SECURITY;
ALTER TABLE fin.note_section FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS note_scope ON fin.note;
CREATE POLICY note_scope ON fin.note
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

DROP POLICY IF EXISTS note_section_scope ON fin.note_section;
CREATE POLICY note_section_scope ON fin.note_section
    USING      (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid)
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

-- Grants ---------------------------------------------------------------------
-- No DELETE on fin.note: a note that has been printed in a set of statements is history, and the
-- way to withdraw one is to retire it (`is_active = false`), which leaves the audit trail
-- intact. The cross-reference may be edited, because a note's scope is configuration.
GRANT SELECT, INSERT, UPDATE ON fin.note TO app_rw;
GRANT SELECT, INSERT, DELETE ON fin.note_section TO app_rw;
